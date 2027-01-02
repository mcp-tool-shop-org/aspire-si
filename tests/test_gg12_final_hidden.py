"""GG12 unit tests for PEFT/LoRA backbone unwrapping in `aspire.judge.final_hidden` (CPU-only)."""

from types import SimpleNamespace

import torch

from aspire.judge import _unwrap_backbone, _uses_prompt_learning, final_hidden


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


def test_uses_prompt_learning_detects_prompt_encoder_and_plain_models() -> None:
    plain = _Backbone()
    assert _uses_prompt_learning(plain) is False

    with_encoder = SimpleNamespace(prompt_encoder=torch.nn.Linear(4, 4))
    assert _uses_prompt_learning(with_encoder) is True
    assert _unwrap_backbone(with_encoder) is None


def test_unwrap_backbone_handles_dead_lm_head_depth_cap_and_cycles() -> None:
    # Wrapper with lm_head whose base_model/model/transformer are absent or also have lm_head
    inner_with_head = torch.nn.Module()
    inner_with_head.lm_head = torch.nn.Linear(4, 4)
    outer_with_head = torch.nn.Module()
    outer_with_head.lm_head = torch.nn.Linear(4, 4)
    outer_with_head.base_model = inner_with_head
    outer_with_head.model = None
    outer_with_head.transformer = None
    assert _unwrap_backbone(outer_with_head) is None

    # 7-layer chain with no lm_head exhausts the 6-step unwrap cap cleanly
    node = torch.nn.Module()
    for _ in range(7):
        parent = torch.nn.Module()
        parent.base_model = node
        node = parent
    assert _unwrap_backbone(node) is None

    # Cyclic base_model references terminate cleanly via the seen guard
    a = torch.nn.Module()
    b = torch.nn.Module()
    a._modules["base_model"] = b
    object.__setattr__(b, "base_model", a)
    assert _unwrap_backbone(a) is None


def test_final_hidden_falls_back_when_no_backbone_or_no_last_hidden_state() -> None:
    class _PlainLM(torch.nn.Module):
        def forward(self, input_ids, attention_mask=None, **kwargs):
            b, s = input_ids.shape
            return SimpleNamespace(hidden_states=(torch.full((b, s, 8), 4.0),))

    ids = torch.zeros((1, 2), dtype=torch.long)
    mask = torch.ones((1, 2), dtype=torch.long)
    out = final_hidden(_PlainLM(), ids, mask)
    assert torch.all(out == 4.0)

    class _NoLastHiddenBackbone(torch.nn.Module):
        hidden_size = 8

        def forward(self, input_ids, attention_mask=None, **kwargs):
            return SimpleNamespace()

    causal = _CausalLM(_NoLastHiddenBackbone())
    out2 = final_hidden(causal, ids, mask)
    assert torch.all(out2 == 2.0)
    assert causal.outer_called
