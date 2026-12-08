"""
Claude-based teacher implementation.
"""

import json
import math
import os
import re

try:
    import anthropic
except ImportError:  # pragma: no cover - anthropic is an optional [cloud] extra
    anthropic = None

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


class ClaudeTeacherError(AspireError):
    """Error specific to Claude teacher operations."""

    code = "ASPIRE_CLAUDE_TEACHER"


DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"

# Models that reject a non-default temperature (a 400): Claude Fable, Mythos, Opus 4.7 and later,
# and Sonnet 5 and later. Older models still take one.
_FIXED_SAMPLING = re.compile(r"^claude-(fable|mythos|opus-4-[78]|opus-[5-9]|sonnet-[5-9])")


def accepts_temperature(model: str) -> bool:
    """Whether a Claude model takes a `temperature` other than its default."""
    return not _FIXED_SAMPLING.match(model)


def reply_text(response) -> str:
    """The text of a reply: its text blocks, skipping thinking blocks a current model returns first.

    A declined request (stop reason `refusal`) has no answer to read and raises instead.
    """
    if getattr(response, "stop_reason", None) == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None)
        raise ClaudeTeacherError(
            "Claude declined to answer this request" + (f" ({category})." if category else "."),
            hint="Check the prompt that was being judged, or use another teacher for it.",
        )
    texts = []
    for block in response.content:
        kind = getattr(block, "type", None)
        if isinstance(kind, str) and kind != "text":
            continue
        texts.append(block.text)
    return "".join(texts)


class ClaudeTeacher(BaseTeacher):
    """
    Teacher powered by Claude API.

    Claude excels at nuanced evaluation, Socratic questioning, and
    generating thoughtful feedback. This is the recommended default teacher.
    """

    def __init__(
        self,
        model: str = DEFAULT_CLAUDE_MODEL,
        api_key: str | None = None,
        name: str = "Claude Teacher",
        description: str = "A thoughtful, nuanced teacher powered by Claude",
        **kwargs,
    ):
        super().__init__(name=name, description=description, **kwargs)
        self.model = model

        if anthropic is None:
            raise ClaudeTeacherError(
                "The 'anthropic' SDK is required for ClaudeTeacher but is not installed.",
                hint='Install the cloud extra: pip install "aspire-si[cloud]"',
            )

        # Check for API key with helpful error message
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not resolved_key:
            raise ClaudeTeacherError(
                "ANTHROPIC_API_KEY not found.",
                **missing_api_key("ANTHROPIC_API_KEY", "ClaudeTeacher", "https://console.anthropic.com/settings/keys"),
            )

        self.client = anthropic.AsyncAnthropic(api_key=resolved_key)

    def _sampling(self, temperature: float) -> dict:
        """`temperature`, for the models that accept one."""
        return {"temperature": temperature} if accepts_temperature(self.model) else {}

    async def challenge(
        self,
        prompt: str,
        student_response: str,
        dialogue_history: DialogueHistory | None = None,
        challenge_type: ChallengeType | None = None,
    ) -> TeacherChallenge:
        """Generate a challenge using Claude."""
        # Validate inputs
        self._validate_input(prompt=prompt, student_response=student_response)

        if challenge_type is None:
            challenge_type = self.select_challenge_type(dialogue_history)

        # Build context from history
        history_context = ""
        if dialogue_history and dialogue_history.turns:
            history_context = "\n\nPrevious dialogue:\n"
            for turn in dialogue_history.turns:
                history_context += f"Challenge: {turn.challenge.content}\n"
                history_context += f"Student: {turn.student_response}\n\n"

        challenge_prompt = f"""You are generating a {challenge_type.value} challenge for a student.

Original prompt: {prompt}

Student's response: {student_response}
{history_context}

Generate a {challenge_type.value} challenge. This means:
{self._get_challenge_description(challenge_type)}

Respond with JSON:
{{
    "challenge": "Your challenge question or statement",
    "context": "Brief explanation of why you chose this challenge",
    "difficulty": 0.5  // 0.0 to 1.0
}}"""

        response = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            **self._sampling(self.temperature),
            system=self.get_system_prompt(),
            messages=[{"role": "user", "content": challenge_prompt}],
        )

        # Parse response
        try:
            content = reply_text(response)
            # Extract JSON from response (handle markdown code blocks)
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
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
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError):
            # Fallback: use raw response as challenge
            return TeacherChallenge(
                challenge_type=challenge_type,
                content=reply_text(response),
                difficulty=0.5,
            )

    async def evaluate(
        self,
        prompt: str,
        student_response: str,
        dialogue_history: DialogueHistory | None = None,
        generate_improved: bool = True,
    ) -> TeacherEvaluation:
        """Evaluate a student response using Claude."""
        # Validate inputs
        self._validate_input(prompt=prompt, student_response=student_response)

        # Build context from history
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

Evaluate on these dimensions: {dimensions_list}

{"Also provide an improved version of the response." if generate_improved else ""}

Respond with JSON:
{{
    "overall_score": 7.5,  // 0-10
    "dimension_scores": [
        {{"dimension": "correctness", "score": 8.0, "explanation": "..."}},
        // ... for each dimension
    ],
    "reasoning": "Overall evaluation reasoning",
    "strengths": ["strength 1", "strength 2"],
    "weaknesses": ["weakness 1", "weakness 2"],
    "suggestions": ["suggestion 1", "suggestion 2"],
    {'"improved_response": "Better version of the response"' if generate_improved else ""}
}}"""

        response = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens * 2,  # More tokens for detailed eval
            **self._sampling(0.3),  # Lower temperature for consistent evaluation, where allowed
            system=self.get_system_prompt(),
            messages=[{"role": "user", "content": eval_prompt}],
        )

        # Parse response
        try:
            content = reply_text(response)
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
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
            # Fallback: return basic evaluation
            return TeacherEvaluation(
                overall_score=5.0,
                dimension_scores=[],
                reasoning=reply_text(response),
            )

    def _get_challenge_description(self, challenge_type: ChallengeType) -> str:
        """Get description of what each challenge type means."""
        descriptions = {
            ChallengeType.PROBE_REASONING: "Ask 'why' or 'how' to probe the reasoning behind the answer",
            ChallengeType.EDGE_CASE: "Present an edge case or unusual scenario that tests the limits",
            ChallengeType.DEVILS_ADVOCATE: "Argue the opposite position to test conviction and reasoning",
            ChallengeType.SOCRATIC: "Ask questions that reveal hidden assumptions or gaps in logic",
            ChallengeType.CLARIFICATION: "Ask for clarification on vague or ambiguous points",
            ChallengeType.EXTENSION: "Ask how the reasoning extends to related domains or scenarios",
            ChallengeType.CONTRADICTION: "Point out apparent contradictions or inconsistencies",
            ChallengeType.STEELMAN: "Ask for the strongest counter-argument to their position",
            ChallengeType.EMOTIONAL: "Explore emotional or human impact dimensions",
            ChallengeType.PRACTICAL: "Ask about practical implementation or real-world application",
            ChallengeType.ETHICAL: "Explore ethical implications or moral dimensions",
            ChallengeType.CREATIVE: "Encourage alternative approaches or novel perspectives",
        }
        return descriptions.get(challenge_type, "Ask a challenging follow-up question")
