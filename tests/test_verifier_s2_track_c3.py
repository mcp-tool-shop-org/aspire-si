"""Track C3 CPU-only unit tests for s2_grpo_smoke.py:

- the runtime gate package identity parity check (``verify_gates_identity``),
- the host page-cache / RAM projection guard (``evaluate_host_memory`` / ``require_host_memory``),
- the configurable rollout truncation stop line (``evaluate_truncation_ceiling`` and friends).

These touch no hardware, load no model, and read no sealed data: every dependency is injected.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "examples" / "verifier-distill"))

import s2_grpo_smoke as s2  # noqa: E402


def _gold(tmp_path):
    rows_by_file = {
        "grounded.jsonl": [{"id": f"g{i:02d}", "check_type": "grounded", "claim": "C.", "label": "supported",
                            "split": "tune", "context": [{"source": "s", "text": "alpha beta"}]} for i in range(32)],
        "prs/grounded-prs.jsonl": [{"id": "p00", "check_type": "grounded", "claim": "C.", "label": "supported",
                                    "split": "tune", "context": [{"source": "s", "text": "alpha"}]}],
        "diffs/reasoning-diffs.jsonl": [{"id": "r00", "check_type": "grounded", "claim": "C.", "label": "unsupported",
                                         "split": "tune", "context": [{"source": "s", "text": "beta"}]}],
    }
    for name, rows in rows_by_file.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
    return tmp_path


def _steps(n=20, **kw):
    row = {"step": 0, "groups": 2, "zero_variance_groups": 0, "tokens": 800,
           "rollout_s": 4.0, "train_s": 6.0, "step_s": 10.0, "peak_alloc_mib": 20000}
    return [{**row, "step": i, **kw} for i in range(n)]


def _result(stopped=None, peak=25000, requested=20):
    return s2.readout(_steps(), peak_mib=peak, steps_requested=requested, stopped=stopped,
                      oom=False, cut=False, dry=False)


# -- the runtime gate identity -----------------------------------------------------------------------------
class TestGatesIdentity:
    def test_a_valid_identity_is_recorded_for_the_receipt(self):
        record = s2.verify_gates_identity(identity_fn=lambda: {"version": "1.8.0", "sha256": "ABCD"})
        assert record == {"version": "1.8.0", "sha256": "abcd", "expected_sha256": None, "ok": True}

    def test_a_matching_expected_sha_passes_case_insensitively(self):
        record = s2.verify_gates_identity("ABcd", identity_fn=lambda: {"version": "1.8.0", "sha256": "abCD"})
        assert record["ok"] is True and record["expected_sha256"] == "abcd" and record["sha256"] == "abcd"

    def test_a_mismatched_expected_sha_fails_closed(self):
        with pytest.raises(SystemExit, match="gates_identity_mismatch"):
            s2.verify_gates_identity("ff", identity_fn=lambda: {"version": "1.8.0", "sha256": "ee"})

    @pytest.mark.parametrize(
        "identity",
        [{"version": "1.8.0"}, {"sha256": "ab"}, {"version": " ", "sha256": "ab"},
         {"version": "1.8.0", "sha256": ""}, "not-a-mapping", {"version": "1.8.0", "sha256": 123}],
    )
    def test_an_invalid_identity_fails_closed(self, identity):
        with pytest.raises(SystemExit, match="gates_identity_invalid"):
            s2.verify_gates_identity(identity_fn=lambda: identity)

    def test_an_unreadable_identity_fails_closed(self):
        def boom():
            raise RuntimeError("package gone")

        with pytest.raises(SystemExit, match="gates_identity_unreadable"):
            s2.verify_gates_identity(identity_fn=boom)

    def test_the_default_reads_the_installed_gate_package(self):
        record = s2.verify_gates_identity()
        assert record["version"] and len(record["sha256"]) == 64 and record["ok"] is True

    def test_the_receipt_carries_the_gates_identity_only_when_given(self, tmp_path):
        rows, hashes = s2.read_gold(_gold(tmp_path))
        env = s2.environment(gpu=None, dtype="bf16", batch=8, exclusive=True, cuda="13.0")
        identity = {"version": "1.8.0", "sha256": "a" * 64, "expected_sha256": None, "ok": True}
        common = dict(path="hf", dry=False, args={"steps": 20}, rnd_commit="e48cc90c", gold_hashes=hashes,
                      prompt_ids=[r["id"] for r in s2.select_prompts(rows)], env=env, revision="b9",
                      llama=None, result=_result(), stopped=None, verdict="S2-OK")
        assert s2.build_receipt(**common, gates_identity=identity)["gates_identity"] == identity
        assert "gates_identity" not in s2.build_receipt(**common)


# -- the host page-cache / RAM projection guard ------------------------------------------------------------
class TestHostMemoryGuard:
    def _reader(self, total, available):
        return lambda: {"total": total, "available": available}

    def test_a_projection_with_room_to_spare_passes(self):
        record = s2.evaluate_host_memory(10, memory_reader=self._reader(100, 90))
        assert record["level"] == "ok" and record["refused"] is False and record["reason"] is None
        assert record["projected_headroom_bytes"] == 80 and record["margin_bytes"] == 10

    def test_a_projection_that_eats_into_the_margin_is_refused(self):
        record = s2.evaluate_host_memory(85, memory_reader=self._reader(100, 90))
        assert record["level"] == "refuse" and record["reason"] == "host_memory_margin"
        assert record["refused"] is True

    def test_a_projection_over_available_memory_is_refused(self):
        record = s2.evaluate_host_memory(200, memory_reader=self._reader(100, 90))
        assert record["reason"] == "host_memory_insufficient" and record["projected_headroom_bytes"] == -110

    def test_unreadable_memory_from_a_raising_reader_is_refused(self):
        def boom():
            raise OSError("no meminfo")

        record = s2.evaluate_host_memory(10, memory_reader=boom)
        assert record["reason"] == "host_memory_unreadable" and "OSError" in record["error"]

    def test_unreadable_memory_from_nonsense_numbers_is_refused(self):
        record = s2.evaluate_host_memory(10, memory_reader=self._reader(0, 0))
        assert record["reason"] == "host_memory_unreadable" and record["refused"] is True

    def test_require_emits_the_record_and_passes_when_there_is_room(self):
        emitted = []
        record = s2.require_host_memory(10, memory_reader=self._reader(100, 90), emit=emitted.append)
        assert record["level"] == "ok"
        assert json.loads(emitted[0])["host_memory_guard"]["reason"] is None

    def test_require_raises_and_still_emits_the_record_on_a_refusal(self):
        emitted = []
        with pytest.raises(SystemExit, match="host_memory_margin"):
            s2.require_host_memory(85, memory_reader=self._reader(100, 90), emit=emitted.append)
        assert json.loads(emitted[0])["host_memory_guard"]["reason"] == "host_memory_margin"

    def test_require_fails_closed_when_memory_is_unreadable(self):
        def boom():
            raise OSError("x")

        with pytest.raises(SystemExit, match="host_memory_unreadable"):
            s2.require_host_memory(10, memory_reader=boom, emit=lambda _m: None)


# -- the configurable rollout truncation stop line ---------------------------------------------------------
class TestTruncationStopLine:
    def test_the_flag_accepts_none_and_a_rate_in_range(self):
        assert s2.validate_max_truncation_rate(None) is None
        assert s2.validate_max_truncation_rate(0.0) == 0.0
        assert s2.validate_max_truncation_rate(1.0) == 1.0
        assert s2.validate_max_truncation_rate(0.25) == 0.25

    @pytest.mark.parametrize("bad", [-0.1, 1.1, 2.0, True])
    def test_the_flag_refuses_out_of_range_values(self, bad):
        with pytest.raises(SystemExit, match="max-truncation-rate"):
            s2.validate_max_truncation_rate(bad)

    def test_counts_sum_over_the_steps_with_several_key_spellings(self):
        steps = [
            {"completions_n": 8, "truncated_n": 2},
            {"completions": 8, "truncated": 3},
            {"completions": 8, "truncations": 1},
        ]
        assert s2.rollout_truncation_counts(steps) == (24, 6)

    def test_counts_can_be_restricted_to_a_trailing_window(self):
        steps = [{"completions_n": 10, "truncated_n": 0} for _ in range(3)]
        steps += [{"completions_n": 10, "truncated_n": 9} for _ in range(2)]
        assert s2.rollout_truncation_counts(steps, window=2) == (20, 18)

    def test_a_rate_within_the_ceiling_does_not_stop(self):
        steps = [{"completions_n": 10, "truncated_n": 4}]
        assert s2.evaluate_truncation_ceiling(steps, max_truncation_rate=0.5) is None

    def test_an_unset_ceiling_or_no_completions_never_stops(self):
        steps = [{"completions_n": 10, "truncated_n": 10}]
        assert s2.evaluate_truncation_ceiling(steps, max_truncation_rate=None) is None
        assert s2.evaluate_truncation_ceiling([], max_truncation_rate=0.1) is None
        assert s2.evaluate_truncation_ceiling(
            [{"completions_n": 0, "truncated_n": 0}], max_truncation_rate=0.1
        ) is None

    def test_a_rate_over_the_ceiling_produces_a_structured_stop_receipt(self):
        steps = [{"completions_n": 10, "truncated_n": 7}]
        stop = s2.evaluate_truncation_ceiling(steps, max_truncation_rate=0.5, window=5, step=3)
        assert stop == {
            "reason": "rollout_truncation_ceiling",
            "truncation_rate": 0.7,
            "max_truncation_rate": 0.5,
            "completions": 10,
            "truncated": 7,
            "window": 5,
            "step": 3,
        }

    def test_the_stop_receipt_drives_the_verdict_to_s2_stopped(self):
        steps = [{"completions_n": 10, "truncated_n": 9}]
        stop = s2.evaluate_truncation_ceiling(steps, max_truncation_rate=0.5)
        result = _result(stopped=stop)
        assert result["pass"] is False and result["complete"] is False
        line = s2.verdict_line(result, stopped=stop, cut=False, dry=False)
        assert line == "S2-STOPPED" and s2.exit_status(line) == 1
