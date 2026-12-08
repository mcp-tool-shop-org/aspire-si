"""Atheris fuzzing harness for ASPIRE CPU-only parsers, validators, and engine entrypoints."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

try:
    import atheris  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    atheris = None

if atheris is not None:
    with atheris.instrument_imports():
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
        from integrations.code.analysis import detect_language, extract_code_features, parse_code
        from integrations.code.config import Language
else:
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
    from integrations.code.analysis import detect_language, extract_code_features, parse_code
    from integrations.code.config import Language


def _consume_text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def TestOneInput(data: bytes) -> None:  # noqa: N802
    """Fuzz CPU-only parsers, validators, geometry recorder, and code analyzers."""
    if not data:
        return

    text = _consume_text(data)
    selector = data[0] % 7

    if selector == 0:
        extract_json_object(text)
        extract_score(text)
        extract_improved(text)
        _clamp_score(text)
        parse_evaluation(text, generate_improved=bool(len(data) > 1 and data[1] % 2), teacher_name="fuzz")
        return

    if selector == 1:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.yaml"
            cfg_path.write_bytes(data[1:])
            try:
                AspireConfig.from_yaml(cfg_path)
            except (ConfigError, ValidationError):
                pass
        return

    if selector == 2:
        with tempfile.TemporaryDirectory() as tmp:
            prompts_path = Path(tmp) / "prompts.json"
            prompts_path.write_bytes(data[1:])
            try:
                _read_prompts(prompts_path)
            except ConfigError:
                pass

            pairs_path = Path(tmp) / "pairs.json"
            pairs_path.write_bytes(data[1:])
            try:
                _read_pairs(pairs_path)
            except ConfigError:
                pass
        return

    if selector == 3:
        try:
            decoded = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            decoded = None
        if decoded is not None:
            try:
                _evaluation_from_dict(decoded)
            except (KeyError, TypeError, ValueError):
                pass
            try:
                _dialogue_from_dict(decoded)
            except (KeyError, TypeError, ValueError):
                pass
        return

    if selector == 4:
        rec = GeometryRecorder(run_id="fuzz")
        vals = [float(b) / 25.5 for b in data[1:9]] or [0.0, 1.0]
        try:
            rec.record_step(vals, {"clarity": vals[0]}, {"teacher": vals[-1]})
            rec.record_step([v + 1.0 for v in vals], {"clarity": vals[-1]}, {"teacher": vals[0]})
            rec.build()
        except ValueError:
            pass
        try:
            pool_hidden_states([vals])
        except ValueError:
            pass
        return

    if selector == 5:
        lang = detect_language(text, filename="fuzz.py" if len(data) > 1 and data[1] % 2 else None)
        parse_code(text, Language.PYTHON)
        extract_code_features(text, lang)
        return

    # selector == 6: raw JSON/evaluation edge-case probe
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        parse_evaluation(json.dumps(parsed), generate_improved=True, teacher_name="fuzz")


def main() -> None:
    if atheris is None:
        raise RuntimeError("atheris is required to run the fuzzer")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
