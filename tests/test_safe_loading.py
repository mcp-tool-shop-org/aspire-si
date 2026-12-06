"""Safe-loading and optional-cloud-SDK hardening.

These tests encode four invariants of the security audit:

(a) ``import aspire``, ``AspireConfig()`` and the local teacher/critic classes work with the
    optional cloud SDKs (``anthropic``, ``openai``) and ``wandb`` absent -- proven in a fresh
    interpreter that blocks them via ``sys.modules[name] = None`` -- and instantiating a cloud
    teacher without its SDK raises an actionable error naming ``pip install "aspire-si[cloud]"``.
(b) every ``torch.load(`` under aspire/, integrations/ and examples/verifier-distill/ passes
    ``weights_only=True`` (torch < 2.6 unpickles arbitrary objects otherwise).
(c) no ``load_dataset`` call uses a pickle-backed loader (the ``"pandas"`` builder or a
    ``data_files=*.pkl``).
(d) every HuggingFace weight loader (``AutoModel``/``AutoModelForCausalLM``.from_pretrained) under
    aspire/ and integrations/ passes ``use_safetensors=True`` so a crafted pickle ``.bin`` is never
    loaded in place of safetensors.
"""

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# torch.load / load_dataset are audited across the library and the distill example.
LOADER_SOURCES = [ROOT / "aspire", ROOT / "integrations", ROOT / "examples" / "verifier-distill"]
# use_safetensors is enforced on the maintained library code (examples pin revisions by hand).
SAFETENSORS_SOURCES = [ROOT / "aspire", ROOT / "integrations"]

MODEL_LOADER_NAMES = {"AutoModel", "AutoModelForCausalLM"}


def _python_files(sources):
    for source in sources:
        if source.exists():
            yield from source.rglob("*.py")


# ============================================================================
# (a) Imports and instantiation without the optional cloud SDKs
# ============================================================================

def test_package_imports_with_cloud_sdks_blocked():
    """A fresh interpreter with anthropic/openai/wandb blocked still imports the package,
    builds the config, imports every teacher class and constructs a local critic."""
    program = textwrap.dedent(
        """
        import sys

        # Block the optional extras: `import <name>` now raises ImportError, exactly as if
        # the SDK were never installed.
        for name in ("anthropic", "openai", "wandb"):
            sys.modules.pop(name, None)
            sys.modules[name] = None

        import aspire
        import aspire.teachers
        from aspire.config import AspireConfig

        AspireConfig()  # settings must not import a cloud SDK

        # Importing the teacher classes must not need the SDKs (only instantiating a cloud
        # teacher does).
        from aspire.teachers import (
            ClaudeTeacher,
            CompositeTeacher,
            LocalTeacher,
            OpenAITeacher,
        )
        from aspire.critic import CriticHead

        CriticHead(input_dim=8, hidden_dim=16, reasoning_dim=12)

        # Confirm the block really is in place.
        for name in ("anthropic", "openai", "wandb"):
            try:
                __import__(name)
            except ImportError:
                pass
            else:
                raise AssertionError(name + " imported but should have been blocked")

        print("SAFE_IMPORT_OK")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "SAFE_IMPORT_OK" in result.stdout, result.stdout


def test_claude_teacher_without_sdk_raises(monkeypatch):
    """Instantiating ClaudeTeacher without anthropic raises a clear, actionable error."""
    import aspire.teachers.claude as claude_mod

    monkeypatch.setattr(claude_mod, "anthropic", None)
    with pytest.raises(claude_mod.ClaudeTeacherError) as excinfo:
        claude_mod.ClaudeTeacher(api_key="unused")
    message = str(excinfo.value)
    assert 'aspire-si[cloud]' in message
    assert "anthropic" in message


def test_openai_teacher_without_sdk_raises(monkeypatch):
    """Instantiating OpenAITeacher without openai raises a clear, actionable error."""
    import aspire.teachers.openai as openai_mod

    monkeypatch.setattr(openai_mod, "AsyncOpenAI", None)
    with pytest.raises(openai_mod.OpenAITeacherError) as excinfo:
        openai_mod.OpenAITeacher(api_key="unused")
    message = str(excinfo.value)
    assert 'aspire-si[cloud]' in message
    assert "openai" in message


# ============================================================================
# (b) Every torch.load passes weights_only=True
# ============================================================================

def test_every_torch_load_passes_weights_only():
    calls = []
    for file in _python_files(LOADER_SOURCES):
        for number, line in enumerate(file.read_text(encoding="utf8").splitlines(), 1):
            if "torch.load(" in line and not line.lstrip().startswith("#"):
                calls.append((file.relative_to(ROOT).as_posix(), number, line.strip()))
    assert calls, "expected at least one torch.load call to audit"
    unsafe = [call for call in calls if "weights_only=True" not in call[2]]
    assert unsafe == [], f"torch.load without weights_only=True: {unsafe}"


# ============================================================================
# (c) load_dataset never uses a pickle-backed loader
# ============================================================================

def test_load_dataset_has_no_pickle_loaders():
    unsafe = []
    for file in _python_files(LOADER_SOURCES):
        for number, line in enumerate(file.read_text(encoding="utf8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            uses_pandas_builder = "load_dataset(" in line and ('"pandas"' in line or "'pandas'" in line)
            uses_pickle_files = "data_files" in line and ".pkl" in line
            if uses_pandas_builder or uses_pickle_files:
                unsafe.append((file.relative_to(ROOT).as_posix(), number, line.strip()))
    assert unsafe == [], f"pickle-backed dataset loading found: {unsafe}"


# ============================================================================
# (d) HuggingFace weight loaders force safetensors
# ============================================================================

def _loader_base_name(call: ast.Call):
    """The receiver name of a ``<X>.from_pretrained(...)`` call, else None."""
    func = call.func
    if not (isinstance(func, ast.Attribute) and func.attr == "from_pretrained"):
        return None
    receiver = func.value
    if isinstance(receiver, ast.Name):
        return receiver.id
    if isinstance(receiver, ast.Attribute):  # e.g. transformers.AutoModel.from_pretrained
        return receiver.attr
    return None


def _passes_use_safetensors(call: ast.Call) -> bool:
    return any(
        kw.arg == "use_safetensors"
        and isinstance(kw.value, ast.Constant)
        and kw.value.value is True
        for kw in call.keywords
    )


def test_model_loaders_force_safetensors():
    checked = []
    missing = []
    for file in _python_files(SAFETENSORS_SOURCES):
        tree = ast.parse(file.read_text(encoding="utf8"), filename=str(file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _loader_base_name(node) in MODEL_LOADER_NAMES:
                where = (file.relative_to(ROOT).as_posix(), node.lineno)
                checked.append(where)
                if not _passes_use_safetensors(node):
                    missing.append(where)
    assert checked, "expected at least one HuggingFace model loader to audit"
    assert missing == [], f"model loaders missing use_safetensors=True: {missing}"
