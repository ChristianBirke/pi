# Cloud validation — 2026-12-04

## Offline saved-session replay validation

- Implementation delegate built `replay-tests/`: real Pi 1.8.0 v3 session fixtures, launcher-faithful materialization (`materialize.py` reusing `cloud.py` functions, no credentials), socket/DNS/TLS-blocking offline transport, and a bundled-CLI RPC replay driver. **Parent rerun: 207/207 checks, exit 0.** Offline suite 36/36.
- Restored-state semantics now verified end-to-end: startup restore + documented clamp on both GPT-OSS IDs across all seven saved levels (Off/Minimal→Low, Xhigh/Max→High, valid kept); `get_state` effective-not-requested with history keeping the unsupported value; baseline metadata without `--cloud-reasoning` even when restored state says otherwise; materialized budget reserve operative after restore (legacy/coding no compaction at ~60k tokens, long compacts); non-GPT-OSS sessions snapshot-identical to fresh baseline; mid-session switching + `switch_session` restores clamped levels.
- Findings adopted into docs: restored-state precedence is thinking-level only (explicit `--model` overrides the session model; REASONING-POLICY.md updated) and a session without a saved thinking entry uses Pi's fixed `medium` default, not the per-model map default. `reasoning_policy.py` expectations confirmed exactly against pinned source — no changes needed.
- Known limits (documented in replay-tests/VALIDATION.md): `reserveTokens` observable only behaviorally (no RPC read-out); `keepRecentTokens` 20000 equals Pi's default so its override is not discriminable; text-only restored transcripts exercise the F1 estimator split only in planner tests.

## Independent reserve review + F1/F5 fixes

- Offline review delegate (read-only) reviewed the planner against pinned Pi source: **no blocker; 1 major, 5 minors** — [reserve-review-20261204/report.md](research/reserve-review-20261204/report.md) (F1 units/estimator drift; F2 unmeasured overhead + tool-declaration blind spot; F3 keepRecent lower bound; F4 coarse blast radius; F5 summary window gap; F6 cancel-clamp interaction). Suite was 35/35 at review time.
- **F1 fixed (implemented, tested)**: threshold quantities crossing into Pi's compaction domain are converted by `COMPACT_ESTIMATE_RATIO = 4/3.5` (`budget_policy.py`); the launcher installs `reserveTokens = C − floor(threshold×3.5/4)`, so compaction fires no later than the intended clamp boundary. Plan JSON now reports both `compactAboveInputTokens` (planning/clamp units), `installedCompactAboveInputTokens` (compaction units) and the ratio. Verified in both denominators: new unit invariants plus a chars/3.5-vs-chars/4 boundary fixture in `test-budget-source.mjs` (no-usage transcript just below the installed threshold still clamps ≥ responseTarget) — the exact test class that would have caught F1. Behavior note: usage-dominated context unchanged; text-heavy context may compact slightly earlier (strictly more response room).
- **F5 fixed**: `cloud.summary_launch()` now validates `branchReserveTokens < min(contextWindow of modelIds)` and fails closed before credential access (test added).
- F2/F3/F4/F6/F7-F12: documented as deliberate trade-offs or notes in `BUDGET-POLICY.md` (unmeasured overhead ceiling + tool-declaration blind spot, keepRecent lower bound, MAX blast radius, cancel-clamp interaction); F4's non-narrowing is accepted fail-closed scope. No other code changed.
- Suite: **36 tests** (35 + new F5 materialization test), OK; fixture runner still 1,014 fake requests. No worker/T3 change, no network, no paid calls.

## Bounded hosted verification batch (user-approved, 8 probes)

- Direct endpoint probes only (`research/verification-20261204/`), key read via 1Password inside the run wrapper, never echoed/persisted; no launcher start, worker restart or T3 change.
- **DeepSeek MAX 393,216**: all three evidence-bound IDs now show HTTP 200 + SSE stream start (`deepseek-v4-pro:0813`, `deepseek-v4.1-flash:1017` newly; base Flash was already evidenced). Acceptance only — full 393,216 generation remains unmeasured.
- **GPT-OSS reasoning**: `reasoning_effort` low/medium/high accepted on `gpt-oss:20b`, high on `gpt-oss:120b`; message-level `reasoning` present and effort-dependent (39/223/258/183 chars on one 70-token prompt); reasoning folded into `completion_tokens` (22→62→72), no separate usage counter; baseline `think:false` still accepted and GPT-OSS still reasons (B4).
- **Generation at configured allowance**: flash at `max_tokens 131072` streamed 1,631 chunks / 6,008 chars in 9.5 s before an abort — sustained generation at a non-MAX allowance, no instant truncation. Aborted streams returned no usage; provider-side accounting of aborts stays unknown (Ergo anomaly unaffected). Small completions: 5 × (70 prompt + ≤72 completion) tokens.
- Claims updated: `budget_policy.py` MAX evidence string, BUDGET-POLICY.md §MAX, REASONING-POLICY.md hosted-lines, OUTPUT-LIMITS.md new "Generation evidence", register below. Suite re-run: 35/35 PASS offline. Evidence remains implementation-scoped: no catalog/defaults change, no full-length generation, no reasoning/quality benchmarks. Remaining gaps: long-context retrieval/quality, 120b baseline control, restored-session replay, T3 adoption.

## Bounded summary launch integration, `--cloud-summary`

- Integrated the staged summary-policy extension into the launcher (`cloud.py`): explicit `--cloud-summary on` (8,192/request) or `--cloud-summary N` (1..8,192) materializes a policy-mirroring `summary-policy.json` into the per-launch private agent dir, sets `PI_CLOUD_SUMMARY_POLICY` there, and registers `local/cloud/summary-policy/extension.ts` via the proven bundled-CLI path from `summary-policy/test-rpc.mjs` (`--no-extensions` followed by the trusted `--extension`, both launcher-controlled; ambient/user `--extension` remains restricted to the T3 bridge). Without the flag, no env var, no extension, bytes-identical launch behavior.
- `budget_policy.extract_launch` (`--cloud-summary off|on|N`), `budget_policy.summary_policy` (mirroring `handler.ts` `parsePolicy`: version, hosted ids, ≤8,192 tokens, timeout 120,000 ms, `branchReserveTokens = max(N, 16,384)`), and `cloud.summary_launch` (materialization; fails closed before credential access if the extension is missing). `extract_profile` stays a compatibility 2-tuple view. Ambient `PI_CLOUD_SUMMARY_POLICY` is rejected by `clean_environment` (launcher-owned file only); the `summary` task profile remains planner-only.
- Full suite PASS: **35 offline tests**; inherited suites unchanged. New: summary option extraction/value-safety/single-use, policy mirror bounds (incl. `:cloud`/non-hosted/`True`/float rejections), launcher materialization and ambient-env rejection.
- Extension suites independently rerun PASS in the parent: pinned source **18 fake requests**, installed dist **18 fake requests**, real bundled-CLI RPC end-to-end **1 fake request, persisted `summaryPolicy: 1`, ordinary `max_tokens` 393,216 unchanged**. The bundled-CLI load path, hook persistence and `fromHook` marker are covered there; T3 activation of this opt-in remains a deliberate later step.
- Pre-integration fix in `test_cloud.py`: the fetch-guard test now scrubs inherited `NODE_OPTIONS` so a launcher-style preload cannot displace its own stub via the module-map cache, and additionally proves offline-safely that a launcher-style `--import` preload does guard a child at startup (reject semantics only). Observed failure mode: in this T3 thread's shell the launcher-set `NODE_OPTIONS=--import=fetch-guard.mjs` is inherited, the guard was preloaded at node startup, the test's stub displaced it, and re-importing the guard module was a cache hit — every reject case silently passed. Suite now passes with and without the inherited preload (32/32 pre-fix +3). No real network was reached in any run; the worker's related bundled-CLI incident (stub displacement → 3 dummy-key 401s, no credentials) is handled in summary-policy's own RPC harness.

## Opt-in GPT-OSS reasoning

- Added `reasoning_policy.py`, `test_reasoning_policy.py`, `test-reasoning-source.mjs` and [REASONING-POLICY.md](REASONING-POLICY.md); integrated optional reasoning metadata/settings/report generation into cloud.py. Budget option parsing now preserves the reasoning option value. README and budget docs describe the independent controls.
- `--cloud-reasoning low|medium|high` requires exact GPT-OSS 20b/120b startup selection and both eligible catalog entries. Missing/invalid/repeated effort, ineligible/unavailable models and conflicting `--thinking` fail before credential lookup. No new defaults, environment activation, catalog changes or arbitrary sampling fields.
- Only those two opted-in entries enable reasoning/OpenAI effort and expose Low/Medium/High; conflicting `think:false` is removed there. Other model entries are unchanged and hosted controls remain unknown. Private per-model settings select the deliberate effort; report fields separate requested/fresh expectation from unobserved effective state. Restored state may override/clamp; `get_state` is authoritative.
- Full local suite PASS: **32 tests**. New source/schema fixture validates 16 generated model/settings combinations and **560 fake requests**, exact effort, absence of competing fields, response clamp, synthetic completion accounting, settings resolution and captured shipped T3 descriptors. Inherited budget fixture still passes its **1,014 fake requests**.
- **12 fresh disposable built Pi RPC processes PASS**, all four output profiles × three efforts, alternating the two GPT-OSS startup IDs. Checked full hosted inventory/direct endpoint, exact eligible metadata, requested=effective fresh state, both model switches, all seven Pi levels (unsupported levels clamp), ineligible GLM switch to Off and switch-back to chosen effort. Four inherited budget RPC processes also pass. All use scrubbed environments, temporary homes and explicit CI stub keys; no credential lookup or inference commands.
- Root `PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check` PASS (exit 0): 2,874 files checked, no fixes; pinned/runtime dependencies, imports, entry graphs, install lock, TypeScript and browser smoke checks passed. Existing npm min-release-age/min-release-age-exclude config warnings remain; no upstream/config/dependency changes were made to suppress them.
- Saved research artifacts were read only; the new fixture does not run research scripts that rewrite evidence. No T3 settings registration/refresh/reload/restart, active snapshots/process changes, actual credential access, paid inference, dependency/upstream changes, commit/push/PR or ORCHESTRATION.md edit.
- Remaining gaps: hosted effort acceptance/semantics on both exact IDs, actual completion/billing accounting, answer quality/latency, saved-session replay and live T3 UI adoption. No separate reasoning cap or answer-budget guarantee. Parent activation must choose model+effort deliberately at an idle boundary and verify a demonstrably new process and its effective state; a new thread alone may reuse an old worker.

## Opt-in budget profiles

- Added `budget_policy.py`, `test_budget_policy.py`, `test-budget-source.mjs`, and [BUDGET-POLICY.md](BUDGET-POLICY.md); updated launcher generation in cloud.py and optional profile verification in check-rpc.py.
- Defaults and catalog are unchanged. Explicit fresh-process coding/long/MAX profiles separate task allowance from served-capacity evidence. MAX raises only the three documented, config-bound DeepSeek candidates; no experimental model-envelope increases are applied.
- Supported private Pi `compaction.modelOverrides` carry reserve/retention choices. Exact clamp/fallback, prospective tool growth and retained input/runway determine the reserve. Impossible planner targets fail clearly.
- Separate built-in summary output enforcement remains staged. The summary plan is explicit and cannot launch a worker; no text heuristic or summary-specific cap is claimed. Built-in summaries share the selected process allowance.
- 27 offline tests PASS: the inherited 17 policy tests plus 10 new policy/source/RPC tests. The new source test captures 1,014 fake requests across all 26 models/four profiles, including occupancies, fallback boundaries, source summary calls and request-budget parity. Source settings/compaction checks validate per-model overrides and exact trigger thresholds.
- Four fresh disposable built Pi RPC processes PASS with scrubbed environments, temporary homes and CI stub credentials: all profile inventories/contexts/budgets, unchanged default/direct endpoint, hosted switching and rejection. No real credentials, 1Password access or hosted inference. Only the test's own disposable processes were stopped.
- `PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check` PASS; 2,874 files checked, no fixes. Existing npm min-release-age/min-release-age-exclude warnings remain.
- No active temporary configuration, T3 registration/settings/reload/restart, active model/default change, credential read, paid probe, upstream/dependency edit, commit, push or PR. Existing workers do not adopt this implementation automatically; a new thread is not proof of process replacement.
- CONTEXT-LIMITS.md now labels the historical 8,192 output checkpoint and links to the current baseline/profile documentation.
- Limits: source fake transport and built RPC metadata were checked separately, without rebuilding upstream. Real tokenizer error, large summaries/tool growth, long generation, high reasoning and active T3 adoption remain unverified.

Reproduce without inference or credential access:

```sh
python3 -m unittest discover -s local/cloud -p 'test_*.py' -v
PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check
PATH=/opt/homebrew/bin:$PATH node local/cloud/replay-tests/test-replay.mjs  # 207 offline replay checks, ~12 s
```

## Output budget update

- All 26 served output ceilings discovered through numeric HTTP 400 validation from the direct Ollama Cloud completion endpoint. Sanitized metadata in `output-limits.json`; details in [OUTPUT-LIMITS.md](OUTPUT-LIMITS.md).
- All 26 configured budgets accepted with HTTP 200 in separate short streaming requests, immediately closed. This validates allowed request budgets, not full-length generation.
- Configured 65,536 for nemotron-3-ultra/super; 131,072 for the other 24. Pi's existing remaining-context adjustment remains active.
- 17 offline tests PASS; separate real Pi RPC PASS for all exact context limits and configured output budgets, default, endpoint, hosted switching and rejection.
- `npm run check` PASS with supported Homebrew Node, no fixes applied. Existing npm warnings for `min-release-age` / `min-release-age-exclude` remain.
- Refresh preserves budgets for unchanged model/config identities; new or changed registry configs revert to conservative 8,192 until separately verified, without inference during refresh.
- Backups: `backups/output-limits-20261204/`. Applied to future processes only; no T3 registration/reload/restart or existing worker/model changes.

## Context metadata update

All 26 models now use exact `context_length` integers from live Ollama cloud registry configs, with immutable source URLs in `catalog.json`. Refresh fetches and validates these values before atomically replacing the catalog. See [CONTEXT-LIMITS.md](CONTEXT-LIMITS.md) for the full old/new/source table and process-reload limits.

- 15 offline tests PASS, including per-model propagation, invalid metadata rejection, metadata credential exclusion, and unchanged catalog on refresh failure.
- Separate real Pi RPC check PASS: all 26 exact contexts and the unchanged 8,192 output cap, direct cloud endpoint, default, switching and rejection. No inference requests in these checks.
- `npm run check` PASS with supported Homebrew Node v25.2.1; no fixes applied. Initial Node v20.19.4 run failed on `node:sqlite` detection. Existing npm `min-release-age` / `min-release-age-exclude` warnings remain.
- Applied only to future Pi processes. No provider registration, reload, restart, existing thread model change, or StudioPilot edit. Existing processes keep their private startup config.
- Backups of all six edited files: `backups/context-limits-20261204/`. No upstream tracked changes, commit or push.

## Original setup validation

- Official direct API endpoint and current hosted catalog verified. Snapshot contains 26 models advertising tools + completion. Default: `deepseek-v4.1-flash`.
- 1Password credential resolution: PASS. Key obtained from 1Password; no secure-input request needed and no key stored in project or T3 config.
- Direct authenticated cloud smoke: PASS — completion requesting echo tool, correct echo arguments, result replay, final `PI_CLOUD_OK`. Two short requests; account cloud entitlement proved for the default.
- Real Pi smoke: PASS — `deepseek-v4.1-flash` used the read tool on a temporary marker, then returned `PI_CLOUD_READ_OK`, in two inference turns. A prior manual probe ran before its fixture existed, correctly returned ENOENT, and was replaced by the self-contained fixture check.
- `local/pi-cloud --list-models`: PASS — exactly the 26 `ollama-cloud` models, no local/other provider inventory.
- Real RPC inventory and switching: PASS — all 26 hosted IDs and exact `https://ollama.com/v1` base URL; policy default active at startup; switched to `nemotron-3-ultra` without inference. Local, other-provider, and `:cloud` alias selections rejected; active model preserved after rejection.
- Offline regression tests: 12 PASS. Cover endpoint rejection, hosted IDs/tool capabilities, CLI config/provider/model override rejection, hosted switching, RPC rejection, environment isolation, 1Password-first resolution and alternate field, CI/env fallback, credential timeout/error safety, single-request/no-fallback HTTP errors, atomic default changes, T3 provider/backup preservation, and fetch guard host/model checks with a stub transport.
- T3 live catalog: PASS — instance `pi-ollama-cloud`, display `Pi · Ollama Cloud`; `canRunChildTask: true`, `canRunCrossProviderChildTask: true`, `constraints: []`. Named IDs discovered in `ollama-cloud/<hosted-id>` form. The `default` picker entry is also present. Original generic `pi` instance remains unauthenticated, as expected.
- T3 schema: verified from shipped 0.1.10 provider definitions and RPC discovery code. Supported fields used: `binaryPath`, `customModels` with `{slug,name}` entries. Dedicated instance was loaded live. No database changes.
- Project actions: all four existing actions preserved; added cloud terminal, refresh, models/default listing, RPC check, and Pi inference/tool check (nine total).
- `npm run check`: exit 0. Biome checked 2,874 files with no fixes; dependency, import, entry graph, install-lock, TypeScript, and browser-smoke checks passed. Existing npm warns that `min-release-age` / `min-release-age-exclude` are unknown to the selected npm; upstream configuration was preserved.
- No tracked upstream changes, dependency changes, commits, pushes, or PRs. Local additions remain uncommitted.

Native T3 worker: PASS. Parent delegated a read-only task through instance `pi-ollama-cloud`; T3 recorded executedModel `ollama-cloud/deepseek-v4.1-flash` and completion `CLOUD_WORKER_OK`. The worker read this project's cloud README by absolute path from the orchestration scratch workspace. Cross-provider delegation and cloud response are verified; launching from the registered project itself was not separately tested. Other listed cloud models have catalog + selection validation, not live inference validation.
