"""Wave G15 regression tests: checkpoint evaluate sanitization and final-turn eval dedup."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from aspire.cli import _sanitize_checkpoint_eval_config
from aspire.config import AspireConfig
from aspire.dialogue.generator import DialogueGenerator
from aspire.errors import ConfigError
from aspire.teachers.base import (
    BaseTeacher,
    ChallengeType,
    TeacherChallenge,
    TeacherEvaluation,
)


def test_sanitize_checkpoint_eval_config_blocks_unapproved_remote_code_and_host_escape(tmp_path: Path):
    ckpt = tmp_path / "checkpoint-1"
    ckpt.mkdir()

    cfg_student = AspireConfig()
    cfg_student.student.trust_remote_code = True
    with pytest.raises(ConfigError, match="trust_remote_code=True"):
        _sanitize_checkpoint_eval_config(cfg_student, ckpt, trust_remote_code=False)

    cfg_teacher = AspireConfig()
    cfg_teacher.teacher.local_trust_remote_code = True
    with pytest.raises(ConfigError, match="trust_remote_code=True"):
        _sanitize_checkpoint_eval_config(cfg_teacher, ckpt, trust_remote_code=False)

    # Explicit opt-in permits remote code when caller requests it
    allowed = _sanitize_checkpoint_eval_config(cfg_student, ckpt, trust_remote_code=True)
    assert allowed.student.trust_remote_code is True

    # Untrusted relative or absolute output_dir escaping checkpoint is pinned inside checkpoint
    cfg_escape = AspireConfig()
    cfg_escape.training.output_dir = Path("../../evil-host-dir")
    sanitized = _sanitize_checkpoint_eval_config(cfg_escape, ckpt)
    assert sanitized.training.output_dir == ckpt.resolve() / "eval-output"

    cfg_abs_escape = AspireConfig()
    cfg_abs_escape.training.output_dir = tmp_path / "outside"
    sanitized_abs = _sanitize_checkpoint_eval_config(cfg_abs_escape, ckpt)
    assert sanitized_abs.training.output_dir == ckpt.resolve() / "eval-output"

    # Contained output_dir inside checkpoint is preserved
    cfg_inside = AspireConfig()
    cfg_inside.training.output_dir = Path("nested/out")
    sanitized_in = _sanitize_checkpoint_eval_config(cfg_inside, ckpt)
    assert sanitized_in.training.output_dir == (ckpt / "nested" / "out").resolve()


def test_dialogue_generator_avoids_duplicate_final_turn_evaluation():
    """With evaluate_each_turn=True and max_turns=3, teacher.evaluate runs 3 times (not 4)."""
    student = MagicMock()
    tokenizer = MagicMock()
    tokenizer.pad_token = "<pad>"

    teacher = MagicMock(spec=BaseTeacher)
    teacher.name = "MockTeacher"
    teacher.challenge = AsyncMock(
        return_value=TeacherChallenge(
            challenge_type=ChallengeType.PROBE_REASONING,
            content="Explain further.",
            context="ctx",
            difficulty=0.5,
        )
    )

    eval_flags: list[bool] = []

    async def fake_evaluate(**kwargs):
        gen_imp = bool(kwargs.get("generate_improved", True))
        eval_flags.append(gen_imp)
        return TeacherEvaluation(
            overall_score=8.0 if gen_imp else 6.0,
            dimension_scores=[],
            reasoning="ok",
            improved_response="improved" if gen_imp else None,
        )

    teacher.evaluate = AsyncMock(side_effect=fake_evaluate)

    gen = DialogueGenerator(
        student_model=student,
        student_tokenizer=tokenizer,
        teacher=teacher,
        max_turns=3,
        evaluate_each_turn=True,
        device="cpu",
    )
    gen._infer = MagicMock(side_effect=["reply-1", "reply-2", "reply-3"])

    result = asyncio.run(gen.generate_dialogue("What is X?", initial_response="init"))

    assert teacher.evaluate.await_count == 3
    assert eval_flags == [False, False, True]
    assert len(result.turn_evaluations) == 3
    assert result.turn_evaluations[-1] is result.final_evaluation
    assert result.history.turns[-1].evaluation is result.final_evaluation
    assert result.final_evaluation.improved_response == "improved"
