# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| 2.0.x   | Yes       |
| < 2.0   | No        |

Only the latest minor release receives security updates.

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

Report vulnerabilities privately through [GitHub Security Advisories](https://github.com/mcp-tool-shop-org/aspire-si/security/advisories/new) on this repository, or by email to [64996768+mcp-tool-shop@users.noreply.github.com](mailto:64996768+mcp-tool-shop@users.noreply.github.com).

Please include:
- Type of vulnerability and affected file/component
- Step-by-step instructions or minimal proof-of-concept to reproduce
- Potential impact and any suggested remediation

**Response & Disclosure Timeline:**
- **Acknowledgment:** within 48 hours
- **Triage & Assessment:** within 7 days
- **Coordinated Disclosure / Fix Target:** within 90 days

## Scope

ASPIRE is a **Python ML training framework** for adversarial student-professor learning.
This policy covers the ASPIRE library (`aspire/`), integration modules (`integrations/`), example scripts and configurations (`examples/`), and CI/CD workflows (`.github/workflows/`).

- **Data accessed:** Reads training prompts (JSON), YAML configurations, and model checkpoints from the local filesystem. Calls external APIs (Anthropic, OpenAI) only when teacher modules are explicitly configured with user-provided API keys.
- **Data NOT accessed:** No telemetry. No user data storage beyond local training artifacts and caches. No credential storage — API keys are read from environment variables at runtime.
- **Permissions required:** Read/write access to training data, cache, and checkpoint directories. GPU access for model training. Network access only when using optional `[cloud]` API teachers (`anthropic`, `openai`) or opt-in `use_wandb=True`.

## Checkpoint and Weight Loading

ASPIRE never unpickles untrusted objects when loading model state:

- **`torch.load(..., weights_only=True)`** is enforced on every checkpoint load (`critic`, `code` trainer, `isaac` trainer), and CI runs with `TORCH_FORCE_WEIGHTS_ONLY_LOAD=1` process-wide.
- **`use_safetensors=True`** is requested on Hugging Face model loads so weights load from safetensors rather than pickle archives.
- Student and local teacher model and tokenizer loads default to `trust_remote_code=False`. Only enable `student.trust_remote_code` or `teacher.local_trust_remote_code` for reviewed model code and trusted configuration files. These options allow Python execution even when weights use safetensors.
- **Gates identity parity:** `aspire-si-gates>=1.8.0` is a runtime dependency whose SHA-256 identity is verified at runtime (`gates_identity()`).

## Optional Cloud Dependencies

The base runtime is local-only. Cloud teacher SDKs (`anthropic`, `openai`) and `wandb` live in isolated optional extras (`[cloud]`, `[wandb]`, `[all]`), so `import aspire` works with them absent. Nothing is sent off-host unless a cloud teacher is explicitly configured; `use_wandb` defaults to `False`.
