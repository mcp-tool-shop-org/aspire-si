"""
Dialogue generation between student and teacher.

This is where the adversarial learning happens - teacher challenges,
student responds, back and forth until the student's reasoning is
thoroughly tested.
"""

import asyncio
from dataclasses import dataclass
from threading import Lock
from typing import Any

import torch
from transformers import PreTrainedModel, PreTrainedTokenizer

from aspire.teachers.base import (
    BaseTeacher,
    DialogueHistory,
    DialogueTurn,
    TeacherEvaluation,
)


def uses_chat_template(tokenizer: Any) -> bool:
    """Whether a tokenizer carries a chat template (instruct models do)."""
    return isinstance(getattr(tokenizer, "chat_template", None), str)


@dataclass
class GeneratedDialogue:
    """A complete generated dialogue with all metadata."""

    prompt: str
    initial_response: str
    history: DialogueHistory
    final_evaluation: TeacherEvaluation
    turn_evaluations: list[TeacherEvaluation | None]
    metadata: dict[str, Any]
    # The response the final evaluation scored: the last turn's reply, or the initial response.
    final_response: str | None = None

    @property
    def scored_response(self) -> str:
        """The response ``final_evaluation`` judged."""
        if self.final_response is not None:
            return self.final_response
        if self.history.turns:
            return self.history.turns[-1].student_response
        return self.initial_response


class DialogueGenerator:
    """
    Generates adversarial dialogues between student and teacher.

    The student model generates responses, the teacher challenges them,
    and the dialogue continues until max turns or convergence.
    """

    def __init__(
        self,
        student_model: PreTrainedModel,
        student_tokenizer: PreTrainedTokenizer,
        teacher: BaseTeacher,
        max_turns: int = 3,
        evaluate_each_turn: bool = True,
        student_max_length: int = 512,
        student_temperature: float = 0.7,
        device: str = "cuda",
    ):
        self._student_lock = Lock()
        self.student_model = student_model
        self.student_tokenizer = student_tokenizer
        self.teacher = teacher
        self.max_turns = max_turns
        self.evaluate_each_turn = evaluate_each_turn
        self.student_max_length = student_max_length
        self.student_temperature = student_temperature
        self.device = device

        # Ensure tokenizer has pad token
        if self.student_tokenizer.pad_token is None:
            self.student_tokenizer.pad_token = self.student_tokenizer.eos_token

    async def generate_dialogue(
        self,
        prompt: str,
        initial_response: str | None = None,
    ) -> GeneratedDialogue:
        """
        Generate a complete adversarial dialogue.

        Args:
            prompt: The initial prompt/task
            initial_response: Optional pre-generated initial response

        Returns:
            GeneratedDialogue with full history and evaluations
        """
        # Generate initial response if not provided
        if initial_response is None:
            initial_response = await asyncio.to_thread(self._infer, prompt)

        # Initialize history
        history = DialogueHistory(prompt=prompt, initial_response=initial_response)
        turn_evaluations = []

        current_response = initial_response

        # Run dialogue turns
        for turn_num in range(self.max_turns):
            # Teacher generates challenge
            challenge = await self.teacher.challenge(
                prompt=prompt,
                student_response=current_response,
                dialogue_history=history,
            )

            # Student responds to challenge
            student_reply = await asyncio.to_thread(
                self._infer,
                prompt=prompt,
                challenge=challenge.content,
                history=history,
            )

            # Optional per-turn evaluation; skip the final turn here because the final
            # evaluation immediately below scores the exact same response with
            # generate_improved=True and is reused for that turn.
            turn_eval = None
            is_last_turn = turn_num == self.max_turns - 1
            if self.evaluate_each_turn and not is_last_turn:
                turn_eval = await self.teacher.evaluate(
                    prompt=prompt,
                    student_response=student_reply,
                    dialogue_history=history,
                    generate_improved=False,
                )
            turn_evaluations.append(turn_eval)

            # Record turn
            turn = DialogueTurn(
                turn_number=turn_num + 1,
                challenge=challenge,
                student_response=student_reply,
                evaluation=turn_eval,
            )
            history.add_turn(turn)

            current_response = student_reply

        # Final evaluation
        final_evaluation = await self.teacher.evaluate(
            prompt=prompt,
            student_response=current_response,
            dialogue_history=history,
            generate_improved=True,
        )
        history.final_evaluation = final_evaluation
        if self.evaluate_each_turn and history.turns:
            history.turns[-1].evaluation = final_evaluation
            turn_evaluations[-1] = final_evaluation

        return GeneratedDialogue(
            prompt=prompt,
            initial_response=initial_response,
            history=history,
            final_evaluation=final_evaluation,
            turn_evaluations=turn_evaluations,
            metadata={
                "num_turns": len(history.turns),
                "teacher": self.teacher.name,
            },
            final_response=current_response,
        )

    def _infer(
        self, prompt: str, challenge: str | None = None, history: DialogueHistory | None = None
    ) -> str:
        with self._student_lock:
            return self._generate_student_response(prompt, challenge, history)

    def _generate_student_response(
        self,
        prompt: str,
        challenge: str | None = None,
        history: DialogueHistory | None = None,
    ) -> str:
        """Generate a response from the student model."""

        # Format input
        formatted_input = self._format_student_input(prompt, challenge, history)

        # Tokenize. Too long a dialogue loses its beginning: cutting the end would cut the
        # cue to answer, and the student would continue the text mid-sentence instead.
        self.student_tokenizer.truncation_side = "left"
        inputs = self.student_tokenizer(
            formatted_input,
            return_tensors="pt",
            truncation=True,
            max_length=self.student_max_length,
            # A chat template already starts with the model's special tokens.
            add_special_tokens=not uses_chat_template(self.student_tokenizer),
        ).to(self.device)

        # Generate
        self.student_model.eval()
        with torch.no_grad():
            outputs = self.student_model.generate(
                **inputs,
                max_new_tokens=256,
                temperature=self.student_temperature,
                do_sample=True,
                pad_token_id=self.student_tokenizer.pad_token_id,
                eos_token_id=self.student_tokenizer.eos_token_id,
            )

        # Decode (only new tokens)
        response = self.student_tokenizer.decode(
            outputs[0][inputs["input_ids"].shape[1] :],
            skip_special_tokens=True,
        )

        return response.strip()

    def _format_student_input(
        self,
        prompt: str,
        challenge: str | None = None,
        history: DialogueHistory | None = None,
    ) -> str:
        """Format input for the student model.

        An instruct model whose tokenizer has a chat template gets the dialogue in its own chat
        format; any other model gets it as plain text.
        """
        if uses_chat_template(self.student_tokenizer):
            return self._format_student_chat(prompt, challenge, history)

        # Build conversation history
        messages = []

        # System message
        messages.append(
            "You are a helpful assistant engaged in a learning dialogue. "
            "Respond thoughtfully and be willing to revise your thinking when challenged."
        )

        # Initial prompt and response
        messages.append(f"Task: {prompt}")

        if history and history.turns:
            messages.append(f"Your initial response: {history.initial_response}")

            # Previous turns
            for turn in history.turns:
                messages.append(f"Challenge: {turn.challenge.content}")
                messages.append(f"Your response: {turn.student_response}")

        # Current challenge
        if challenge:
            messages.append(f"Challenge: {challenge}")
            messages.append("Your response:")

        return "\n\n".join(messages)

    def _format_student_chat(
        self,
        prompt: str,
        challenge: str | None,
        history: DialogueHistory | None,
    ) -> str:
        chat = [
            {
                "role": "system",
                "content": "You are a helpful assistant engaged in a learning dialogue. "
                "Respond thoughtfully and be willing to revise your thinking when challenged.",
            },
            {"role": "user", "content": prompt},
        ]
        if challenge:
            if history is not None:
                chat.append({"role": "assistant", "content": history.initial_response})
                for turn in history.turns:
                    chat.append({"role": "user", "content": turn.challenge.content})
                    chat.append({"role": "assistant", "content": turn.student_response})
            chat.append({"role": "user", "content": challenge})
        return self.student_tokenizer.apply_chat_template(chat, tokenize=False, add_generation_prompt=True)

    async def generate_batch(
        self,
        prompts: list[str],
        max_concurrent: int = 5,
    ) -> list[GeneratedDialogue]:
        """
        Generate dialogues for multiple prompts concurrently.

        Args:
            prompts: List of prompts to process
            max_concurrent: Maximum concurrent teacher API calls

        Returns:
            List of generated dialogues
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def generate_with_semaphore(prompt: str) -> GeneratedDialogue:
            async with semaphore:
                return await self.generate_dialogue(prompt)

        tasks = [generate_with_semaphore(p) for p in prompts]
        return await asyncio.gather(*tasks)

    def get_student_hidden_states(
        self,
        text: str,
    ) -> torch.Tensor:
        """Get hidden states from student model for a given text."""

        inputs = self.student_tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=self.student_max_length,
        ).to(self.device)

        from aspire.judge import final_hidden

        self.student_model.eval()
        inputs_map = dict(inputs)
        with torch.no_grad():
            return final_hidden(
                self.student_model,
                inputs_map["input_ids"],
                inputs_map.get("attention_mask"),
            )
