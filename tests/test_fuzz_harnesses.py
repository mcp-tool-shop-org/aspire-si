"""Deterministic CPU property and fuzz tests for ASPIRE parsers, validators, and engines."""

from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from aspire.cli import _read_pairs, _read_prompts
from aspire.config import AspireConfig
from aspire.dialogue.manager import _dialogue_from_dict, _evaluation_from_dict
from aspire.errors import ConfigError
from aspire.geometry import GeometryRecorder, pool_hidden_states
from aspire.teachers.local import (
    _clamp_score,
    extract_improved,
    extract_json_object,
    extract_score,
    parse_evaluation,
)
from fuzz.fuzz_aspire import TestOneInput
from integrations.code.analysis import detect_language, extract_code_features, parse_code
from integrations.code.config import Language
from integrations.code.data import GitHubRepoCollector


class TestFuzzHarnessSweep:
    """Drive the Atheris TestOneInput harness deterministically on CPU."""

    @given(payload=st.binary(min_size=0, max_size=256))
    @settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    def test_atheris_target_never_crashes(self, payload: bytes) -> None:
        TestOneInput(payload)

    @pytest.mark.parametrize(
        "selector",
        range(7),
    )
    @pytest.mark.parametrize(
        "body",
        [
            b"",
            b"{}",
            b"[]",
            b"null",
            b'{"overall_score": NaN, "strengths": 123}',
            b'{"overall_score": Infinity, "weaknesses": "abc"}',
            b"Score: " + b"9" * 500,
            b"\x00\xff\xfe",
            b"if 1:\n" * 120 + b"  pass",
        ],
    )
    def test_atheris_target_adversarial_corpus(self, selector: int, body: bytes) -> None:
        TestOneInput(bytes([selector]) + body)


class TestConfigParsingEdgeCases:
    def test_empty_yaml_uses_defaults(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "empty.yaml"
        cfg_file.write_text("", encoding="utf-8")
        cfg = AspireConfig.from_yaml(cfg_file)
        assert cfg.seed == 42

    @pytest.mark.parametrize("content", ["- item1\n- item2\n", '"just a string"\n', "42\n", "true\n"])
    def test_non_mapping_yaml_raises_config_error(self, tmp_path: Path, content: str) -> None:
        cfg_file = tmp_path / "bad.yaml"
        cfg_file.write_text(content, encoding="utf-8")
        with pytest.raises(ConfigError, match="mapping"):
            AspireConfig.from_yaml(cfg_file)

    def test_malformed_yaml_raises_config_error(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "broken.yaml"
        cfg_file.write_text("seed: [\nunclosed", encoding="utf-8")
        with pytest.raises(ConfigError, match="Invalid YAML"):
            AspireConfig.from_yaml(cfg_file)

    def test_invalid_utf8_yaml_raises_config_error(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "bytes.yaml"
        cfg_file.write_bytes(b"\xff\xfe\x00\x80")
        with pytest.raises(ConfigError, match="Could not read"):
            AspireConfig.from_yaml(cfg_file)

    def test_directory_prompts_and_pairs_raise_config_error(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="directory"):
            _read_prompts(tmp_path)
        with pytest.raises(ConfigError, match="directory"):
            _read_pairs(tmp_path)

    def test_invalid_utf8_prompts_and_pairs_raise_config_error(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_bytes(b"\xff\xfe\x00")
        with pytest.raises(ConfigError, match="Could not read"):
            _read_prompts(bad)
        with pytest.raises(ConfigError, match="Could not read"):
            _read_pairs(bad)

    def test_invalid_field_still_raises_validation_error(self, tmp_path: Path) -> None:
        cfg_file = tmp_path / "bad_field.yaml"
        cfg_file.write_text("student:\n  lora_r: nope\n", encoding="utf-8")
        with pytest.raises(ValidationError):
            AspireConfig.from_yaml(cfg_file)


class TestGeometryEdgeCases:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_record_step_rejects_non_finite_state_and_scores(self, bad: float) -> None:
        rec = GeometryRecorder(run_id="fuzz")
        with pytest.raises(ValueError, match="finite"):
            rec.record_step([bad, 1.0], {"clarity": 5.0})
        with pytest.raises(ValueError, match="finite"):
            rec.record_step([1.0, 2.0], {"clarity": bad})
        with pytest.raises(ValueError, match="finite"):
            rec.record_step([1.0, 2.0], {"clarity": 5.0}, {"teacher": bad})

    def test_record_step_rejects_empty_and_bool_scores(self) -> None:
        rec = GeometryRecorder(run_id="fuzz")
        with pytest.raises(ValueError, match="empty"):
            rec.record_step([], {})
        with pytest.raises(ValueError, match="numeric"):
            rec.record_step([1.0, 2.0], {"clarity": True})  # type: ignore[dict-item]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"dip_window": 0},
            {"dip_window": -1},
            {"dip_threshold": 0.0},
            {"dip_threshold": -0.5},
            {"dip_threshold": float("nan")},
            {"dip_threshold": float("inf")},
        ],
    )
    def test_recorder_rejects_invalid_dip_settings(self, kwargs: dict) -> None:
        with pytest.raises(ValueError):
            GeometryRecorder(run_id="fuzz", **kwargs)

    @pytest.mark.parametrize("shape", [(0, 2, 4), (1, 0, 4), (1, 2, 0)])
    def test_pool_hidden_states_rejects_empty_tensors(self, shape: tuple[int, ...]) -> None:
        with pytest.raises(ValueError, match="non-empty"):
            pool_hidden_states(np.zeros(shape))

    @given(
        steps=st.lists(
            st.tuples(
                st.lists(st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False), min_size=2, max_size=4),
                st.floats(0.0, 10.0, allow_nan=False, allow_infinity=False),
            ),
            min_size=2,
            max_size=6,
        )
    )
    @settings(max_examples=40, deadline=None)
    def test_geometry_build_always_json_serializable(self, steps: list[tuple[list[float], float]]) -> None:
        dim = len(steps[0][0])
        rec = GeometryRecorder(run_id="prop")
        for vec, score in steps:
            padded = (vec + [0.0] * dim)[:dim]
            rec.record_step(padded, {"clarity": score}, {"t": score})
        doc = rec.build()
        encoded = json.dumps(doc, allow_nan=False)
        assert "schema_version" in json.loads(encoded)


class TestTeacherAndDialogueParsingEdgeCases:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, False, "bad", None])
    def test_clamp_score_rejects_non_finite_and_bool(self, bad: object) -> None:
        assert _clamp_score(bad) is None

    def test_extract_score_rejects_overflow_to_inf(self) -> None:
        assert extract_score("Score: " + "9" * 500) is None

    def test_parse_evaluation_handles_non_list_fields(self) -> None:
        raw = json.dumps(
            {
                "overall_score": 7.5,
                "dimension_scores": 123,
                "strengths": "not-a-list",
                "weaknesses": 456,
                "reasoning": "ok",
            }
        )
        ev = parse_evaluation(raw, generate_improved=True, teacher_name="fuzz")
        assert ev.overall_score == 7.5
        assert ev.dimension_scores == []
        assert ev.strengths == []
        assert ev.weaknesses == []

    @given(text=st.text(max_size=400))
    @settings(max_examples=80, deadline=None)
    def test_local_parsers_total_on_arbitrary_text(self, text: str) -> None:
        extract_json_object(text)
        score = extract_score(text)
        assert score is None or (math.isfinite(score) and 0.0 <= score <= 10.0)
        extract_improved(text)
        ev = parse_evaluation(text, generate_improved=True, teacher_name="prop")
        assert math.isfinite(ev.overall_score) and 0.0 <= ev.overall_score <= 10.0

    @pytest.mark.parametrize(
        "bad_eval",
        [
            [],
            {"overall_score": float("nan"), "reasoning": "x"},
            {"overall_score": float("inf"), "reasoning": "x"},
            {"overall_score": True, "reasoning": "x"},
        ],
    )
    def test_dialogue_eval_from_dict_rejects_invalid_inputs(self, bad_eval: object) -> None:
        with pytest.raises((TypeError, ValueError)):
            _evaluation_from_dict(bad_eval)  # type: ignore[arg-type]

    def test_dialogue_from_dict_rejects_non_dict(self) -> None:
        with pytest.raises(TypeError):
            _dialogue_from_dict(["not", "a", "dict"])  # type: ignore[arg-type]


class TestCodeAnalysisAndPathSafety:
    @pytest.mark.parametrize(
        "code",
        [
            "def f():\n    return 1\x00",
            "if True:\n" * 250 + "    pass",
            "(" * 300 + "1" + ")" * 300,
        ],
    )
    def test_code_parsers_survive_null_bytes_and_deep_nesting(self, code: str) -> None:
        parsed = parse_code(code, Language.PYTHON)
        assert isinstance(parsed, dict)
        features = extract_code_features(code, Language.PYTHON)
        assert features.num_lines >= 1
        detect_language(code)

    @pytest.mark.parametrize(
        "bad_repo",
        [
            "../evil",
            "..\\..\\evil",
            "owner/..",
            "../owner",
            "-upload-pack=evil/repo",
            "owner/repo/extra",
            "/etc/passwd",
            "",
        ],
    )
    def test_github_collector_rejects_traversal_and_bad_slugs(self, tmp_path: Path, bad_repo: str) -> None:
        collector = GitHubRepoCollector(cache_dir=str(tmp_path))
        with patch("integrations.code.data.subprocess.run") as mock_run:
            with pytest.raises(ValueError):
                collector.clone_repo(bad_repo)
            mock_run.assert_not_called()
