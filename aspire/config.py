"""
Configuration for ASPIRE training.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


def _default_device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class StudentConfig(BaseModel):
    """Configuration for the student model being fine-tuned."""

    model_name_or_path: str = "microsoft/Phi-3-mini-4k-instruct"
    trust_remote_code: bool = False
    load_in_8bit: bool = False
    load_in_4bit: bool = True
    use_gradient_checkpointing: bool = True
    max_length: int = 2048

    # LoRA config
    use_lora: bool = True
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    lora_target_modules: list[str] = Field(
        default_factory=lambda: ["q_proj", "k_proj", "v_proj", "o_proj"]
    )


class CriticConfig(BaseModel):
    """Configuration for the critic model (internalized teacher judgment)."""

    # Critic architecture type
    architecture: Literal["head", "separate", "shared_encoder"] = "head"

    # If "head": adds MLP head on top of student's hidden states
    head_hidden_dim: int = 512
    head_num_layers: int = 2

    # If "separate": uses a separate small model
    separate_model_name: str = "microsoft/Phi-3-mini-4k-instruct"
    separate_load_in_4bit: bool = True

    # Output dimensions
    score_output_dim: int = 1  # Single score prediction
    reasoning_embedding_dim: int = 768  # For reasoning alignment

    # Seed for the critic's initial weights only. None (the default) draws them from the run's
    # seeded stream, as before. When set, the critic is built from its own seeded stream and the
    # run's stream is left as if no critic had been built, so changing this seed changes the
    # critic's starting weights and nothing else that the run's seed controls (student adapter
    # initialisation, data order, student and teacher sampling).
    init_seed: int | None = None


class TeacherConfig(BaseModel):
    """Configuration for teacher model(s)."""

    # Default teacher: a registered name (`aspire teachers` lists them), "local" for
    # local_model_path, or "composite" for composite_members.
    default_teacher: str = "claude"

    # Teacher-specific settings
    claude_model: str = "claude-sonnet-5-5"
    openai_model: str = "gpt-4o"
    local_model_path: str | None = None
    local_load_in_4bit: bool = False
    local_trust_remote_code: bool = False

    # Composite teacher: each member is a registered name or "local:<model name or path>".
    composite_members: list[str] = Field(default_factory=list)
    composite_strategy: Literal["vote", "rotate", "specialize", "random", "debate"] = "vote"

    # Generation settings
    max_tokens: int = 1024
    temperature: float = 0.7

    # Dialogue settings
    max_dialogue_turns: int = 3
    # Score every turn as well as the last. Training reads only the final evaluation, so
    # turning this off halves the teacher's work without changing what is trained on.
    evaluate_each_turn: bool = True
    challenge_types: list[str] = Field(
        default_factory=lambda: [
            "probe_reasoning",
            "edge_case",
            "devils_advocate",
            "socratic",
            "clarification",
        ]
    )


class CurriculumConfig(BaseModel):
    """Configuration for curriculum-based learning."""

    # Curriculum stages
    stages: list[str] = Field(
        default_factory=lambda: [
            "foundation",
            "reasoning",
            "nuance",
            "adversarial",
            "transfer",
        ]
    )

    # When to advance stages (based on critic accuracy)
    stage_advancement_threshold: float = 0.8
    min_steps_per_stage: int = 500

    # Curriculum data paths
    data_dir: Path = Path("data/curriculum")


class LossConfig(BaseModel):
    """Configuration for loss functions."""

    # Critic loss weights
    critic_score_weight: float = 1.0
    critic_reasoning_weight: float = 0.5

    # Student loss weights
    student_reward_weight: float = 1.0
    student_contrastive_weight: float = 0.5
    student_trajectory_weight: float = 0.3
    student_coherence_weight: float = 0.2

    # Contrastive loss settings
    contrastive_margin: float = 0.5
    contrastive_temperature: float = 0.07


class TrainingConfig(BaseModel):
    """Configuration for the training loop."""

    # Basic training
    num_epochs: int = 3
    batch_size: int = 4
    gradient_accumulation_steps: int = 4
    learning_rate: float = 2e-5
    critic_learning_rate: float = 1e-4
    weight_decay: float = 0.01
    warmup_ratio: float = 0.1

    # Optimization
    optimizer: Literal["adamw", "adamw_8bit", "paged_adamw_8bit"] = "paged_adamw_8bit"
    lr_scheduler: Literal["cosine", "linear", "constant"] = "cosine"
    max_grad_norm: float = 1.0

    # Mixed precision
    bf16: bool = True
    fp16: bool = False

    # Checkpointing
    save_steps: int = 500
    eval_steps: int = 100
    logging_steps: int = 10

    # Output
    output_dir: Path = Path("outputs")

    # Training-dynamics export for ScalarScope (output_dir/geometry.json)
    geometry_export: bool = False
    geometry_every: int = Field(default=1, ge=1)  # batches averaged into one export step
    geometry_window: int = Field(default=4, ge=1)  # steps either side in the windowed measures

    # Windows compatibility - CRITICAL
    dataloader_num_workers: int = 0  # Must be 0 on Windows


class AspireConfig(BaseSettings):
    """Main configuration for ASPIRE training."""

    # Component configs
    student: StudentConfig = Field(default_factory=StudentConfig)
    critic: CriticConfig = Field(default_factory=CriticConfig)
    teacher: TeacherConfig = Field(default_factory=TeacherConfig)
    curriculum: CurriculumConfig = Field(default_factory=CurriculumConfig)
    loss: LossConfig = Field(default_factory=LossConfig)
    training: TrainingConfig = Field(default_factory=TrainingConfig)

    # Experiment tracking
    experiment_name: str = "aspire-run"
    # Off by default, as in the integrations: logging to Weights & Biases sends run data to a third party.
    use_wandb: bool = False
    wandb_project: str = "aspire-si"

    # Seeds
    seed: int = 42

    # Environment: cuda when torch can use it, cpu otherwise.
    device: str = Field(default_factory=lambda: _default_device())

    model_config = {"env_prefix": "ASPIRE_", "env_nested_delimiter": "__"}

    @classmethod
    def from_yaml(cls, path: Path) -> "AspireConfig":
        """Load configuration from YAML file."""
        import yaml

        from aspire.errors import ConfigError

        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ConfigError(f"Could not read config file {path}.", cause=error) from error

        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as error:
            raise ConfigError(f"Invalid YAML in config file {path}.", cause=error) from error

        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError(
                f"Config file {path} must contain a YAML mapping, got {type(data).__name__}."
            )
        return cls(**data)

    def to_yaml(self, path: Path) -> None:
        """Save configuration to YAML file."""
        import yaml

        # JSON mode writes paths as strings: `from_yaml` reads with safe_load, which refuses
        # the python/object tags a pathlib.Path would otherwise be written with.
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(self.model_dump(mode="json"), f, default_flow_style=False)
