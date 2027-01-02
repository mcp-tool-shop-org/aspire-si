"""
ASPIRE CLI - command line interface for training.
"""

import json
import os
import shutil
import sys
from multiprocessing import freeze_support
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from aspire import __version__
from aspire.errors import RUNTIME_ERROR, AspireError, ConfigError

app = typer.Typer(
    help="ASPIRE: Adversarial Student-Professor Internalized Reasoning Engine",
    no_args_is_help=True,
    # Errors are reported by `run`, without a traceback unless --debug is given.
    pretty_exceptions_enable=False,
)
console = Console()
error_console = Console(stderr=True)

# Output level for this invocation: quiet, normal, verbose or debug.
LEVELS = ("quiet", "normal", "verbose", "debug")
state = {"level": "normal"}


def set_level(level: str) -> None:
    """Apply an output level to every console ASPIRE prints to.

    quiet prints errors only; verbose adds the resolved settings; debug adds tracebacks.
    """
    if level not in LEVELS:
        raise ValueError(f"Unknown output level {level!r}; use one of {', '.join(LEVELS)}.")
    state["level"] = level
    console.quiet = level == "quiet"
    trainer = sys.modules.get("aspire.trainer")
    if trainer is not None:
        trainer.console.quiet = level == "quiet"


def verbose(message: str) -> None:
    """Print only at the verbose and debug levels."""
    if state["level"] in ("verbose", "debug"):
        console.print(message, markup=False)


def report(error: BaseException) -> int:
    """Print an error as code, message and hint; return the exit code."""
    if isinstance(error, AspireError):
        error_console.print(f"[bold red]{error.code}[/bold red]  {error.message}", highlight=False)
        if error.hint:
            error_console.print(error.hint, markup=False, highlight=False)
        if error.cause is not None:
            error_console.print(f"Cause: {type(error.cause).__name__}: {error.cause}", markup=False)
        return error.exit_code
    error_console.print(
        f"[bold red]ASPIRE_UNEXPECTED[/bold red]  {type(error).__name__}: {error}", highlight=False
    )
    error_console.print("Run the command again with --debug to see the traceback.", markup=False)
    return RUNTIME_ERROR


def tolerate_unencodable_output() -> None:
    """Print what the console cannot encode as `?` instead of failing.

    A Windows console or redirected file may use a code page such as cp1252, which has no
    progress-bar or spinner glyphs; without this, training stopped at the first progress
    update with a UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if reconfigure is not None and encoding not in ("utf8", "utf16", "utf32"):
            reconfigure(errors="replace")


def run() -> None:
    """The `aspire` entry point: run the CLI and report errors without a traceback."""
    tolerate_unencodable_output()
    try:
        app()
    except KeyboardInterrupt:
        error_console.print("Interrupted.")
        sys.exit(130)
    except Exception as error:  # noqa: BLE001 - every error is reported, not raised
        if state["level"] == "debug":
            raise
        sys.exit(report(error))


def _read_prompts(path: Path) -> list[str]:
    if not path.exists():
        raise ConfigError(f"The prompts file {path} does not exist.", hint="Check the --prompts path.")
    if path.is_dir():
        raise ConfigError(
            f"The prompts path {path} is a directory, not a file.",
            hint="Check the --prompts path.",
        )
    try:
        prompts = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"Could not read prompts file {path}.", cause=error) from error
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"The prompts file {path} is not valid JSON.",
            hint="It should be a JSON list of prompt strings.",
            cause=error,
        ) from error
    if not isinstance(prompts, list) or not all(isinstance(prompt, str) for prompt in prompts):
        raise ConfigError(
            f"The prompts file {path} is not a list of strings.",
            hint='It should look like ["first prompt", "second prompt"].',
        )
    return prompts


def version_callback(value: bool) -> None:
    """Print version and exit."""
    if value:
        console.print(f"aspire [bold cyan]{__version__}[/bold cyan]")
        raise typer.Exit()


@app.callback()
def main(
    version: bool | None = typer.Option(
        None,
        "--version",
        "-V",
        callback=version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Print errors only."),
    verbose_output: bool = typer.Option(False, "--verbose", "-v", help="Also print the resolved settings."),
    debug: bool = typer.Option(False, "--debug", help="Verbose, and show tracebacks on errors."),
) -> None:
    """ASPIRE: Teaching AI to develop judgment, not just knowledge."""
    set_level("debug" if debug else "verbose" if verbose_output else "quiet" if quiet else "normal")


@app.command()
def train(
    config: Path = typer.Option(None, "--config", "-c", help="Path to config YAML"),
    prompts_file: Path = typer.Option(None, "--prompts", "-p", help="Path to prompts JSON"),
    output_dir: Path = typer.Option(None, "--output", "-o", help="Output directory [default: outputs]"),
    teacher: str = typer.Option(
        None,
        "--teacher",
        "-t",
        help="Teacher: a name from `aspire teachers`, local, or composite [default: claude]",
    ),
    teacher_model: str = typer.Option(
        None, "--teacher-model", help="Model for --teacher local (a Hugging Face name or a path)"
    ),
    student_model: str = typer.Option(
        None, "--student-model", "-m", help="Student model (a Hugging Face name or a path)"
    ),
    epochs: int = typer.Option(None, "--epochs", "-e", help="Number of epochs [default: 3]"),
    geometry: bool = typer.Option(
        False, "--geometry", help="Write a training-dynamics export for ScalarScope (geometry.json)"
    ),
):
    """Train a model using ASPIRE.

    Options given on the command line override the config file; the rest come from it.
    """
    freeze_support()

    from aspire.config import AspireConfig
    from aspire.trainer import AspireTrainer

    # Load or create config
    if config is not None:
        if not config.exists():
            raise ConfigError(
                f"The config file {config} does not exist.", hint="Run `aspire init` to write one."
            )
        cfg = AspireConfig.from_yaml(config)
    else:
        cfg = AspireConfig()

    # Override with CLI args
    if output_dir is not None:
        cfg.training.output_dir = output_dir
    if epochs is not None:
        cfg.training.num_epochs = epochs
    if teacher is not None:
        cfg.teacher.default_teacher = teacher
    if teacher_model is not None:
        cfg.teacher.local_model_path = teacher_model
    if student_model is not None:
        cfg.student.model_name_or_path = student_model
    if geometry:
        cfg.training.geometry_export = True

    # Load prompts
    if prompts_file is not None:
        prompts = _read_prompts(prompts_file)
    else:
        # Demo prompts
        prompts = [
            "Explain recursion in programming.",
            "What is the difference between a list and a tuple in Python?",
            "How does HTTP work?",
        ]
        console.print("[yellow]No prompts file provided, using demo prompts[/yellow]")

    verbose(f"Settings: {cfg.model_dump_json(indent=2)}")

    # Train
    trainer = AspireTrainer(cfg)
    set_level(state["level"])
    trainer.train(prompts)

    console.print("[bold green]Training complete![/bold green]")


def _sanitize_checkpoint_eval_config(
    cfg, checkpoint: Path, *, trust_remote_code: bool = False
):
    """Refuse unapproved remote-code execution and host path escapes from checkpoint config.yaml."""
    student_trust = getattr(getattr(cfg, "student", None), "trust_remote_code", False) is True
    teacher_trust = (
        getattr(getattr(cfg, "teacher", None), "local_trust_remote_code", False) is True
    )
    if not trust_remote_code and (student_trust or teacher_trust):
        raise ConfigError(
            f"Checkpoint {checkpoint / 'config.yaml'} requests trust_remote_code=True, "
            "which executes custom Python code from model repositories.",
            hint=(
                "Pass --trust-remote-code only if you explicitly trust this checkpoint "
                "and its model sources."
            ),
        )

    checkpoint_root = checkpoint.resolve()
    raw_out = getattr(getattr(cfg, "training", None), "output_dir", None)
    if isinstance(raw_out, (str, Path)):
        configured_out = Path(raw_out)
        resolved_out = (
            configured_out.resolve()
            if configured_out.is_absolute()
            else (checkpoint_root / configured_out).resolve()
        )
        try:
            resolved_out.relative_to(checkpoint_root)
            cfg.training.output_dir = resolved_out
        except ValueError:
            cfg.training.output_dir = checkpoint_root / "eval-output"
    else:
        cfg.training.output_dir = checkpoint_root / "eval-output"
    return cfg


@app.command()
def evaluate(
    checkpoint: Path = typer.Argument(..., help="Path to checkpoint directory"),
    prompts_file: Path = typer.Option(..., "--prompts", "-p", help="Path to prompts JSON"),
    output: Path = typer.Option(None, "--output", "-o", help="Output results file"),
    trust_remote_code: bool = typer.Option(
        False,
        "--trust-remote-code",
        help="Allow executing custom model code if requested by checkpoint config.yaml.",
    ),
):
    """Evaluate a trained model."""
    freeze_support()

    import asyncio

    from aspire.config import AspireConfig
    from aspire.trainer import AspireTrainer

    # Load config from checkpoint
    config_path = checkpoint / "config.yaml"
    if not config_path.exists():
        raise ConfigError(
            f"{checkpoint} has no config.yaml.",
            hint="Pass a checkpoint directory written by `aspire train` (for example outputs/checkpoint-1).",
        )
    cfg = _sanitize_checkpoint_eval_config(
        AspireConfig.from_yaml(config_path),
        checkpoint,
        trust_remote_code=trust_remote_code,
    )

    # Load prompts
    prompts = _read_prompts(prompts_file)
    verbose(f"Settings: {cfg.model_dump_json(indent=2)}")

    # Create trainer and load checkpoint
    trainer = AspireTrainer(cfg)
    set_level(state["level"])
    trainer.load_checkpoint(checkpoint)

    # Evaluate
    metrics = asyncio.run(trainer._evaluate(prompts))

    # Display results
    table = Table(title="Evaluation Results")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")

    for key, value in metrics.items():
        table.add_row(key, f"{value:.4f}")

    console.print(table)

    # Save if requested
    if output:
        with open(output, "w") as f:
            json.dump(metrics, f, indent=2)


def _read_pairs(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        raise ConfigError(f"The pairs file {path} does not exist.", hint="Check the --pairs path.")
    if path.is_dir():
        raise ConfigError(
            f"The pairs path {path} is a directory, not a file.",
            hint="Check the --pairs path.",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"Could not read pairs file {path}.", cause=error) from error
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"The pairs file {path} is not valid JSON.",
            hint='It should be a JSON list like [{"prompt": "...", "response": "..."}].',
            cause=error,
        ) from error
    ok = isinstance(data, list) and all(
        isinstance(item, dict)
        and isinstance(item.get("prompt"), str)
        and isinstance(item.get("response"), str)
        for item in data
    )
    if not ok or not data:
        raise ConfigError(
            f"The pairs file {path} is not a list of prompt and response pairs.",
            hint='It should look like [{"prompt": "What is 2+2?", "response": "4"}].',
        )
    return [(item["prompt"], item["response"]) for item in data]


@app.command()
def judge(
    checkpoint: Path = typer.Argument(..., help="Checkpoint directory written by `aspire train`"),
    prompt: str = typer.Option(None, "--prompt", help="The prompt the response answers"),
    response: str = typer.Option(None, "--response", help="The response to score"),
    pairs_file: Path = typer.Option(
        None, "--pairs", help='JSON list of {"prompt": ..., "response": ...} to score'
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the scores as JSON"),
    device: str = typer.Option(None, "--device", help="cuda or cpu [default: cuda if available]"),
):
    """Score responses with a trained critic, without the teacher (0-10)."""
    freeze_support()

    if pairs_file is not None:
        if prompt is not None or response is not None:
            raise ConfigError("Pass --pairs, or --prompt and --response, not both.")
        pairs = _read_pairs(pairs_file)
    elif prompt is not None and response is not None:
        pairs = [(prompt, response)]
    else:
        raise ConfigError(
            "Nothing to score.",
            hint="Pass --prompt and --response, or --pairs with a JSON file of pairs.",
        )

    from aspire.judge import Judge

    loaded = Judge.from_checkpoint(checkpoint, device=device)
    scores = loaded.score_many([p for p, _ in pairs], [r for _, r in pairs])

    if as_json:
        print(
            json.dumps(
                [{"prompt": p, "response": r, "score": round(s, 4)} for (p, r), s in zip(pairs, scores)],
                indent=2,
            )
        )
        return
    table = Table(title="Critic scores (0-10)")
    table.add_column("Score", style="green", justify="right")
    table.add_column("Prompt", style="cyan")
    table.add_column("Response", style="white")
    for (p, r), s in zip(pairs, scores):
        table.add_row(f"{s:.2f}", p, r if len(r) <= 80 else r[:77] + "...")
    console.print(table)


@app.command()
def dialogue(
    prompt: str = typer.Argument(..., help="Prompt to generate dialogue for"),
    teacher: str = typer.Option("socratic", "--teacher", "-t", help="Teacher persona"),
    turns: int = typer.Option(3, "--turns", "-n", help="Number of dialogue turns"),
    model: str = typer.Option("microsoft/Phi-3-mini-4k-instruct", "--model", "-m", help="Student model"),
):
    """Generate a single adversarial dialogue."""
    freeze_support()

    import asyncio

    from transformers import AutoModelForCausalLM, AutoTokenizer

    from aspire.dialogue import DialogueGenerator
    from aspire.teachers import get_teacher

    console.print(f"[bold]Generating dialogue with {teacher} teacher[/bold]\n")

    # Load student model
    console.print("Loading student model...")
    tokenizer = AutoTokenizer.from_pretrained(model)
    student = AutoModelForCausalLM.from_pretrained(
        model,
        device_map="auto",
        torch_dtype="auto",
        use_safetensors=True,  # refuse pickle .bin weights; load only safetensors
    )

    # Create teacher
    teacher_model = get_teacher(teacher)

    # Generate dialogue
    generator = DialogueGenerator(
        student_model=student,
        student_tokenizer=tokenizer,
        teacher=teacher_model,
        max_turns=turns,
    )

    dialogue = asyncio.run(generator.generate_dialogue(prompt))

    # Display
    console.print(f"\n[bold cyan]Prompt:[/bold cyan] {prompt}")
    console.print(f"\n[bold green]Initial Response:[/bold green]\n{dialogue.initial_response}")

    for turn in dialogue.history.turns:
        console.print(f"\n[bold yellow]Challenge ({turn.challenge.challenge_type.value}):[/bold yellow]")
        console.print(turn.challenge.content)
        console.print("\n[bold green]Response:[/bold green]")
        console.print(turn.student_response)

    score = dialogue.final_evaluation.overall_score
    console.print(f"\n[bold magenta]Final Score:[/bold magenta] {score:.1f}/10")
    console.print(f"\n[bold]Reasoning:[/bold]\n{dialogue.final_evaluation.reasoning}")

    if dialogue.final_evaluation.improved_response:
        console.print("\n[bold blue]Improved Response:[/bold blue]")
        console.print(dialogue.final_evaluation.improved_response)


@app.command()
def teachers():
    """List available teacher personas."""
    from aspire.teachers.registry import TeacherRegistry

    table = Table(title="Available Teachers")
    table.add_column("Name", style="cyan")
    table.add_column("Description", style="white")

    teacher_info = {
        "claude": "Default Claude-based teacher",
        "openai": "GPT-4 based teacher",
        "socratic": "Teaches through questions, never gives answers directly",
        "scientific": "Demands evidence, rigor, and falsifiable claims",
        "creative": "Encourages novel thinking and unconventional approaches",
        "adversarial": "Stress-tests reasoning through devil's advocacy",
        "compassionate": "Balances challenge with encouragement",
    }

    for name in TeacherRegistry.list():
        desc = teacher_info.get(name, "Custom teacher")
        table.add_row(name, desc)

    console.print(table)


@app.command()
def init(
    output: Path = typer.Option(Path("aspire-config.yaml"), "--output", "-o", help="Output path"),
):
    """Create a default configuration file."""
    from aspire.config import AspireConfig

    cfg = AspireConfig()
    cfg.to_yaml(output)
    console.print(f"[green]Created config file: {output}[/green]")


@app.command()
def doctor():
    """Check your environment for ASPIRE compatibility."""
    console.print(
        Panel.fit(f"[bold]ASPIRE Environment Check[/bold]\nVersion {__version__}", border_style="blue")
    )
    console.print()

    all_good = True

    # Python version
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 10):  # noqa: UP036
        console.print(f"[green]OK[/green]  Python {py_version} (>= 3.10 required)")
    else:
        console.print(f"[red]ERROR[/red]  Python {py_version} (>= 3.10 required)")
        all_good = False

    # PyTorch and CUDA
    try:
        import torch

        console.print(f"[green]OK[/green]  PyTorch {torch.__version__}")

        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            gpu_mem = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            console.print(f"[green]OK[/green]  CUDA available: {gpu_name} ({gpu_mem:.1f} GB)")

            if gpu_mem < 8:
                console.print("[yellow]WARN[/yellow]  GPU has < 8GB VRAM - may need 4-bit quantization")
        else:
            console.print("[yellow]WARN[/yellow]  CUDA not available - training will be slow on CPU")
    except ImportError:
        console.print("[red]ERROR[/red]  PyTorch not installed")
        all_good = False

    # Transformers
    try:
        import transformers

        console.print(f"[green]OK[/green]  Transformers {transformers.__version__}")
    except ImportError:
        console.print("[red]ERROR[/red]  Transformers not installed")
        all_good = False

    # API Keys
    console.print()
    console.print("[bold]API Keys:[/bold]")

    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    if anthropic_key:
        masked = anthropic_key[:8] + "..." + anthropic_key[-4:] if len(anthropic_key) > 12 else "***"
        console.print(f"[green]OK[/green]  ANTHROPIC_API_KEY set ({masked})")
    else:
        console.print("[yellow]WARN[/yellow]  ANTHROPIC_API_KEY not set")
        console.print("         Set with: [cyan]export ANTHROPIC_API_KEY=your-key[/cyan]")

    openai_key = os.environ.get("OPENAI_API_KEY")
    if openai_key:
        masked = openai_key[:8] + "..." + openai_key[-4:] if len(openai_key) > 12 else "***"
        console.print(f"[green]OK[/green]  OPENAI_API_KEY set ({masked})")
    else:
        console.print("[dim]--[/dim]    OPENAI_API_KEY not set (optional)")

    # Disk space
    console.print()
    console.print("[bold]Storage:[/bold]")

    cache_dir = Path.home() / ".cache" / "huggingface"
    if cache_dir.exists():
        # Get size
        total_size = sum(f.stat().st_size for f in cache_dir.rglob("*") if f.is_file())
        size_gb = total_size / (1024**3)
        console.print(f"[dim]--[/dim]    HuggingFace cache: {size_gb:.1f} GB at {cache_dir}")
    else:
        console.print("[dim]--[/dim]    HuggingFace cache: not yet created")

    # Check free space
    try:
        total, used, free = shutil.disk_usage(Path.home())
        free_gb = free / (1024**3)
        if free_gb > 20:
            console.print(f"[green]OK[/green]  Free disk space: {free_gb:.1f} GB")
        elif free_gb > 10:
            console.print(f"[yellow]WARN[/yellow]  Free disk space: {free_gb:.1f} GB (models can be large)")
        else:
            console.print(f"[red]ERROR[/red]  Free disk space: {free_gb:.1f} GB (may be insufficient)")
            all_good = False
    except Exception:
        pass

    # Summary
    console.print()
    if all_good:
        console.print(
            Panel.fit(
                "[bold green]All checks passed![/bold green]\nYou're ready to use ASPIRE.",
                border_style="green",
            )
        )
    else:
        console.print(
            Panel.fit(
                "[bold red]Some issues found.[/bold red]\nPlease address the errors above.",
                border_style="red",
            )
        )

    raise typer.Exit(0 if all_good else 1)


@app.command()
def diagnose(
    json_output: bool = typer.Option(False, "--json", help="Output as JSON"),
) -> None:
    """Check environment: Python, ML dependencies, GPU, config."""
    import importlib

    checks: list[dict[str, str | None]] = []
    all_ok = True

    # Python version
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 10)
    checks.append(
        {
            "check": "python_version",
            "status": "ok" if py_ok else "fail",
            "value": py_ver,
            "hint": None if py_ok else "ASPIRE requires Python 3.10+",
        }
    )
    if not py_ok:
        all_ok = False

    # Core ML dependencies
    core_deps = [
        ("torch", "torch"),
        ("transformers", "transformers"),
        ("datasets", "datasets"),
        ("accelerate", "accelerate"),
        ("peft", "peft"),
        ("pydantic", "pydantic"),
        ("typer", "typer"),
        ("rich", "rich"),
    ]
    for name, module_name in core_deps:
        try:
            mod = importlib.import_module(module_name)
            ver = getattr(mod, "__version__", "installed")
            checks.append({"check": f"dep.{name}", "status": "ok", "value": ver, "hint": None})
        except ImportError:
            checks.append(
                {
                    "check": f"dep.{name}",
                    "status": "fail",
                    "value": "missing",
                    "hint": f"pip install {name}",
                }
            )
            all_ok = False

    # GPU check
    try:
        import torch

        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            checks.append(
                {
                    "check": "gpu",
                    "status": "ok",
                    "value": f"{gpu_name} ({vram:.1f} GB)",
                    "hint": None,
                }
            )
        else:
            checks.append(
                {
                    "check": "gpu",
                    "status": "info",
                    "value": "no CUDA GPU detected",
                    "hint": "Training will use CPU (slow). Install CUDA toolkit for GPU support.",
                }
            )
    except ImportError:
        checks.append(
            {
                "check": "gpu",
                "status": "info",
                "value": "torch not installed",
                "hint": "Install torch for GPU detection",
            }
        )

    # Package version
    checks.append({"check": "aspire_version", "status": "ok", "value": __version__, "hint": None})

    if json_output:
        console.print_json(data={"ok": all_ok, "checks": checks})
    else:
        table = Table(title=f"ASPIRE v{__version__} - environment diagnostics")
        table.add_column("Check", style="cyan")
        table.add_column("Status")
        table.add_column("Value")
        table.add_column("Hint", style="dim")
        for c in checks:
            status_str = (
                "[green]OK[/green]"
                if c["status"] == "ok"
                else ("[yellow]INFO[/yellow]" if c["status"] == "info" else "[red]FAIL[/red]")
            )
            table.add_row(c["check"], status_str, c.get("value", ""), c.get("hint", "") or "")
        console.print(table)
        console.print()
        if all_ok:
            console.print("[bold green]All checks passed.[/bold green]")
        else:
            console.print("[bold red]Some checks failed. See hints above.[/bold red]")

    raise typer.Exit(0 if all_ok else 1)


if __name__ == "__main__":
    run()
