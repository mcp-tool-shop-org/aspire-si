"""GG12 unit tests for PEFT/LoRA backbone unwrapping in `aspire.judge.final_hidden` (CPU-only)."""

from types import SimpleNamespace

import torch

from aspire.judge import final_hidden


class _Backbone(torch.nn.Module):
    def __init__(self, hidden_size: int = 8) -> None:
        super().__init__()
        self.hidden_size = hidden_size
        self.calls: list[dict] = []

    def forward(self, input_ids, attention_mask=None, **kwargs):
        self.calls.append(kwargs)
        b, s = input_ids.shape
        return SimpleNamespace(last_hidden_state=torch.ones((b, s, self.hidden_size)))


class _CausalLM(torch.nn.Module):
    def __init__(self, backbone: _Backbone) -> None:
        super().__init__()
        self.model = backbone
        self.base_model = backbone
        self.lm_head = torch.nn.Linear(backbone.hidden_size, 16)
        self.outer_called = False

    def forward(self, input_ids, attention_mask=None, **kwargs):
        self.outer_called = True
        b, s = input_ids.shape
        return SimpleNamespace(hidden_states=(torch.full((b, s, 8), 2.0),))


class _LoraModel(torch.nn.Module):
    def __init__(self, causal_lm: _CausalLM) -> None:
        super().__init__()
        self.model = causal_lm


class _PeftForCausalLM(torch.nn.Module):
    def __init__(self, causal_lm: _CausalLM, *, is_prompt_learning: bool = False) -> None:
        super().__init__()
        self.base_model = _LoraModel(causal_lm)
        self.peft_config = {"default": SimpleNamespace(is_prompt_learning=is_prompt_learning)}
        self.outer_called = False

    def forward(self, input_ids, attention_mask=None, **kwargs):
        self.outer_called = True
        b, s = input_ids.shape
        return SimpleNamespace(hidden_states=(torch.full((b, s, 8), 3.0),))


def test_final_hidden_unwraps_peft_lora_without_computing_logits() -> None:
    backbone = _Backbone()
    causal = _CausalLM(backbone)
    peft_student = _PeftForCausalLM(causal, is_prompt_learning=False)
    ids = torch.zeros((2, 4), dtype=torch.long)
    mask = torch.ones((2, 4), dtype=torch.long)

    hidden = final_hidden(peft_student, ids, mask)

    assert hidden.shape == (2, 4, 8)
    assert torch.all(hidden == 1.0)
    assert not peft_student.outer_called
    assert not causal.outer_called
    assert len(backbone.calls) == 1
    assert backbone.calls[0]["use_cache"] is False
    assert backbone.calls[0]["output_hidden_states"] is False


def test_final_hidden_preserves_outer_forward_for_prompt_learning_peft() -> None:
    backbone = _Backbone()
    causal = _CausalLM(backbone)
    peft_prompt = _PeftForCausalLM(causal, is_prompt_learning=True)
    ids = torch.zeros((1, 3), dtype=torch.long)
    mask = torch.ones((1, 3), dtype=torch.long)

    hidden = final_hidden(peft_prompt, ids, mask)

    assert torch.all(hidden == 3.0)
    assert peft_prompt.outer_called
    assert len(backbone.calls) == 0
