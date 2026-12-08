"""
OpenAI-based teacher implementation.
"""

import json
import math
import os

try:
    from openai import AsyncOpenAI
except ImportError:  # pragma: no cover - openai is an optional [cloud] extra
    AsyncOpenAI = None

from aspire.errors import AspireError, missing_api_key
from aspire.teachers.base import (
    BaseTeacher,
    ChallengeType,
    DialogueHistory,
    DimensionScore,
    EvaluationDimension,
    TeacherChallenge,
    TeacherEvaluation,
)


class OpenAITeacherError(AspireError):
    """Error specific to OpenAI teacher operations."""

    code = "ASPIRE_OPENAI_TEACHER"


class OpenAITeacher(BaseTeacher):
    """
    Teacher powered by OpenAI API (GPT-4, etc.).

    GPT-4 provides strong reasoning and evaluation capabilities,
    offering a different perspective from Claude.
    """

    def __init__(
        self,
        model: str = "gpt-4o",
        api_key: str | None = None,
        name: str = "GPT-4 Teacher",
        description: str = "A rigorous, analytical teacher powered by GPT-4",
        **kwargs,
    ):
        super().__init__(name=name, description=description, **kwargs)
        self.model = model

        if AsyncOpenAI is None:
            raise OpenAITeacherError(
                "The 'openai' SDK is required for OpenAITeacher but is not installed.",
                hint='Install the cloud extra: pip install "aspire-si[cloud]"',
            )

        # Check for API key with helpful error message
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not resolved_key:
            raise OpenAITeacherError(
                "OPENAI_API_KEY not found.",
                **missing_api_key("OPENAI_API_KEY", "OpenAITeacher", "https://platform.openai.com/api-keys"),
            )

        self.client = AsyncOpenAI(api_key=resolved_key)

    async def challenge(
        self,
        prompt: str,
        student_response: str,
        dialogue_history: DialogueHistory | None = None,
        challenge_type: ChallengeType | None = None,
    ) -> TeacherChallenge:
        """Generate a challenge using OpenAI."""
        # Validate inputs
        self._validate_input(prompt=prompt, student_response=student_response)

        if challenge_type is None:
            challenge_type = self.select_challenge_type(dialogue_history)

        history_context = ""
        if dialogue_history and dialogue_history.turns:
            history_context = "\n\nPrevious dialogue:\n"
            for turn in dialogue_history.turns:
                history_context += f"Challenge: {turn.challenge.content}\n"
                history_context += f"Student: {turn.student_response}\n\n"

        challenge_prompt = f"""Generate a {challenge_type.value} challenge for this student response.

Original prompt: {prompt}

Student's response: {student_response}
{history_context}

Respond with JSON only:
{{
    "challenge": "Your challenge question",
    "context": "Why this challenge",
    "difficulty": 0.5
}}"""

        response = await self.client.chat.completions.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            messages=[
                {"role": "system", "content": self.get_system_prompt()},
                {"role": "user", "content": challenge_prompt},
            ],
            response_format={"type": "json_object"},
        )

        try:
            data = json.loads(response.choices[0].message.content)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            difficulty = data.get("difficulty", 0.5)
            if isinstance(difficulty, bool) or not math.isfinite(float(difficulty)):
                difficulty = 0.5
            return TeacherChallenge(
                challenge_type=challenge_type,
                content=str(data["challenge"]),
                context=data.get("context"),
                difficulty=min(1.0, max(0.0, float(difficulty))),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return TeacherChallenge(
                challenge_type=challenge_type,
                content=response.choices[0].message.content,
                difficulty=0.5,
            )

    async def evaluate(
        self,
        prompt: str,
        student_response: str,
        dialogue_history: DialogueHistory | None = None,
        generate_improved: bool = True,
    ) -> TeacherEvaluation:
        """Evaluate using OpenAI."""
        # Validate inputs
        self._validate_input(prompt=prompt, student_response=student_response)

        history_context = ""
        if dialogue_history and dialogue_history.turns:
            history_context = "\n\nDialogue history:\n"
            for turn in dialogue_history.turns:
                history_context += f"Challenge: {turn.challenge.content}\n"
                history_context += f"Student: {turn.student_response}\n\n"

        dimensions_list = ", ".join([d.value for d in self.evaluation_dimensions])

        eval_prompt = f"""Evaluate this student response.

Original prompt: {prompt}
Student's response: {student_response}
{history_context}

Dimensions: {dimensions_list}

Respond with JSON:
{{
    "overall_score": 7.5,
    "dimension_scores": [{{"dimension": "correctness", "score": 8.0, "explanation": "..."}}],
    "reasoning": "...",
    "strengths": [],
    "weaknesses": [],
    "suggestions": [],
    {'"improved_response": "..."' if generate_improved else ""}
}}"""

        response = await self.client.chat.completions.create(
            model=self.model,
            max_tokens=self.max_tokens * 2,
            temperature=0.3,
            messages=[
                {"role": "system", "content": self.get_system_prompt()},
                {"role": "user", "content": eval_prompt},
            ],
            response_format={"type": "json_object"},
        )

        try:
            data = json.loads(response.choices[0].message.content)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")

            raw_overall = data["overall_score"]
            if isinstance(raw_overall, bool):
                raise ValueError("overall_score must be numeric")
            overall_score = float(raw_overall)
            if not math.isfinite(overall_score):
                raise ValueError("overall_score must be finite")

            raw_dims = data.get("dimension_scores")
            dimension_scores = []
            for ds in raw_dims if isinstance(raw_dims, list) else []:
                if not isinstance(ds, dict):
                    continue
                try:
                    dim = EvaluationDimension(ds["dimension"])
                    raw_ds_score = ds["score"]
                    if isinstance(raw_ds_score, bool):
                        continue
                    ds_score = float(raw_ds_score)
                    if not math.isfinite(ds_score):
                        continue
                    dimension_scores.append(
                        DimensionScore(
                            dimension=dim,
                            score=min(10.0, max(0.0, ds_score)),
                            explanation=str(ds.get("explanation", "")),
                        )
                    )
                except (ValueError, KeyError, TypeError):
                    continue

            return TeacherEvaluation(
                overall_score=min(10.0, max(0.0, overall_score)),
                dimension_scores=dimension_scores,
                reasoning=str(data.get("reasoning", "")),
                improved_response=data.get("improved_response"),
                strengths=[str(s) for s in data.get("strengths") or []]
                if isinstance(data.get("strengths"), list)
                else [],
                weaknesses=[str(s) for s in data.get("weaknesses") or []]
                if isinstance(data.get("weaknesses"), list)
                else [],
                suggestions=[str(s) for s in data.get("suggestions") or []]
                if isinstance(data.get("suggestions"), list)
                else [],
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return TeacherEvaluation(
                overall_score=5.0,
                dimension_scores=[],
                reasoning=response.choices[0].message.content,
            )
