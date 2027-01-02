"""WS06 [35459ad9] — ReDoS timing and file/line byte-cap regression tests."""

from __future__ import annotations

import time
from unittest.mock import patch

from integrations.code.code_teacher import CodeSample, PerformanceAnalyst, SecurityAuditor
from integrations.code.config import Language
from integrations.code.data import GitHubRepoCollector


def test_performance_analyst_handles_50kb_pathological_inputs_linearly():
    analyst = PerformanceAnalyst()
    payloads = [
        "# " + "for in " * 7_200,
        "# " + "+= " * 16_000,
        "# " + "append " * 7_200,
        "# " + "import " * 7_200,
        "[]\n" + "for " * 12_500,
        "\n".join(["for x in " + "a " * 25_000, "    for y in z: pass"]),
        "# " + "a(" * 98_000,
        "# " + "foo(" * 25_000 + "\n# " + "bar(" * 25_000,
    ]
    for payload in payloads:
        assert len(payload.encode("utf-8")) >= 45_000
        start = time.perf_counter()
        analyst.critique(CodeSample(code=payload, language=Language.JAVASCRIPT))
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert elapsed_ms < 50.0, f"PerformanceAnalyst took {elapsed_ms:.1f} ms on pathological input"


def test_security_auditor_handles_50kb_pathological_select_linearly():
    auditor = SecurityAuditor(use_static_analysis=False)
    payload = "# " + "SELECT " * 7_500
    assert len(payload.encode("utf-8")) >= 50_000
    start = time.perf_counter()
    auditor.critique(CodeSample(code=payload, language=Language.JAVASCRIPT))
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 50.0, f"SecurityAuditor took {elapsed_ms:.1f} ms on pathological input"


def test_performance_analyst_and_security_auditor_preserve_detection():
    analyst = PerformanceAnalyst()
    critique = analyst.critique(
        CodeSample(
            code=(
                "x = []\n"
                "y = [a for a in items for b in a]\n"
                "for a in items:\n"
                "    for b in a:\n"
                "        x.append(b)\n"
                "for c in items:\n"
                "    for d in c:\n"
                "        x.append(d)\n"
            ),
            language=Language.PYTHON,
        )
    )
    assert "Nested loops" in critique.weaknesses
    assert any("Multiple nested loops" in w for w in critique.weaknesses)
    assert any("list comprehension" in s.lower() for s in critique.suggestions)

    auditor = SecurityAuditor(use_static_analysis=False)
    sec = auditor.critique(
        CodeSample(code='q = "SELECT * FROM users WHERE id = %s" % uid\n', language=Language.PYTHON)
    )
    assert any("SQL injection" in w for w in sec.weaknesses)


def test_performance_analyst_repeated_func_call_parity():
    import re

    analyst = PerformanceAnalyst()
    samples = [
        "foo(1)\nfoo(2)\nfoo(3)\nfoo(4)\nbar(x)\nprint(1)\nprint(2)\nprint(3)\nprint(4)\n",
        "alpha(beta(1)) gamma( unclosed( only",
        "no_calls_at_all = 42",
        "unclosed(a(b(c",
    ]
    for code in samples:
        expected = re.findall(r"\b(\w+)\([^)]*\)", code)
        assert PerformanceAnalyst._extract_simple_func_calls(code) == expected

    critique = analyst.critique(CodeSample(code=samples[0], language=Language.PYTHON))
    assert any("Consider caching repeated calls: foo" in s for s in critique.suggestions)


def test_collect_files_enforces_file_and_line_byte_caps(tmp_path):
    repo_dir = tmp_path / "owner_repo"
    repo_dir.mkdir()

    # Valid small file (12 lines)
    good = repo_dir / "good.py"
    good.write_text("\n".join(f"x_{i} = {i}" for i in range(12)), encoding="utf-8")

    # File with 12 lines, but one single long comment line > max_line_bytes
    long_line = repo_dir / "long_line.py"
    long_line.write_text(
        "# " + "a" * 5_000 + "\n" + "\n".join(f"y_{i} = {i}" for i in range(11)),
        encoding="utf-8",
    )

    # File exceeding max_bytes
    oversized = repo_dir / "oversized.py"
    oversized.write_text(
        "\n".join(f"z_{i} = '{'b' * 2_000}'" for i in range(120)),
        encoding="utf-8",
    )

    collector = GitHubRepoCollector(cache_dir=str(tmp_path))
    with patch.object(collector, "clone_repo", return_value=repo_dir):
        collected = list(collector.collect_files("owner/repo", Language.PYTHON))

    names = [name for name, _ in collected]
    assert names == ["good.py"]
