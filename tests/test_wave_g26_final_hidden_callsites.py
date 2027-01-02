"""Wave G26 [508ed329] — ensure SharedEncoderCritic, DialogueGenerator, and SeparateCritic avoid lm_head logits and intermediate hidden states."""

from __future__ import annotations

from types import SimpleNamespace

import torch
import torch.nn as nn

from aspire.critic.separate import SeparateCritic
from aspire.critic.shared import SharedEncoderCritic
from aspire.dialogue.generator import DialogueGenerator
from aspire.judge import final_hidden


class _DummyBackbone(nn.Module):
    def __init__(self, hidden_size: int = 16):
        super().__init__()
        self.proj = nn.Linear(hidden_size, hidden_size)
        self.calls: list[dict] = []

    def forward(self, input_ids, attention_mask=None, **kwargs):
        self.calls.append({"input_ids": input_ids, "attention_mask": attention_mask, **kwargs})
        b, s = input_ids.shape
        hidden = torch.ones((b, s, self.proj.in_features), dtype=torch.float32) * 0.25
        return SimpleNamespace(last_hidden_state=self.proj(hidden))


class _CausalLMWithForbiddenHead(nn.Module):
    def __init__(self, hidden_size: int = 16):
        super().__init__()
        self.config = SimpleNamespace(hidden_size=hidden_size)
        self.model = _DummyBackbone(hidden_size)
        self.lm_head = nn.Linear(hidden_size, 32)

    def forward(self, *args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("full causal LM forward / lm_head must not be called")


class _PeftLoraWrapper(nn.Module):
    """Mimics PeftModelForCausalLM -> LoraModel -> CausalLM."""

    def __init__(self, inner: _CausalLMWithForbiddenHead):
        super().__init__()
        self.config = inner.config
        self.peft_config = {"default": SimpleNamespace(is_prompt_learning=False)}
        self.base_model = nn.Module()
        self.base_model.model = inner

    def forward(self, *args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("PEFT outer forward must be bypassed by final_hidden")


class _DummyTokenizer:
    pad_token = "<pad>"
    eos_token = "<eos>"
    pad_token_id = 0
    eos_token_id = 1

    def __call__(self, text, **kwargs):
        ids = torch.tensor([[1, 2, 3, 4]], dtype=torch.long)
        mask = torch.ones_like(ids)
        return SimpleNamespace(
            data={"input_ids": ids, "attention_mask": mask},
            to=lambda device: {"input_ids": ids, "attention_mask": mask},
        )


def test_final_hidden_supports_optional_attention_mask():
    causal = _CausalLMWithForbiddenHead(hidden_size=16)
    peft = _PeftLoraWrapper(causal)
    ids = torch.tensor([[1, 2, 3]], dtype=torch.long)

    out = final_hidden(peft, ids)
    assert out.shape == (1, 3, 16)
    assert len(causal.model.calls) == 1
    assert causal.model.calls[0]["output_hidden_states"] is False
    assert causal.model.calls[0]["use_cache"] is False
    assert causal.model.calls[0]["attention_mask"] is None


def test_shared_encoder_critic_uses_final_hidden_without_lm_head():
    causal = _CausalLMWithForbiddenHead(hidden_size=16)
    peft = _PeftLoraWrapper(causal)
    critic = SharedEncoderCritic(
        student_model=peft,
        hidden_dim=16,
        reasoning_dim=8,
        use_adapters=True,
        adapter_dim=4,
    )
    ids = torch.tensor([[1, 2, 3], [4, 5, 6]], dtype=torch.long)
    mask = torch.ones_like(ids)

    out = critic(input_ids=ids, attention_mask=mask)
    assert out.score.shape == (2,)
    assert out.reasoning_embedding.shape == (2, 8)
    assert len(causal.model.calls) == 1
    assert causal.model.calls[0]["output_hidden_states"] is False

    # Also works when attention_mask is omitted
    out_nomask = critic(input_ids=ids)
    assert out_nomask.score.shape == (2,)
    assert len(causal.model.calls) == 2


def test_dialogue_generator_get_student_hidden_states_uses_final_hidden():
    causal = _CausalLMWithForbiddenHead(hidden_size=16)
    peft = _PeftLoraWrapper(causal)
    gen = DialogueGenerator(
        student_model=peft,
        student_tokenizer=_DummyTokenizer(),
        teacher=SimpleNamespace(name="stub"),
        device="cpu",
    )

    hidden = gen.get_student_hidden_states("hello world")
    assert hidden.shape == (1, 4, 16)
    assert len(causal.model.calls) == 1
    assert causal.model.calls[0]["output_hidden_states"] is False
    assert causal.model.calls[0]["use_cache"] is False


def test_separate_critic_disables_intermediate_hidden_states():
    recorded: list[dict] = []

    class _FakeEncoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.device = torch.device("cpu")
            self.linear = nn.Linear(16, 16)

        def forward(self, input_ids, attention_mask=None, output_hidden_states=False):
            recorded.append({"output_hidden_states": output_hidden_states})
            b, s = input_ids.shape
            h = torch.ones((b, s, 16), dtype=torch.float32) * 0.5
            return SimpleNamespace(last_hidden_state=self.linear(h), pooler_output=None)

    critic = SeparateCritic.__new__(SeparateCritic)
    nn.Module.__init__(critic)
    critic.encoder = _FakeEncoder()
    critic.tokenizer = None
    critic.num_dimensions = 0
    critic.projection = nn.Linear(16, 8)
    critic.score_head = nn.Linear(8, 1)
    critic.reasoning_head = nn.Linear(8, 4)

    ids = torch.tensor([[1, 2, 3]], dtype=torch.long)
    mask = torch.ones_like(ids)
    out = critic(input_ids=ids, attention_mask=mask)
    assert out.score.shape == (1,)
    assert recorded == [{"output_hidden_states": False}]
