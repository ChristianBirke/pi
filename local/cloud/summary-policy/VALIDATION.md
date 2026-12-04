# Summary policy extension — validation

Environment: Node v25.2.1, the user's Pi source checkout at the repo root, pinned Pi
`1.8.0` (commit 867444aa) and its **installed** `packages/coding-agent/dist/index.js` /
`dist/bundle/cli.js` (untouched; no rebuild was performed). No credentials, no inference,
no real network: the test transports are fake SSE generators and the RPC harness blocks
socket connections outright (`Socket.prototype.connect` throws).

## Commands (from this directory)

```bash
node test-source.mjs   # pinned src algorithms  (compaction.ts + branch-summarization.ts + openai-completions.ts)
node test-built.mjs    # installed dist exports (dist/index.js + dist/api/openai-completions.js)
node test-rpc.mjs      # real bundled CLI end-to-end (dist/bundle/cli.js, --mode rpc, --offline)
```

## Results (2026-12-04, this machine)

| Suite | Target | Result |
|-------|--------|--------|
| `source` | pinned `pkg/coding-agent/src` + `pkg/ai/src` algorithms | **PASS** — 18 fake HTTP requests |
| `built` | installed `dist/index.js` + `dist/api/openai-completions.js` | **PASS** — 18 fake HTTP requests |
| `bundled RPC` | `dist/bundle/cli.js` runtime + extension loader aliases | **PASS** — 1 fake HTTP request, hook summary persisted, normal maxTokens 393216 |

The two algorithm suites assert the same contract against both source and built copies so
a dist/source drift (e.g. pin upgrade) is caught without any rebuild. The RPC suite
additionally proves the **runtime loading path**: the extension file loads through the
bundled CLI's extension-runner aliases (no bundling step for the extension itself), the
hook fires on a real `compact` command, and the result persists to the session file.

## What is asserted

**Classification and isolation**
- Hooks fire only for `session_before_compact` (reasons: manual / threshold / overflow)
  and explicit branch summaries (`userWantsSummary && entries`); non-summary tree events
  pass through untouched.
- Ordinary requests — including one whose text contains "summarize" — keep the original
  model `max_tokens` (393216 in the fixture); only summary-hook requests are capped at 8192.
- The registry's live model object is never mutated; post-compact `get_state` still
  reports `maxTokens: 393216` (asserted over RPC).

**Model / endpoint gates (fail-closed, zero requests)**
- Rejected before any transport call: other provider, non-hosted baseUrl
  (`http://localhost:11434/v1`), unlisted model id, missing/invalid policy.
- Summary fetch rejects any URL except exactly `https://ollama.com/v1/chat/completions`
  (redirects rejected) and any wire body whose `model` differs from the active allowlisted id.

**Bounds**
- Every summary wire body carries `max_tokens ≤ 8192` (policy cap); split-turn compaction
  performs exactly 2 capped requests (`Σ max_tokens = 2–2 × 8192` in the fixture; the
  assertion is exact: 16384 after the first split-turn request pair with the second
  request at 8192 — the RPC path used 1 request / 8192 for a non-split summary).
- A 3rd stream call (retry or repeated invocation) is rejected; upstream retry disabled
  (`maxRetries: 0` asserted in the registry stub).
- `timeoutMs` (25 ms in the timing test) aborts the whole operation; parent-signal abort
  (10 ms in the test) cancels without any request being recorded for it.

**Fidelity to upstream algorithms**
- Compaction: upstream `firstKeptEntryId`, `tokensBefore`, merge of split-turn history,
  `usage` retained. File lists: current `fileOps.read/written` plus read/edited sets from
  prior policy-marked entries (`summaryPolicy: 1` marker only; unknown/foreign details are
  ignored — versioned trust boundary).
- Branch summary: preparation `customInstructions` reaches the prompt (`replaceInstructions`
  honored by upstream), label applied by Pi's caller (upstream contract), result `usage`
  and upstream-computed `readFiles`/`modifiedFiles` flow into the persisted `details`;
  original entries (incl. `fromHook`) are not mutated.
- Incomplete generations rejected with zero fallback: `length` stop, tool-call response,
  empty text, transport throw — all cancel after exactly **1** request (no HTTP retry, no
  built-in unbounded summary fallback; verified against Pi source: hook cancel →
  "Compaction cancelled" / `{cancelled: true}` before `_runDefaultCompaction` /
  `generateBranchSummary` would run).

**Bundled RPC specifics**
- 3 ordinary prompt turns (each `max_tokens 393216`), then a real `compact` RPC command:
  persisted `compaction` entry has `fromHook: true`, `details.summaryPolicy: 1`, a string
  `firstKeptEntryId`, and its single HTTP request used `max_tokens: 8192`.
- Stderr contains no extension-load failure.

## Not claimed / known anomalies

- No claim that summaries always fit: a capped request can still hit `length` and is then
  cancelled (fail-closed), and `maxTokens ≤ 8192` is a request-level cap, not a guarantee
  of fit or exact billing (the known Ergo billing anomaly is unaffected).
- No claim of exact per-request/totals token accounting; provider-side usage is surfaced
  as-is into hook results.
- The policy fixture values (contextWindow 1048576 / maxTokens 393216 for
  `deepseek-v4.1-flash`) are test fixtures; production values come from the launcher's
  catalog and the planner (`cloud.py plan-budget --profile summary`).
- The RPC harness's per-read `globalThis.fetch` facade and socket block are test-only
  measures (documented in `rpc-fake-fetch.mjs`); they are required because the bundled
  CLI's `configureHttpDispatcher` overwrites `globalThis.fetch` at startup when it sees an
  identity match. Production launcher runs use the real `fetch-guard` chain and are not
  affected by these test hooks.
