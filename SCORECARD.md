# Scorecard

> Score a repo before remediation. Fill this out first, then use SHIP_GATE.md to fix.

**Repo:** aspire-si
**Date:** 2026-12-06 (v2.0.0 release assessment; original remediation 2026-02-27)
**Type tags:** [pypi] [cli]

## v2.0.0 Release Assessment (2026-12-06)

The 1.0.0 remediation below still holds. For the v2.0.0 release, the audit
focused on supply-chain hardening (Sessions 1–2) and type-checking status.

| Category | Score | Notes |
|----------|-------|-------|
| A. Security | 10/10 | `weights_only=True` + `use_safetensors=True` enforced; `TORCH_FORCE_WEIGHTS_ONLY_LOAD=1` process-wide; `aspire-si-gates>=1.8.0` SHA-256 identity parity; hardened dependency floors; `pip-audit --strict` in CI |
| B. Error Handling | 10/10 | Structured `AspireError`; `--allow-uncalibrated-device` fence; configurable `--max-truncation-rate` stop-line receipt |
| C. Operator Docs | 10/10 | CHANGELOG `[2.0.0]` section, SECURITY.md `2.0.x`, handbook current |
| D. Shipping Hygiene | 10/10 | Version matches tag enforcement; ruff clean; pytest coverage floor 90; Atlas check; clean wheel + sdist |
| E. Identity (soft) | 10/10 | Logo, translations, landing page, metadata present |
| **Overall** | **50/50** | |

### Type-Checking (Pyright) Status — v2.0.0

- **Measured:** `pyright aspire/` reports **41 errors, 0 warnings, 0 informations**
  (standard mode, Python 3.10, measured 2026-12-06 on the CPU venv).
- **Nature:** legacy type debt in the torch / transformers / peft / cloud-SDK
  boundary (e.g. `reportArgumentType`, `reportCallIssue`, `reportAttributeAccessIssue`,
  `reportPrivateImportUsage` against third-party stubs). These are not trivial
  one-line fixes and clearing them cleanly would require broad `type: ignore`
  bloat or re-typing third-party surfaces.
- **Decision:** the Pyright CI step **keeps `continue-on-error: true`** so the
  known debt does not block the release, but it is recorded here (41 errors) so no
  silent debt remains. Typechecking is not yet enforced; enforcing it is deferred
  to a dedicated typing pass.

---

## 1.0.0 Remediation (historical)

## Pre-Remediation Assessment

| Category | Score | Notes |
|----------|-------|-------|
| A. Security | 6/10 | SECURITY.md existed (v0.1.1) but was template; no threat model in README |
| B. Error Handling | 8/10 | Custom error classes, typer CLI with rich output |
| C. Operator Docs | 9/10 | Excellent README, CHANGELOG, LICENSE, --help via typer |
| D. Shipping Hygiene | 6/10 | CI exists but no coverage, no verify script, pre-1.0 version |
| E. Identity (soft) | 10/10 | Logo, translations, landing page, metadata all present |
| **Overall** | **39/50** | |

## Key Gaps

1. SECURITY.md was template only — needed proper data scope
2. No threat model / Security & Data Scope in README
3. Version still at 0.2.0 — needs promotion to 1.0.0
4. No coverage in CI, no verify script, no dep-audit

## Remediation Priority

| Priority | Item | Estimated effort |
|----------|------|-----------------|
| 1 | Fill SECURITY.md + add threat model to README | 5 min |
| 2 | Bump version to 1.0.0, add Makefile, update CI | 10 min |
| 3 | Add SHIP_GATE.md + SCORECARD.md | 5 min |

## Post-Remediation

| Category | Before | After |
|----------|--------|-------|
| A. Security | 6/10 | 10/10 |
| B. Error Handling | 8/10 | 10/10 |
| C. Operator Docs | 9/10 | 10/10 |
| D. Shipping Hygiene | 6/10 | 10/10 |
| E. Identity (soft) | 10/10 | 10/10 |
| **Overall** | **39/50** | **50/50** |
