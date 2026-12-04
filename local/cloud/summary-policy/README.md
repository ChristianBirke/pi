# Summary policy extension (compaction + branch summaries)

Opt-in, launcher-only Pi extension that gives explicitly classified summary requests a
bounded allowance while leaving ordinary turns completely untouched. It closes the gap
documented in [`BUDGET-POLICY.md`](../BUDGET-POLICY.md) §"Summary isolation": pinned Pi
still has no separate summary output setting, so all built-in summaries share the
selected process model allowance. This extension replaces those built-in summary
generations — per operation, not per process — using the supported hook + export surface
of Pi 1.8.0 (commit 867444aa), with no upstream patches.

- **Explicit classification only.** Requests are classified by Pi's extension events
  `session_before_compact` (manual / threshold / overflow) and `session_before_tree`
  (`userWantsSummary`). There is no user-text, prompt, UUID, stack-trace or
  `cacheRetention` heuristic. A normal turn whose text says "summarize" is a normal turn
  (verified by test).
- **Bounded, not lowered.** The active hosted model keeps its full contextWindow and
  normal maxTokens (393216 in the validation fixture). Only the summary sub-operation is
  capped: `max_tokens = min(model.maxTokens, policy.maxTokens)` on a cloned model object
  plus a hard wire-level cap in the stream options. Ordinary requests are never routed
  through the extension. **Per-request cap, not exact billing:** each summary request is
  capped, but totals and provider-side token accounting are not guaranteed (the known
  Ergo billing anomaly applies); a split-turn compaction performs up to 2 capped requests.
- **Summary-only, direct hosted endpoint.** Summary traffic is pinned to the same
  `https://ollama.com/v1/chat/completions` allowlist endpoint and the same hosted models;
  no separate external provider is exposed and no provider/auth state is created, loaded,
  or reloaded. Runtime credentials are touched only inside `ctx.modelRegistry.streamSimple`
  at the moment an authorized summary request actually runs; the extension never reads
  env keys itself.

## Files

| File | Role |
|------|------|
| `extension.ts` | Trusted entry: reads `PI_CLOUD_SUMMARY_POLICY`, wires hooks. |
| `handler.ts` | Classification, policy parsing, bounded stream plumbing, hook handlers. |
| `test-source.mjs` / `test-built.mjs` | Hook-contract suite against src and installed dist. |
| `test-suite.mjs` | Shared offline hook/behavior assertions (fake transport, no network). |
| `test-rpc.mjs` | End-to-end run of the real bundled CLI (`dist/bundle/cli.js`) with this extension. |
| `rpc-fake-fetch.mjs` | Disposable RPC preload: fake SSE transport + socket-level network block. |
| `VALIDATION.md` | What was tested (source vs built vs bundled), commands, results, limitations. |

## Hook handlers

**`session_before_compact`** — validates the active model against the policy
(provider `ollama-cloud`, api `openai-completions`, exact hosted baseUrl, id in
`modelIds`, `branchReserveTokens < contextWindow`); otherwise cancels with **no request**.
On success it runs the pinned upstream `compact()` with:

- the hook's own `preparation` (fileOps from prior policy-marked compaction entries are
  folded in via the versioned `details` marker, preserving upstream file-list semantics),
- the hook's `customInstructions`, `signal`, current `thinkingLevel`,
- a bounded `streamFn` (see below), and retry disabled
  (`{ enabled: false, maxRetries: 0, baseDelayMs: 0 }`).

Returns `{ compaction: { ...result, details: { ...details, summaryPolicy: 1 } } }` so the
persisted entry keeps upstream cutpoints, file lists, and usage, marked as policy-produced.

**`session_before_tree`** — passes through (returns `undefined`) unless
`userWantsSummary` and entries exist. Runs the pinned upstream `generateBranchSummary()`
with the preparation's `customInstructions`/`replaceInstructions` semantics unchanged
(no prompt fork), `reserveTokens = policy.branchReserveTokens`, bounded `streamFn`,
retry disabled. Validates the result (`aborted`/`error`/empty summary all fail) and
returns `{ summary: { summary, usage, details: { readFiles, modifiedFiles, summaryPolicy: 1 } } }`.

## Bounded streamFn (the enforcement core)

Every summary request goes through one stream function that:

1. **Counts calls** — throws `"Summary request budget exhausted"` on a 3rd call. Upstream
   `compact()` legitimately streams per request; a split-turn operation makes 2 calls,
   so the whole-operation output budget is `2 × policy.maxTokens`, never unbounded.
   A retry attempt counts as a call and is rejected; upstream retry is additionally
   disabled.
2. **Caps options** — `maxTokens: boundedModel.maxTokens`, `maxRetries: 0`,
   `timeoutMs = policy.timeoutMs`, and the composite abort signal.
3. **Guards the transport** — the injected fetch rejects anything that is not exactly
   `https://ollama.com/v1/chat/completions` (no redirects, no query/hash), re-checks the
   allowlisted model id in the JSON wire body, and calls the process's existing
   `globalThis.fetch` (i.e. the launcher's `fetch-guard` chain, when installed).
4. **Rejects incomplete generations** — requires `stopReason === 'stop'`, no toolCall
   blocks, and non-empty text; anything else cancels the operation.

Abort/timeout: parent signal, an operation-scoped `AbortController`, and
`policy.timeoutMs` are combined; abort anywhere fails closed (below), never silently
falls through to the built-in unbounded summarizer (hook `cancel` → Pi throws
"Compaction cancelled" / returns `{cancelled: true}` before any default fallback runs).

## Fail-closed behavior

Any failure — no policy file, invalid policy (JSON rejected at load with hooks still
installed), model gate rejection, budget/timeouts, transport/abort/incomplete, upstream
error — returns `{ cancel: true }` and shows one fixed diagnostic
(`Bounded summary cancelled; history retained. ...`). Transport error text is deliberately
not surfaced (it can embed credentials). Cancelled = history/entries retained; no
unbounded built-in summary substitution.

## Supported settings

Launcher-owned policy JSON at `PI_CLOUD_SUMMARY_POLICY` (validated by `parsePolicy`, all
fields required):

```json
{ "version": 1,
  "modelIds": ["deepseek-v4.1-flash"],
  "maxTokens": 8192,
  "timeoutMs": 20000,
  "branchReserveTokens": 16384 }
```

- `modelIds`: subset of the hosted guard's allowlist (`PI_CLOUD_POLICY` models); pattern
  `[a-z0-9][a-z0-9._:-]*`; `:cloud` gateway aliases are rejected.
- `maxTokens`: 1–8192 tokens per summary request (matches the staged summary plan ceiling).
- `timeoutMs`: 1–120000 ms wall-clock bound per hook operation.
- `branchReserveTokens`: input reserve for branch summaries, `>= maxTokens`, and must be
  `< contextWindow` of the selected model.
- Absent file or invalid content ⇒ hooks stay installed but always cancel (opt-in).

## Proposed launcher integration (parent applies; this repo does not change launcher/guard)

The launcher already materializes `policy.json` into a per-agent dir and points
`PI_CLOUD_POLICY` at it (`cloud.py`). Minimal, restriction-preserving steps:

1. **Materialize the summary policy** next to it, e.g.
   `<agent-dir>/summary-policy.json`, from the existing `summary` planner plan
   (`cloud.py plan-budget --profile summary --response-target N`): `maxTokens = N`
   (≤ 8192), `branchReserveTokens = max(N, 16384)` (the planner's overhead reserve),
   `modelIds` restricted to the models served by that guard file. Validate with this
   module's `parsePolicy` before writing.
2. **Set the env var** in the same scrubbed env where `PI_CLOUD_POLICY` is set
   (`cloud.py` agent-env construction + `clean_environment`): add
   `PI_CLOUD_SUMMARY_POLICY: str(agent / 'summary-policy.json')` to the fixed allowlist
   (name starts with PI_, launcher-set, not ambient).
3. **Register the extension for launcher launches only** in `pi_settings()` via the
   existing `settings['extensions']` list of the launcher-materialized agent settings
   (path: this directory's `extension.ts`, resolved from the repo root at materialization
   time, e.g. `<repo>/local/cloud/summary-policy/extension.ts`). This does not weaken the
   restriction on arbitrary extensions: the global/user extension policy stays untouched,
   the path is launcher-written for launcher runs only, and the CLI allowlist
   (`launch_args`) is unchanged. Alternative: an allowlisted, path-pinned `--extension`
   value mirroring the existing `T3_PI_MCP_EXTENSION_PATH` bridge pattern.
4. **Verify in RPC** before rollout: extend `check-rpc.py`-style offline checks with a
   `compact` command against a stub-credentialed disposable process and assert the
   persisted `compaction.details.summaryPolicy === 1` and that post-hook model
   `maxTokens` is unchanged. `test-rpc.mjs` in this directory is a working template.

Without steps 1–3 nothing changes: no env var ⇒ always-cancel hooks ⇒ hook handlers
simply won't be installed because the extension isn't registered.

## Safety decisions

- Upstream algorithms/prompts reused; no prompt fork, no invented summary strings.
- No separate summary provider; rejections of non-hosted providers/urls/models happen
  before any request (tested for other provider, non-hosted baseUrl, unlisted id).
- Existing in-process registry is consulted only at actual summary time
  (`ctx.modelRegistry.streamSimple`); no credential lookup/inference by the extension.
- Registry's live model is never mutated (clone only); `get_state` maxTokens preserved.
- No commits/push/PR, no register/restart, no temp files at runtime, no edits outside
  this directory. Tests use dummy keys against a fake transport and are network-denied
  at socket level.

## Known limitations

- Per-request budget ≠ exact billed tokens; output/total accounting stays
  provider-dependent (Ergo anomaly). No guarantee summaries always fit; truncation is
  rejected (`length` stop ⇒ cancel), which is intentionally fail-closed but can cancel
  large manual compactions — raise `maxTokens`/planner target if that occurs.
- Under overflow recovery, a cancelled compaction means Pi surfaces a failure instead of
  silently spending an unlimited summary; history is retained. This is the intended
  trade-off, not an upstream behavior change.
- Profiles without this extension (legacy/coding/long/max as launched today) keep the
  documented shared-allowance behavior of built-in summaries.
- Extension import surface (`@earendil-works/pi-coding-agent` aliases) verified against
  installed Pi 1.8.0 dist; future upstream changes to hook/event shapes require re-running
  these tests.
