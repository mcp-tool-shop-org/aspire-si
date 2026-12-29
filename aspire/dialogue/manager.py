"""
Dialogue manager - orchestrates dialogue generation and caching.
"""

import asyncio
import hashlib
import json
import math
from collections.abc import Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile

from aspire import __version__ as _aspire_version
from aspire.dialogue.generator import DialogueGenerator, GeneratedDialogue
from aspire.teachers.base import (
    DialogueHistory,
    DimensionScore,
    EvaluationDimension,
    TeacherEvaluation,
)

# The metadata key under which the cache signature (the generation-relevant config and seed a
# dialogue was produced under) is stored in each cache file.
_SIGNATURE_KEY = "cache_signature"


def _canonical_signature(signature: dict) -> str:
    """A stable JSON string for a cache signature, so equal configs hash the same."""
    return json.dumps(signature, sort_keys=True, default=str)


def _evaluation_from_dict(data: dict) -> TeacherEvaluation:
    """A teacher evaluation back from ``TeacherEvaluation.to_dict()``."""
    if not isinstance(data, dict):
        raise TypeError("Evaluation data must be a dict")
    raw_overall = data["overall_score"]
    if isinstance(raw_overall, bool):
        raise ValueError("overall_score must be numeric")
    overall_score = float(raw_overall)
    if not math.isfinite(overall_score):
        raise ValueError("overall_score must be finite")

    dimension_scores = []
    raw_dims = data.get("dimension_scores")
    for item in raw_dims if isinstance(raw_dims, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            dimension = EvaluationDimension(item["dimension"])
            raw_score = item["score"]
            if isinstance(raw_score, bool):
                continue
            score = float(raw_score)
            if not math.isfinite(score):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        dimension_scores.append(DimensionScore(dimension, score, str(item.get("explanation", ""))))
    return TeacherEvaluation(
        overall_score=overall_score,
        dimension_scores=dimension_scores,
        reasoning=str(data["reasoning"]),
        improved_response=data.get("improved_response"),
        strengths=data.get("strengths", []) if isinstance(data.get("strengths"), list) else [],
        weaknesses=data.get("weaknesses", []) if isinstance(data.get("weaknesses"), list) else [],
        suggestions=data.get("suggestions", []) if isinstance(data.get("suggestions"), list) else [],
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata"), dict) else {},
    )


def _dialogue_from_dict(data: dict) -> GeneratedDialogue:
    """A cached dialogue: the prompt, both responses and the final evaluation in full.

    The turns are not rebuilt; the response the final evaluation scored is kept, falling back
    to the last cached turn's reply for caches written before it was stored.
    """
    if not isinstance(data, dict):
        raise TypeError("Dialogue data must be a dict")
    raw_turns = data.get("turns")
    turns = raw_turns if isinstance(raw_turns, list) else []
    final_response = data.get("final_response")
    if final_response is None:
        final_response = (
            turns[-1]["response"] if turns and isinstance(turns[-1], dict) else data["initial_response"]
        )
    return GeneratedDialogue(
        prompt=data["prompt"],
        initial_response=data["initial_response"],
        history=DialogueHistory(prompt=data["prompt"], initial_response=data["initial_response"]),
        final_evaluation=_evaluation_from_dict(data["final_evaluation"]),
        turn_evaluations=[],
        metadata=data.get("metadata", {}) if isinstance(data.get("metadata"), dict) else {},
        final_response=final_response,
    )


class DialogueManager:
    """
    Manages dialogue generation, caching, and retrieval.

    Handles:
    - Caching generated dialogues to avoid redundant API calls
    - Batching prompts for efficient generation
    - Loading/saving dialogue datasets
    """

    def __init__(
        self,
        generator: DialogueGenerator,
        cache_dir: Path | None = None,
        use_cache: bool = True,
        seed: int | None = None,
        cache_signature: dict | None = None,
    ):
        self.generator = generator
        self.cache_dir = cache_dir or Path("dialogue_cache")
        self.use_cache = use_cache
        self.seed = seed
        # Extra signature fields the caller pins (e.g. the student's configured model name, which
        # the loaded model may not carry); merged over the values read live from the generator.
        self._signature_overrides = dict(cache_signature or {})

        if use_cache:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def cache_signature(self) -> dict:
        """The generation-relevant config a dialogue depends on, read live from the generator.

        Runs that share an ``output_dir`` (and therefore a cache) must not reuse each other's
        dialogues when any of this differs: a reused dialogue was produced by a different student,
        teacher, turn budget, sampling setting, seed, or aspire version. Folding it into the cache
        key means a mismatch lands on a different file (a miss that regenerates), and storing it in
        the cache metadata lets a load reject a stale hit rather than silently trust it.
        """
        gen = self.generator
        student = getattr(gen, "student_model", None)
        student_name = None
        if student is not None:
            config = getattr(student, "config", None)
            student_name = getattr(config, "name_or_path", None) or getattr(
                student, "name_or_path", None
            )
        teacher = getattr(gen, "teacher", None)
        signature = {
            "aspire_version": _aspire_version,
            "teacher": getattr(teacher, "name", None),
            "student_model": student_name,
            "max_dialogue_turns": getattr(gen, "max_turns", None),
            "evaluate_each_turn": getattr(gen, "evaluate_each_turn", None),
            "student_max_length": getattr(gen, "student_max_length", None),
            "student_temperature": getattr(gen, "student_temperature", None),
            "seed": self.seed,
        }
        signature.update(self._signature_overrides)
        # The signature is persisted to and compared through JSON, so every value must be a JSON
        # primitive. Anything else (an unset attribute, a test double) is dropped to None so it
        # neither breaks serialization nor leaks an unstable repr into the key.
        return {
            key: (value if isinstance(value, (str, int, float, bool)) or value is None else None)
            for key, value in signature.items()
        }

    def _get_cache_key(self, prompt: str) -> str:
        """Generate cache key for a prompt.

        The key covers the full generation signature (student, teacher, turn budget, sampling,
        seed, aspire version) and not just the teacher name, so two runs sharing an ``output_dir``
        under mismatched config/seed can never collide on the same cache file.
        """
        key_string = f"{_canonical_signature(self.cache_signature)}:{prompt}"
        return hashlib.md5(key_string.encode()).hexdigest()

    def _get_cache_path(self, prompt: str) -> Path:
        """Get cache file path for a prompt."""
        return self.cache_dir / f"{self._get_cache_key(prompt)}.json"

    def _load_from_cache(self, prompt: str) -> GeneratedDialogue | None:
        """Load dialogue from cache if available."""
        if not self.use_cache:
            return None

        cache_path = self._get_cache_path(prompt)
        if not cache_path.exists():
            return None

        try:
            with open(cache_path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return None

            # A cached entry whose stored signature differs from this run's is a mismatched
            # dialogue (different config/seed): treat it as a miss so it regenerates rather than
            # being silently reused. Entries without a signature predate this field and are
            # accepted for backward compatibility.
            cached_signature = data.get(_SIGNATURE_KEY)
            if cached_signature is not None:
                if not isinstance(cached_signature, dict):
                    return None
                if _canonical_signature(cached_signature) != _canonical_signature(self.cache_signature):
                    return None

            return _dialogue_from_dict(data)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, UnicodeDecodeError, OSError):
            return None

    def _save_to_cache(self, dialogue: GeneratedDialogue) -> None:
        """Save dialogue to cache."""
        if not self.use_cache:
            return

        cache_path = self._get_cache_path(dialogue.prompt)

        # Serialize dialogue
        data = {
            "prompt": dialogue.prompt,
            "initial_response": dialogue.initial_response,
            "final_response": dialogue.scored_response,
            "final_evaluation": dialogue.final_evaluation.to_dict(),
            "metadata": dialogue.metadata,
            _SIGNATURE_KEY: self.cache_signature,
            "turns": [
                {
                    "challenge": turn.challenge.content,
                    "response": turn.student_response,
                    "evaluation": turn.evaluation.to_dict() if turn.evaluation else None,
                }
                for turn in dialogue.history.turns
            ],
        }

        # Concurrent readers must see either the previous snapshot or the complete new one.
        f = NamedTemporaryFile(dir=cache_path.parent, mode="w", encoding="utf-8", delete=False)
        temp = Path(f.name)
        try:
            with f:
                json.dump(data, f, indent=2)
            temp.replace(cache_path)
        finally:
            temp.unlink(missing_ok=True)

    async def get_dialogue(
        self,
        prompt: str,
        force_regenerate: bool = False,
    ) -> GeneratedDialogue:
        """
        Get dialogue for a prompt, using cache if available.

        Args:
            prompt: The prompt to generate dialogue for
            force_regenerate: If True, ignore cache and regenerate

        Returns:
            Generated dialogue
        """
        # Check cache first
        if not force_regenerate:
            cached = await asyncio.to_thread(self._load_from_cache, prompt)
            if cached is not None:
                return cached

        # Generate new dialogue
        dialogue = await self.generator.generate_dialogue(prompt)

        # Cache it
        await asyncio.to_thread(self._save_to_cache, dialogue)

        return dialogue

    async def get_dialogues(
        self,
        prompts: list[str],
        force_regenerate: bool = False,
        max_concurrent: int = 5,
    ) -> list[GeneratedDialogue]:
        """
        Get dialogues for multiple prompts.

        Uses cache where available, generates rest in parallel.
        """
        results = [None] * len(prompts)
        to_generate = []
        generate_indices = []

        # Check cache for each prompt
        for i, prompt in enumerate(prompts):
            if not force_regenerate:
                cached = await asyncio.to_thread(self._load_from_cache, prompt)
                if cached is not None:
                    results[i] = cached
                    continue

            to_generate.append(prompt)
            generate_indices.append(i)

        # Generate missing dialogues
        if to_generate:
            generated = await self.generator.generate_batch(
                to_generate,
                max_concurrent=max_concurrent,
            )

            # Fill in results and cache
            for idx, dialogue in zip(generate_indices, generated):
                results[idx] = dialogue
                await asyncio.to_thread(self._save_to_cache, dialogue)

        return results

    def iterate_cached(self) -> Iterator[GeneratedDialogue]:
        """Iterate over all cached dialogues."""
        if not self.cache_dir.exists():
            return

        for cache_file in self.cache_dir.glob("*.json"):
            try:
                with open(cache_file, encoding="utf-8") as f:
                    data = json.load(f)

                yield _dialogue_from_dict(data)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError, UnicodeDecodeError, OSError):
                continue

    def clear_cache(self) -> int:
        """Clear all cached dialogues. Returns number cleared."""
        count = 0
        if self.cache_dir.exists():
            for cache_file in self.cache_dir.glob("*.json"):
                cache_file.unlink()
                count += 1
        return count

    def cache_stats(self) -> dict:
        """Get cache statistics."""
        if not self.cache_dir.exists():
            return {"count": 0, "size_bytes": 0}

        files = list(self.cache_dir.glob("*.json"))
        total_size = sum(f.stat().st_size for f in files)

        return {
            "count": len(files),
            "size_bytes": total_size,
            "size_mb": total_size / (1024 * 1024),
        }
