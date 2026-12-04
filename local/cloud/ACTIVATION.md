# Activating one cloud opt-in at a time (T3 variants)

This is the deliberate, reversible path from the unchanged cloud baseline to **one** opted-in
T3 provider instance at a time. Nothing here is applied automatically: registration is the only
step that writes T3 settings, and it is always a separate, explicit command.

Prepared and validated offline on 2026-12-04. No live T3 activation, no worker restart, no
hosted inference, and no paid probe was performed while writing this runbook.

## What a variant is

The baseline instance `pi-ollama-cloud` keeps using `local/pi-cloud` with no `--cloud-*`
options. Each variant is a second, additive provider instance whose `config.binaryPath` points
at a dedicated wrapper in this directory:

| Variant (`--variant`) | Wrapper | Pre-args | T3 instance id | Effect |
|---|---|---|---|---|
| `coding` | `pi-cloud-coding` | `--cloud-profile coding` | `pi-ollama-cloud-coding` | ordinary coding allowance (≤65,536) + matching compaction reserve |
| `long` | `pi-cloud-long` | `--cloud-profile long` | `pi-ollama-cloud-long` | long profile allowance/reserve per `BUDGET-POLICY.md` |
| `max` | `pi-cloud-max` | `--cloud-profile max` | `pi-ollama-cloud-max` | digest-bound DeepSeek 393,216 allowance candidate; other models keep baseline |
| `summary` | `pi-cloud-summary` | `--cloud-summary on` | `pi-ollama-cloud-summary` | fail-closed summary hook capped at 8,192 output tokens per request |
| `reasoning-high` | `pi-cloud-reasoning-high` | `--model gpt-oss:20b --cloud-reasoning high` | `pi-ollama-cloud-reasoning-high` | GPT-OSS startup with explicit high effort; picker narrowed to the two eligible IDs |

`pi-cloud-reasoning-high-gpt-oss:20b` is a symlink alias of `pi-cloud-reasoning-high` (the name
encodes the model that effort requires). Effort only exists for `gpt-oss:20b` and
`gpt-oss:120b`; the 120b ID is selectable in the instance's picker after startup.

T3's shipped Pi settings schema (0.1.10) supports `binaryPath`, `launchArgs` and `customModels`.
Variants use only `binaryPath` + `customModels`, the combination already proven by the baseline.
`launchArgs` is deliberately unused: it is one string applied to every launch of an instance,
while a versioned wrapper file is auditable, testable and keeps the baseline byte-identical.

Each wrapper only prepends its opt-in and then `exec`s
`python3 <dir>/cloud.py launch <pre-args> "$@"`; user flags still follow. `--version`/`--help`
are passed through without pre-args so T3's keyless discovery probe stays cheap. Repeating the
wrapper's own option (for example `--cloud-profile max` on top of the coding wrapper) fails
closed. A later user `--model` on the reasoning wrapper wins over the pinned model, and the
launcher then rejects it before credential access unless it is GPT-OSS (T3 itself uses
`set_model`, not a launch `--model`).

## 0. Preconditions

Run all of these from this directory unless noted. Every one is offline and free.

```sh
python3 check-idle.py                                   # expect: IDLE, exit 0
/opt/homebrew/bin/python3.12 -m unittest test_cloud test_budget_policy test_reasoning_policy
/opt/homebrew/bin/python3.12 -m unittest test_activation
python3 check-adoption.py                               # expect: 5 variants; PASS
PATH=/opt/homebrew/bin:$PATH node replay-tests/test-replay.mjs   # expect 207/207
```

- `check-idle.py` is read-only (`/bin/ps` only). If it reports `ACTIVE`, wait for those workers
  to finish. Do **not** kill or restart them; activation never requires it. On macOS the worker
  agent directory is not visible in `ps` (Pi sets its process title), so the checker shows the
  launcher/worker pair and marks the directory as not exposed. It never opens it.
- Baseline expectation: the three original suites are 36/36; `test_activation` adds 10 checks
  for the wrappers and registration. Replay must stay 207/207.
- `check-adoption.py` must print `5 variants; PASS`. It executes the launcher's real
  materialization with fakes and starts disposable RPC children with a stub key, `PI_OFFLINE=1`
  and the fetch guard; it requests only `get_available_models`/`get_state`. Summary variants are
  materialization-only by design. It never reads/writes `~/.t3` and has no live-T3 target
  (`--t3` is refused).
- User authorization is required for any hosted smoke in step 3.
- The original T3 settings snapshot is `~/.t3/caches/145-pi-cloud/settings.before-cloud.json`
  (created once, 0600). Do not restore it wholesale later; see rollback.

## 1. Register exactly one variant instance

Preview the table without writing anything:

```sh
python3 cloud.py variants
```

Then register the chosen opt-in (this is the first and only live-T3 write):

```sh
python3 cloud.py register-t3 --variant coding
# or: long | max | summary | reasoning-high
```

What it does: validates the wrapper and its pre-args fully offline, then writes
`providerInstances.pi-ollama-cloud-<variant>` with `driver: "pi"`, the wrapper as `binaryPath`,
and the catalog's model entries as `customModels`. It preserves every other provider instance,
including `pi`, `pi-ollama-cloud` and StudioPilot's. Registering the same variant again overwrites
only that instance. The baseline is never created or modified by a `--variant` call.

Verify (read-only):

```sh
jq '.providerInstances | keys' ~/.t3/userdata/settings.json
jq '.providerInstances["pi-ollama-cloud-coding"].config.binaryPath' ~/.t3/userdata/settings.json
```

T3 may need a provider-settings refresh (or an app restart) before the new instance appears in
the picker. Registration does not restart or affect any running worker.

## 2. Prove a fresh process adopted the opt-in in T3

An existing thread reuses its running Pi process and keeps its startup snapshot. Activation is
therefore **new process only**:

1. Record `python3 check-idle.py` output (or `--json`).
2. Create a **new** thread and select the variant instance
   (`Pi · Ollama Cloud · coding`, …). Do not resume an old cloud thread.
3. Confirm a new launcher/worker pair appeared with a later start time, and that no previous
   process was replaced or restarted.
4. Pick a model. Budget and summary variants accept any hosted model. For `reasoning-high`,
   choose `ollama-cloud/gpt-oss:20b` (the wrapper's startup model) or
   `ollama-cloud/gpt-oss:120b`; any other choice reverts that session to baseline metadata for
   that model. T3 may still list other discovered models even though `customModels` is narrowed.
5. Offline evidence for the same claim is already in `check-adoption.py`: for budget variants it
   compares the RPC inventory's per-model `contextWindow`/`maxTokens` against the plan; for
   reasoning it compares `get_state`'s effective level (`high`) and effort metadata. Compaction
   reserve is not exposed by `get_state`; the checker asserts the materialized
   `compaction.modelOverrides`, the same values the replay suite proves operative.
6. The first T3 turn is hosted inference. If a hosted-free confirmation is required, stop after
   step 3 (process adoption is visible without a prompt) and treat any turn as step 3 cost.

If the instance is not selectable in T3, refresh provider settings; registration is safe and
idempotent. This live selection step is the only part that cannot be completed offline.

## 3. Smoke tests: what is free and what spends

| Check | Hosted inference? | Cost |
|---|---|---|
| `check-adoption.py` (all variants) | no | free; stub key, RPC state/inventory only |
| `check-idle.py`, `cloud.py variants`, `register-t3 --variant` | no | free |
| `cloud.py key-check` | no | free (entitlement not tested) |
| first short turn per variant | yes | small; one short answer |
| `cloud.py smoke` / `smoke-pi` | yes | one or two short completions, plus tool turns for `smoke-pi` |
| summary compaction probe (`--cloud-summary on`) | yes | **≤2 × 8,192 output tokens** per split-turn summary; fail-closed |
| reasoning turn at `high` | yes | ordinary completion allowance; reasoning folds into completion, no separate cap |
| full-length generation (e.g. 393,216) | yes | **out of scope**; unmeasured and intentionally not attempted |

Recommended minimum after activation: one short turn (“reply with a constant”) in the new
thread, then stop. Do not benchmark, do not request full-length output, and do not enable a
summary variant merely to “see it work” unless the ≤2×8,192 bound is acceptable. The summary
probe is the only check that can invoke a hosted summary; `check-adoption` deliberately proves
the summary policy without launching a compaction.

## 4. Rollback per opt-in

1. In T3 provider settings, remove only `pi-ollama-cloud-<variant>`. Do not restore the whole
   `settings.before-cloud.json` backup; it would overwrite newer preferences.
2. Running processes are unaffected: each keeps its startup configuration until it ends. New
   threads can no longer select the removed instance.
3. Optionally delete the wrapper after unregistering. Deleting it first makes T3 show a broken
   binary path for that instance.
4. There is no per-variant state on disk. Launcher agent directories are temporary and removed
   when the process exits; session JSONL stays in the shared
   `~/.local/state/pi-ollama-cloud/sessions` directory, exactly as for the baseline.
5. Re-activating is the same single `register-t3 --variant <name>` command.

Baseline rollback (not part of variant activation) is documented in `README.md`: remove only the
`pi-ollama-cloud` instance and the cloud actions, never the whole file.

## 5. What not to touch

- The baseline `pi-ollama-cloud` instance, `local/pi-cloud`, and `local/pi`.
- `~/.t3/userdata/settings.json` outside the deliberate `register-t3 --variant` write.
- StudioPilot workers and any running T3 worker: no restarts, no reloads, no editing of their
  private startup files.
- Upstream `packages/**`, `catalog.json`, `budget_policy.py`, `reasoning_policy.py`,
  `summary-policy/**`, `replay-tests/**`, and `ORCHESTRATION.md`.
- Hosted full-length generation or broad benchmarking without a separate explicit budget.

## Known limitations

- `customModels` is picker metadata. T3 merges it with models discovered from `models.json`, so
  the reasoning instance can still be switched to a non-eligible model; effort then reverts to
  baseline for that model.
- `get_state` exposes model/effort/compaction-enabled state but not compaction reserve values;
  adoption for budget variants uses materialization assertions plus the replay suite's
  operative-threshold proof.
- Summary adoption is materialization-only. A real summary is a hosted event with the bound
  above.
- `check-idle.py` cannot show worker agent directories on macOS because Pi's process title hides
  the environment; it reports launcher/worker PIDs, start times and session files only.
- T3's Pi `launchArgs` field exists in the shipped schema but is intentionally not used; the
  variant-wrapper path is the proven-schema path (`binaryPath` + `customModels`).

## Activation log

- 2026-12-04 ~12:34: user authorized all switches. All five variants registered live via `python3 cloud.py register-t3 --variant coding|long|max|summary|reasoning-high`; backup retained; baseline instance untouched.
- 2026-12-04 ~12:38-12:50: fresh-process proofs via real T3 delegation on each variant instance (5/5): READY_CODING / READY_LONG / READY_MAX / READY_SUMMARY (deepseek-v4.1-flash) and READY_REASONING_HIGH on gpt-oss:20b — the reasoning instance correctly pinned its eligible model.
- Rollback: delete the corresponding providerInstances entry; nothing else changes.
