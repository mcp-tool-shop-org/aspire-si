# Changelog

All notable changes to ASPIRE will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.3] - 2027-01-02

### Security & Hardening
- **Checkpoint evaluation sanitization, `safetensors` enforcement & Pages CI hardening (`#222`, `#223`, `#225`):** Sanitized checkpoint evaluation configs, enforced `safetensors` / `weights_only=True` across example workflows, replaced the quadratic function-call regex in `PerformanceAnalyst` with a linear-time scan, and hardened GitHub Pages checkout credentials, PR site builds, npm caching, and PR-only workflow cancellation.

### Performance
- **PEFT/LoRA `final_hidden` unwrapping & shared-encoder hidden-state routing (`#221`, `#222`, `#224`):** Unwrapped multi-layer PEFT/LoRA wrappers in `final_hidden` to skip vocabulary logit projection, routed shared-encoder critic and dialogue hidden-state extraction through `final_hidden`, and eliminated duplicate final-turn dialogue evaluation.

## [2.0.2] - 2026-12-29

### Security & Hardening
- **Code teacher ReDoS hardening & dependency audit hygiene (`#218`, `#219`):** Eliminated cubic backtracking regex patterns in code teacher evaluation (`557/557` tests passing) and aligned locked dependency audit configuration with documented time-boxed exceptions for upstream optional `[forge]` (`gradio`) advisories (`orjson 3.13.0`, `pillow 13.0.0`).

## [2.0.1] - 2026-12-08

### Added

- **OpenSSF Scorecard & Best Practices compliance**: added `.github/workflows/scorecard.yml` for weekly SARIF/OIDC Scorecard audits and the OpenSSF Best Practices passing badge in `README.md`.
- **Fuzzing & property-test harnesses**: added `fuzz/fuzz_aspire.py` and deterministic fuzz/property tests (`tests/test_fuzz_harnesses.py`) executed with warnings-as-errors in CI.
- **Reproducible `uv.lock` lockfile**: committed locked dependency graph including `cpu`/`gpu` PyTorch extras for deterministic CI and release builds.

### Security

- **Workflow & supply-chain hardening**: SHA-pinned all GitHub Actions across `ci.yml`, `pages.yml`, `release.yml`, and `scorecard.yml` with explicit least-privilege `permissions` blocks, SLSA build provenance attestation, and strict `pip-audit` checks on the exported lockfile closure.
- **Runtime & script hardening**: tightened input validation, safe path/subprocess handling, and pinned setup steps across `aspire/` core modules, `integrations/code/`, `examples/`, `SECURITY.md`, and `CONTRIBUTING.md`.

## [2.0.0] - 2026-12-06

The first major release of **aspire-si**. It consolidates two sessions of
supply-chain and runtime hardening behind a single version bump. The installed
`aspire` import package keeps its public API; the major bump reflects the
hardened dependency floors, the new `aspire-si-gates>=1.8.0` runtime dependency,
and the stricter default safety posture.

### Added

- **Hardened dependency floors** (Session 1): every base dependency floor is
  raised against 2025–2026 advisories and resolves cleanly on CPU torch with
  Python 3.11/3.12 (e.g. `accelerate>=1.16.0` for CVE-2026-69112, `torch>=2.10.0`,
  `transformers>=5.3.0`, `protobuf>=6.33.5`).
- **Isolated optional extras** (Session 1): cloud teacher SDKs (`anthropic`,
  `openai`) and `wandb` moved out of the base runtime into opt-in extras —
  `[cloud]` (with the backward-compatible `[teachers]` alias), `[wandb]`, and the
  convenience `[all]` — so `import aspire` works with them absent and no
  third-party SDK is pulled in unless requested.
- **Strict dependency audit** (Session 1): the `dep-audit` CI job installs the
  full tree with `[all]` and runs `pip-audit --strict --desc` against PyPI's
  advisory database, so a vulnerable transitive pin fails CI.
- **`aspire-si-gates>=1.8.0` runtime dependency** (Session 2): now a first-class
  base dependency with a `gates_identity()` SHA-256 parity check
  (`verify_gates_identity`), so a swapped or tampered gates module is detected at
  runtime rather than silently trusted.
- **Host page-cache memory-projection guard** (Session 2): projects host
  page-cache memory before a run and halts rather than driving the host into
  thrash.
- **`--allow-uncalibrated-device` fence** (Session 2): NPU/iGPU runs on
  uncalibrated devices are refused unless the operator explicitly opts in with the
  flag, which is recorded in the receipt.
- **Configurable `--max-truncation-rate` stop-line** (Session 2): the truncation
  stop-line is operator-configurable and its value is written into the run
  receipt.
- **ScalarScope `1.1` export fields** (Session 2): `steps_are_time`,
  `replayed_scores`, and evaluator metadata are recorded so ScalarScope reads a
  run's step axis and score provenance correctly.
- `examples/verifier-distill/s2_grpo_smoke.py`: `--t0-pass` runs the S2 v1.1 greedy T=0, n=1 pass over Set U union C
  (184 items, C inside U, batch 1) on the base model or a saved `--checkpoint` adapter, through the trainer's own
  `run_v11_t0_pass`, so its outputs compare with the step-0 pass. It needs `--s2-v11` and `--pass-id`, refuses every
  training and pass-mode flag, checks the U and C digests, and writes `s2-hf-t0pass.jsonl.gz` (one fsynced row per item,
  with the model's text), `s2-hf-t0pass-header.json` (every pin) and a text-free `s2-hf-t0pass-summary.json`. A killed
  run resumes by item against a sha-checked header. `--venue colab` skips the 5090 preflight and records `nvidia-smi`
  instead. No trainer function changed. Coverage: 90.18% overall, floor 90 (CI enforces 90).

### Changed

- **Safe weight loading enforced by default** (Session 1): `torch.load(...,
  weights_only=True)` on every checkpoint load plus `use_safetensors=True` on
  Hugging Face model loads; CI and the package set
  `TORCH_FORCE_WEIGHTS_ONLY_LOAD=1` process-wide so a forgotten call still refuses
  pickles.
- Version bumped `1.5.0 → 2.0.0`; the stale `aspire.__version__` drift is
  corrected so `pyproject.toml` and the import package agree.

### Fixed

- `examples/verifier-distill/quote_rule.py`: `classify_quote_rung` treats `[...]`, `[…]`, `. . .`, and `…` as
  ellipsis separators, and tries punctuation-stripped matching per segment when an ellipsis is present
  (diagnostic labels only; reward unchanged; waterfall counts reported before this change overstate
  fuzzy/unmatched slightly).

### Security

- Supported-versions table now covers `2.0.x`; SECURITY.md documents the
  `weights_only=True` + `use_safetensors=True` enforcement, the gates identity
  parity check, and the isolated `[cloud]` extras.

## [1.5.0] - 2026-11-07

This release changes the example tooling and the tests. The installed `aspire` package has no code changes.

### Added

- Verifier-plan smoke test S1 (`examples/verifier-distill/s1_nli_critic.py`): an NLI critic run on the Intel NPU and iGPU,
  with its [pre-registration](docs/runs/2026-10-10-smoke-s1-prereg.md) and receipts. It failed its pass line on both devices
  (see the run note in `docs/runs/receipts/2026-10-10-smoke/`).
- Verifier-plan smoke test S2 (`examples/verifier-distill/s2_grpo_smoke.py`): a GRPO memory-and-speed smoke on one GPU,
  with its [pre-registration](docs/runs/2026-10-10-smoke-s2-prereg.md), an exclusive-GPU guard that works on Windows,
  memory flags, per-phase allocator logging, a probe mode, a hash deny-list and CPU tests.
  - Prompt draws are recorded (`s2_draw.py`, `--draw`), and `--rollout-only` counts correct items per prompt.
  - Logging: save-all output (written crash-safe), logging and post-pass modes, `--stop-after-new`, and S2 sign diagnostics
    with a pre-pass baseline and seed.
  - GRPO loss masks, truncation handling, `--stress-pool {selected,tune}` with width telemetry, and the offrig quote rule
    (`quote_rule.py`), including its edge cases.
  - A CT interview pipeline (`s2_interview.py`, `s2_interview_tag.py`).
- `examples/verifier-distill/s2_grpo_smoke.py`: the S2 GRPO training run, launchable in chunks.
  - `--arm mech|critic`, `--train-seed`, `--trunc-window-updates` and `--trunc-halt-rate` name a training run.
    All four are required, with no defaults, once any training flag is given.
  - `--stop-after-updates N` ends a chunk cleanly. The train state (LoRA tensors, AdamW state, RNG states,
    global step, CT guard, truncation window, and the length and sha256 of every archive) is saved every
    `--state-every-updates` updates (default 10) and at the chunk's end; the last 2 saves are kept.
    `--resume-from <chunk dir>` continues into a fresh `--out` from the latest save. After a kill it cuts a
    copy of each archive back to the save point and records the cut.
  - A resume marks the chunk it consumed (`CONSUMED_BY.json`). Resuming a consumed chunk, or any state that is
    not the run's newest, is refused (`RESUME_ALREADY_CONSUMED`, `RESUME_NOT_LATEST`). The one escape,
    `--resume-override-reason`, is recorded, and every later chunk of that run carries `forked_or_rewound: true`
    and a verdict line ending `FORKED_OR_REWOUND`. The claim (`CONSUMED_BY.json`) is created exclusively
    just before the resuming chunk's first save: of two resumes racing for one chunk, the later halts with
    `S2-TRAIN-HALT-RESUME_RACE_LOST` and saves no state. A cut re-checks the saved prefix, hashes its copy, and leaves
    `CUT.json` in the killed chunk naming the canonical copies.
  - Resume refuses any difference in the run header: settings, seeds, holdout and draw shas, aspire commit,
    and the sha256 of the script, `quote_rule.py` and `s2_draw.py`, model revision, frozen stack.
  - Resume is state-exact on the CPU. On CUDA it restores all state, but the kernels are not
    bitwise-deterministic; nothing switches deterministic mode on, and the header records
    `cuda_deterministic: false` with the cuDNN and cuBLAS settings.
  - Training is seeded: the fresh LoRA's init, and each rollout by (seed, step, group). Save-all records the
    seed that was applied, and an unseeded smoke run records none.
  - A rolling truncation halt beside the CT collapse guard, sharing its halt path. Every guard window (S1, S2,
    U1, U2 and the truncation window) is appended to `s2-hf-guard-history.jsonl.gz`.
  - The critic arm: each all-wrong group gets one retry with a mechanical tool hint (offrig's quote rule and
    lexical retrieval; NLI stays off because S1 failed). Retries are scored on gold and archived in
    `s2-hf-critic-retries.jsonl.gz`. They never enter the loss, the guards or the training save-all, and
    they draw from a forked RNG. The registered runs are mechanical only; this arm is a diagnostic.
  - Training verdicts: `S2-TRAIN-CHUNK-OK` and `S2-TRAIN-COMPLETE` (exit 0), `S2-TRAIN-HALT-<rule>` (exit 2),
    `S2-TRAIN-FAIL` (exit 1).

### Changed

- Coverage now also counts `examples/verifier-distill`, and CI's floor of 90% applies to it.
- Public files no longer name personal desktop apps: the canned desktop is OS-only, and a test keeps the names out.
- The site's lockfile moves `undici` to 8.12.3 and `zod` to 4.6.7 (4 Dependabot alerts).

### Fixed

- Two S1 label counts in the docs were counted on a truncated key and are corrected.

## [1.4.0] - 2026-10-23

### Added

- `examples/sft-experiment/sft.py`: training mechanics for distillation ladders (#168).
  - `--chat-template-kwargs` applies the same template options to every chat render.
  - `--overlong drop` (the default) drops and counts over-long items instead of truncating them,
    and `--max-dropped-fraction 0.01` stops before training if too many are dropped.
  - `--gradient-checkpointing` on the bf16 path.
  - `--ledger` / `--record-package` record each run's adapter, merged model, GGUF and Ollama digest.
    `update_ledger` matches `out` before falling back to `arm` and `seed`, and doesn't stamp an
    unrequested default seed.
- Handbook: a page on the fine-tuning experiment and the distillation options.

### Changed

- LICENSE and the forge integration's metadata name mcp-tool-shop as the copyright holder and author (#169).
- The release workflow pins `pypa/gh-action-pypi-publish` to v1.14.3 (GHSA-5xjx-3w67-w9x9) (#166).

### Fixed

- The 1.3.0 changelog entry had picked up #168's options, which weren't in 1.3.0; they're listed under 1.4.0.
- The handbook no longer says the policy-gradient term is planned for 1.3.0; it's still planned (#11).

## [1.3.0] - 2026-10-14

### Added

- `examples/sft-experiment/`: the fine-tune-then-ASPIRE experiment (#11) and its
  [run report](docs/runs/2026-10-07-sft-then-aspire.md). It holds:
  - a dataset builder that keeps evaluation prompts out by word overlap and embeddings;
  - a judge set of one-sentence planted errors;
  - a cleaning step that records every drop;
  - QLoRA fine-tuning;
  - probes with schema 1.1 drift exports;
  - the held-out and judge measures, with intervals that resample prompts;
  - pod scripts that check the rented host's CUDA driver, GPU memory and download speed before
    installing anything.

  Result, over three training seeds ([run 1 report](docs/runs/2026-10-07-run-1-seeds.md)):
  fine-tuning the student before ASPIRE makes no reliable difference to how well the critic spots
  planted errors, with either teacher. A first single-seed result said it hurt the composite
  critic (0.65 against 0.87); two more seeds did not bear that out. The critic's accuracy varies
  much more between training runs than between conditions (the composite control ranged from
  0.43 to 0.87). The hidden-state trajectory replicates: the fine-tune moves the student about
  30 times as far as ASPIRE does, always in the same direction, and ASPIRE's own drift opposes
  that direction in every seed, with or without the fine-tune.

- Judges read order-averaged ([report](docs/runs/2026-10-08-kev-confirmation.md)): `fresh_pairs.py`
  plants errors on new prompts, `judge_kev.order_averaged` averages a judge's probabilities over
  both answer orders, and `judge_logprob.py` reads the teacher's A/B log-probabilities. By single
  choices every judge tried is position-biased and below 0.75. Order-averaged, on 149 fresh pairs,
  Kev-4B reaches 0.973 (CI 0.946 to 0.993), Kev-9B 0.859 and the 32B teacher 0.886. Kev-4B,
  read this way, is the reference judge for later comparisons.

- Step 2 ([report](docs/runs/2026-10-08-step-2.md)): critics trained on 128 prompts instead of 32
  score higher on planted errors (mean 0.745 against 0.635, every seed up by 0.10 to 0.13), but
  differ between seeds exactly as much (a range of 0.181 at both). The fine-tune comparison waits
  for a critic setup that varies less.

- Critic-init test ([report](docs/runs/2026-10-08-critic-init.md)): one draw of the critic's
  initial weights, with nothing else changed, produced a critic that prefers the flawed answer
  (0.315, interval entirely below 0.5). Under the committed rule both the critic's initial weights
  and the run's seed carry the spread between runs; the ranges rest on three runs each and one
  noise-floor pair.

- `critic.init_seed` (config, default unset): seeds the critic's initial weights apart from the
  run's seed, leaving the run's own random stream (student adapter, data order, sampling) as if no
  critic had been built. Unset, nothing changes. Used by the critic-init test
  ([plan](docs/runs/2026-10-08-critic-init-plan.md)).

- Critics with chosen attributes ([report](docs/runs/2026-10-08-auditor.md)): the critic found by
  chance that prefers flawed answers reads as an auditor on fresh pairs (0.678 [0.582, 0.763]).
  Fostered Auditor and Advocate heads on three feature sources trained, but the shuffled-label
  control failed by design (a learnable edit takes a random sign), so no role reading is made. The
  descriptive numbers show heads that separate a pair (up to 0.97) but barely flag a lone flawed
  answer (AUC about 0.55).

### Changed

- `aspire.teachers.local`: the scoring request and its parser are module functions
  (`evaluation_request`, `parse_evaluation`, `extract_score`, `extract_improved`), so other code
  scores exactly as the local teacher does. The request text and the parsed scores are unchanged.

### Security

- **Workflow jobs run with a read-only token by default.** `ci.yml` had jobs with no `permissions` block, so they inherited the repository default token. A top-level `permissions: contents: read` now applies to every job that does not set its own (the jobs that publish or write keep theirs). Closes the `actions/missing-workflow-permissions` code-scanning alerts.

## [1.2.0] - 2026-10-07

The first end-to-end run on real models: a local teacher, a composite of two, a checkpoint that
loads back, and a critic you can score responses with. Running it found the bugs below; each
is fixed and covered by a test that failed before the fix.

### Security

- Loading a checkpoint can no longer run code from it. The critic, the code trainer and the
  isaac trainer load `.pt` files with `torch.load(weights_only=True)`. aspire-si allows torch
  2.0, and before torch 2.6 the default unpickled any object, so a crafted checkpoint handed to
  `aspire judge` or `load_checkpoint` could execute code. A test fails if any `torch.load` call
  leaves the flag out.

### Added

- `aspire.judge`: `Judge.from_checkpoint(path)` loads what `aspire train` saved (student, its
  LoRA adapter, critic and config) and scores responses with `score(prompt, response)` and
  `score_many(...)`; `critic_score(student, tokenizer, critic, prompt, response)` does the same
  for models you loaded yourself. This is the scoring function the docs used to leave to you.
- `aspire judge CHECKPOINT --prompt ... --response ...` (or `--pairs file.json`, `--json`):
  the critic's 0-10 score without calling the teacher.
- Local and composite teachers from the config and the CLI: `--teacher local --teacher-model
  <model>`, `teacher.local_model_path`, `teacher.local_load_in_4bit`, and
  `default_teacher: composite` with `teacher.composite_members` (each a registered name or
  `local:<model>`) and `teacher.composite_strategy`. `--student-model` sets the student.
- `examples/local-run/`: a run that costs nothing (1B student, 3B local teacher, 24 GB GPU), its
  composite variant, and 32 prompts. `examples/pod-run/`: the configs of the runs behind
  ScalarScope's real fixtures (1.5B student, 32B teachers in 4-bit).
- The local teacher asks for JSON with a score per evaluation dimension, reads it (fenced or
  bare), and falls back to a score in the text. `metadata["parse"]` says which happened.
- An instruct model's own chat template is used for the student's turns, the local teacher's
  requests and the text the critic reads.
- `teacher.evaluate_each_turn` (default on): the teacher scores every turn as well as the last.
  Training reads only the final evaluation, so turning it off halves the teacher's work without
  changing what the student and critic train on.
- The geometry export is written after every epoch as well as at the end, so a run stopped
  early (a deadline, Ctrl+C, a crash) keeps the epochs it finished.
- `examples/pod-run/`: the configs and scripts of the first real-model runs, including
  `probe.py` and `drift.py`. `probe.py` replays a fixed set of exchanges through the base student
  and every epoch checkpoint; `drift.py` writes a geometry export of what training changed, with
  prompt identity removed. Run report: `docs/runs/2026-10-06-pod-run.md`.
- Geometry exports are schema 1.1. `run_metadata.step_axis` (`training_step` or
  `checkpoint_by_item`, with `checkpoints`) and `run_metadata.scalar_source` (`live`, `replayed`
  or `fixed_per_item`) say how to read the steps, so ScalarScope can withhold time-based
  comparisons on probe and drift exports and failure dips on replayed scores. The trainer marks a
  run of more than one epoch as `replayed`. `examples/pod-run/upgrade_export.py` adds the two
  facts to a 1.0 export written by the trainer, without touching its data.

### Changed

- The critic now reads the student's hidden states over the **prompt and the response the
  teacher scored**. It used to read the prompt alone, so it learned to predict a score from the
  question and could not judge a response.
- The README, handbook and landing page say what training does today. The critic learns the
  teacher's score (its reasoning head is not trained). The student's LoRA adapter learns
  representations that help the critic predict that score; it is not yet trained toward better
  answers, because the trainer does not feed the reward, contrastive or trajectory losses. That
  is planned for 1.3.0 ([#11](https://github.com/mcp-tool-shop-org/aspire-si/issues/11)). The
  translated READMEs carry the corrected sections in English until they are regenerated.
- The Claude teacher defaults to `claude-sonnet-5-5` (was `claude-sonnet-4-20250514`). It sends
  a `temperature` only to models that accept one (Sonnet 5 and later, Opus 4.7 and later and
  Fable reject a non-default value), reads the answer from text blocks so a thinking block
  before it is skipped, and raises `ASPIRE_CLAUDE_TEACHER` when Claude declines a request.
- The default `device` is `cuda` when torch can use it and `cpu` otherwise (was always `cuda`).
- `aspire train` options left off the command line keep the config file's values. `--teacher`,
  `--epochs` and `--output` used to overwrite them with `claude`, 3 and `outputs` every time.
- A geometry export's condition names the teacher (`local:Qwen2.5-32B-Instruct`, or
  `composite (vote): ...`) instead of the setting's value.

### Fixed

- Checkpoints could not be loaded: `config.yaml` was written with Python path tags that the
  YAML reader refuses. `aspire evaluate` failed on every checkpoint.
- `aspire evaluate` wrapped the student in a second LoRA adapter, so the trained weights were
  never loaded and evaluation ran on an untrained adapter.
- The default critic (`CriticHead`) could not be loaded from `critic.pt`: its saved settings
  lacked the input size. `MultiHeadCriticHead` round-trips too.
- A bf16 or 4-bit student handed bf16 hidden states to the float32 critic.
- The local teacher could not be built (the trainer passed it an API model name), and a
  composite teacher could not be built at all. `get_teacher(name, name=...)` failed because the
  registry's own parameter was called `name`; it is positional-only now.
- The local teacher always took 2048 input tokens plus up to 768 new ones, past the context of
  smaller models, and cut long requests from the end, losing the instructions. It now fits the
  request to the model's context and drops the beginning.
- Dialogues reloaded from the cache (every epoch after the first) lost their dimension scores,
  each composite member's score and the scored response. The geometry export of a run longer
  than one epoch had no scalars and a single professor after epoch 1.
- Persona teachers (`socratic`, `scientific`, ...) are Claude teachers but were given the OpenAI
  model name.
- On a Windows console or redirected output that uses a code page such as cp1252, the progress
  bar stopped training with a `UnicodeEncodeError`. Characters the console cannot show print as
  `?` now.

Found by the real-model run on a rented GPU (a 1.5B student, 32B teachers), each with a test:

- The student's turns were cut at 512 tokens from the end: the trainer never passed
  `student.max_length` to the dialogue generator, and truncation dropped the end of the input.
  By the third turn the cue to answer was gone, the student continued the dialogue
  mid-sentence, and that reply was what the teacher scored. The generator now gets the
  student's `max_length` and, past it, drops the beginning of the dialogue instead.
  (`TestPodRunFixes::test_student_input_loses_its_beginning_not_the_cue_to_answer`,
  `test_trainer_passes_the_students_max_length_and_turn_evaluation`)
- Local teachers wrote LaTeX (`\(`) and raw newlines inside JSON strings, so complete
  evaluations were rejected and fell back to the default 5.0. Invalid escapes are repaired and
  raw newlines accepted. (`test_teacher_json_with_latex_escapes_and_raw_newlines_parses`)
- An evaluation could take only 768 tokens, which cut verbose teachers off mid-JSON (a score
  and an explanation for each of nine dimensions, plus an improved response). It may take
  1536. (`test_evaluations_have_room_for_every_dimension`)

## [1.1.0] - 2026-10-06

The first release as aspire-si, and the first on PyPI.

### Changed

- Renamed to **aspire-si**: the repository is `mcp-tool-shop-org/aspire-si` and the PyPI
  distribution is `aspire-si`. The import package is still `aspire`.
- Restored as its own repository with a fresh history; the versions below were released from
  the earlier `aspire-ai` repository, whose tags are not carried over.
- CI fails when a test fails (the test step used to be allowed to fail), installs the CPU build
  of torch, runs the geometry demo, and checks the Atlas map.
- Dependabot runs monthly, three pull requests at most, with grouped updates.
- New logo: the rocket A reading ASPIRE-SI (brand slug `aspire-si`), in the README and the
  handbook header.
- The PyPI workflow is `release.yml`, publishing with Trusted Publishing through the `pypi`
  environment. It refuses a release whose tag does not match the version in `pyproject.toml`,
  and pins the publish action to a commit.
- Coverage is held at 90%: CI runs `pytest --cov-fail-under=90` over `aspire/` and
  `integrations/`, and `codecov.yml` sets the same target for the project and for each pull
  request. Codecov uploads over OIDC, without a stored token. Coverage is now 99%, up from 62%.
- `use_wandb` defaults to off, as it already did in the integrations: logging to Weights &
  Biases sends run data to a third party.
- The Isaac integration's default device is `cuda` only when torch can use one, and `cpu`
  otherwise, so its examples run on a machine without a GPU.
- The code integration's security auditor deducts by severity (high 3, medium 1.5, low 1) instead
  of a flat 1.5 per pattern. `eval` or `exec` applied straight to `input()` costs 4 more and is
  named as such, so `def f(): eval(input())` now scores 2.5 instead of 8.
- The handbook and landing page run on Astro 7 and Starlight 0.42, with the sidebar in the shape
  Starlight 0.39 and later require.
- The README, landing page and handbook no longer say the student refines its own output at
  inference time. ASPIRE ships the trained critic, which judges a response without the teacher;
  a refine loop around it is the user's to write, and the docs now show one.

### Added

- Training-dynamics export for ScalarScope: `aspire.geometry.GeometryRecorder`,
  `aspire train --geometry`, and the `training.geometry_export`, `geometry_every` and
  `geometry_window` settings. The trainer records each batch and writes `geometry.json` in the
  output directory.
- A composite teacher's vote keeps each member's score in `metadata["teacher_scores"]`.
- `examples/geometry_demo.py` writes two simulated exports without a model or API key.
- Atlas map (`atlas/`).
- `aspire.errors.AspireError`: every error ASPIRE raises on purpose has a `code`, `message`,
  `hint`, optional `cause` and `retryable`. Teacher, config and input errors subclass it.
- The CLI reports errors as code, message and hint without a traceback, and exits 1 for
  something the user can fix, 2 for a failure while running, 130 when interrupted. New global
  options `--quiet`, `--verbose` (prints the resolved settings) and `--debug` (shows tracebacks).
  The `aspire` entry point is now `aspire.cli:run`.
- `aspire train` and `aspire evaluate` say so when a config, prompts or checkpoint file is
  missing or malformed, instead of failing with a traceback or quietly using the defaults.
- `integrations.code` exports `CodeSample`, `CodeCritique` and `Language`, which its README and
  examples already imported from it.
- Handbook page "Watching Runs in ScalarScope".
- About 1,550 new tests, covering the Isaac, Forge and code integrations and the perception
  modules, which were mostly untested.

### Fixed

- The trainer tests ran PEFT's real LoRA wrapper on mock models, which never returned; 26 of them
  hung until the timeout. They now pass the model through, and the epoch tests set up the
  schedulers that `train()` would create.
- `PeftModel` and `bitsandbytes` are imported where the trainer module loads, and a missing
  `bitsandbytes` says so when the 8-bit optimizer is chosen.
- The long-path test skips, instead of failing, on Windows machines without long paths enabled.
- The integration READMEs, examples and quick starts imported `aspire.integrations`, which does
  not exist; they import `integrations` now.

Bugs the new tests found, each now covered by a test that failed before the fix:

- **Isaac:** a trajectory scored 0.0 got the lowest replay priority instead of the highest;
  `DummyIsaacEnv` never started a new episode, so collection could loop forever; `train(epochs=0)`
  ran the full schedule; checkpoints could not be loaded back (they now hold plain values and
  load with `weights_only=True`); a one-layer policy failed on any state size; the LSTM critic's
  improvement shape shrank under a padding mask.
- **Code:** Rust was detected as JavaScript; `async def` functions were not counted; `a / 0.5`
  was flagged as division by zero; the SQL-injection regex never matched; the `secrets` module was
  flagged as a leaked secret; an LLM score of `45/100` read as 10/10; a repository under a folder
  named like a skip word yielded no files; one failed clone stopped every remaining one; an empty
  balanced dataset raised; a sample's `commit` was lost on a round trip; a module student had no
  tokenizer; checkpointing an unknown component raised `UnboundLocalError`.
- **Forge:** the image critic re-initialised the frozen CLIP encoder's weights; a vision teacher
  reply that was JSON but not an object raised instead of falling back.
- **Perception:** a chaos injection carried over to later chaos-free prompts; an evaluation that
  scored some categories was diluted by the unscored ones (a perfect partial score read about
  2.6/10); "may" was found in "mayor" as a hedge; a character's saved activation contexts and
  values were lost on load, and a string priority crashed sorting; the uncertainty variance was
  NaN for one sample; the completeness reflection prompt could be dropped; `[batch, vocab]`
  logits failed; five chaos types had no generator and a requested type could come back as
  another; empty text and a zero-epoch ramp raised; syntropy coherence was NaN for one token;
  gratitude and anxiety were left out of the emotional trend.
- **Core:** a chat-formatted dialogue with no turns dropped the prompt; an unknown optimizer name
  left the trainer without one (it now raises).

## [1.0.0] - 2026-02-27

### Added

- SECURITY.md with vulnerability reporting and data scope
- SHIP_GATE.md and SCORECARD.md for product standards
- Security & Data Scope section in README
- Scorecard in README
- Makefile with verify target (lint + test + build)
- Coverage reporting in CI with Codecov upload

### Changed

- Bumped version from 0.2.0 to 1.0.0

---

## [0.2.0] - 2026-02-23

### Fixed
- **Ruff lint**: resolved all lint errors in `aspire/` (unused imports, f-string syntax, import sorting)
- **Python 3.10 compatibility**: replaced backslash escapes in f-strings with single-quoted strings in teacher modules
- **Line length**: bumped to 110 and reformatted codebase

### Changed
- CI workflow: added `paths:` filters, `concurrency` group, `workflow_dispatch`, bumped `setup-python` to v6
- CI test matrix trimmed to Python 3.11 + 3.12 (dropped 3.10 — still supported at install time)
- Ruff config: added `N812` ignore for PyTorch `functional as F` convention

---

## [0.1.3] - 2026-02-18

### Fixed
- License metadata added to pyproject.toml
- Repository URLs updated to `mcp-tool-shop-org`
- Brand logo added to package

### Changed
- Moved repository to `mcp-tool-shop-org/aspire-ai`
- Added publish workflow for PyPI trusted publishing

---

## [0.1.2] - 2026-01-28

### Added
- Perception Module with cognitive empathy, syntropy, and security hardening
- Theory of Mind tracker, metacognition module, controlled chaos generator
- Character system with persistent personality and value alignment
- Empathy evaluation with perception-aware scoring
- Performance tests and issues punch list
- Press release for Perception Module launch
- CODE_OF_CONDUCT.md and authors metadata

### Changed
- Test coverage expanded to 659 tests

---

## [0.1.1] - 2026-01-22

### Added
- `aspire doctor` command for environment diagnostics
- `--version` / `-V` flag to CLI
- Helpful error messages for missing API keys
- SECURITY.md for vulnerability reporting
- Dependabot configuration for automated dependency updates
- Comprehensive CONTRIBUTING.md guide
- Input validation for all teacher implementations
- Expanded test suite with 7 new test files
- CI and PyPI badges to README

### Changed
- CLI now shows help when run without arguments
- Improved error handling across the codebase

### Security
- Added ClaudeTeacherError and OpenAITeacherError for better error handling
- API keys now validated before use with actionable error messages

## [0.1.0] - 2026-01-22

### Added
- Initial release of ASPIRE
- Core training loop with student-critic-teacher architecture
- Teacher implementations:
  - ClaudeTeacher (Anthropic API)
  - OpenAITeacher (OpenAI API)
  - LocalTeacher (local models via transformers)
- Teacher personas:
  - Socratic - teaches through questions
  - Scientific - demands evidence and rigor
  - Creative - encourages novel thinking
  - Adversarial - stress-tests reasoning
  - Compassionate - balances challenge with encouragement
- CompositeTeacher for multi-teacher ensembles
- Critic architectures:
  - CriticHead - lightweight MLP on student hidden states
  - SeparateCritic - independent encoder model
  - SharedEncoderCritic - shared encoder with student
- Loss functions:
  - Critic score prediction loss
  - Critic reasoning alignment loss
  - Student reward loss
  - Contrastive loss (student vs teacher improved)
  - Trajectory improvement loss
- Dialogue generation system with caching
- CLI commands: `train`, `evaluate`, `dialogue`, `teachers`, `init`
- Pydantic-based configuration with YAML support
- Integration modules:
  - Stable Diffusion WebUI Forge (image generation)
  - Isaac Gym/Lab (robotics)
  - Code assistants (code review)
- Full Windows compatibility (RTX 5080/Blackwell support)
- Comprehensive test suite

### Technical Details
- Python 3.10+ required
- PyTorch 2.0+ with CUDA support
- 4-bit and 8-bit quantization support via bitsandbytes
- LoRA fine-tuning via PEFT
- Async teacher API calls
