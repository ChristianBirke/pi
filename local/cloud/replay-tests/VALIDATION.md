# Validation — saved-session replay (offline)

Evidence for the claim that the cloud reasoning controls and budget profiles behave as documented
**when Pi restores a saved session**, observed end-to-end through the real bundled CLI.

## Environment

| Item | Value |
|------|-------|
| Repository | `<REPO>` |
| Branch / commit | `local/pi-1.8.0` / `867444aa64f64a5dd69efe74a620530fa5fd37ea` |
| Pi build | `packages/coding-agent/dist/bundle/cli.js` (`pi --version` → `1.8.0`) |
| Node | `/opt/homebrew/bin/node` v25.2.1 |
| Python (materializer) | `/opt/homebrew/bin/python3.12` 3.12.11 |
| Catalog at run time | `local/cloud/catalog.json` sha256 `acf90a42212abfab…` (26 models, default `deepseek-v4.1-flash`) |
| Credentials | none. Stub `PI_OLLAMA_CLOUD_KEY=offline-stub`, `auth.json {}` |
| Network | none. All sockets/DNS/TLS/fetch attempts throw (see A0) |

The working tree was being edited concurrently by a sibling change to `budget_policy.py` (the
text-scale/usage-scale `COMPACT_ESTIMATE_RATIO` fix) while this suite was written. Every assertion
derives its expectation from the **materialized** settings/plans of the run in progress, so the suite
is insensitive to those numbers changing; re-run it after any such change.

## Commands

```sh
cd <REPO>/local/cloud/replay-tests
/opt/homebrew/bin/node test-replay.mjs

# the pre-existing offline python suite must stay green
cd <REPO>/local/cloud
/opt/homebrew/bin/python3.12 -m unittest test_cloud test_budget_policy test_reasoning_policy
# Ran 36 tests … OK   (35 before the concurrent sibling change added one)
```

`test-replay.mjs` exit code 0 = every check passed. Runtime ≈ 12 s, 27 disposable CLI processes
(plus one transport canary process).

## How a saved session carries thinking state (pinned source)

Pi 1.8.0 persists the live thinking level only as an append-only transcript entry, not as session
metadata:

* `packages/coding-agent/src/core/session-manager.ts:69-72` — `ThinkingLevelChangeEntry {type:
  "thinking_level_change", thinkingLevel: string}`, a normal `SessionEntryBase` with `id`/`parentId`.
* `session-manager.ts:418-432` (`getSessionContextSettings`) — walks the branch path and starts at
  `"off"`; the last `thinking_level_change` wins.
* `core/sdk.ts:210-212, 250-282` — `hasExistingSession` requires projected messages > 0;
  `hasThinkingEntry` requires an entry on the branch. Restore uses the saved raw level when a
  thinking entry exists, otherwise `getDefaultThinkingLevel() ?? DEFAULT_THINKING_LEVEL`
  (`core/defaults.ts:3` → `"medium"`). The result is then clamped by
  `clampThinkingLevel(model, level)`.
* `packages/ai/src/models.ts:1316-1348` — `getSupportedThinkingLevels` drops every level mapped to
  `null` (and, for `xhigh`/`max`, every level that is not mapped at all), so with the launcher's
  `thinkingLevelMap {off:null, minimal:null, low:low, medium:medium, high:high, xhigh:null, max:null}`
  the supported set is exactly `["low","medium","high"]` and the clamp walks **up** from Off/Minimal
  to Low and **down** from Xhigh/Max to High.
* `core/agent-session.ts:2833-2860` — `setThinkingLevel` clamps, persists the *effective* level and
  emits the change; `agent-session.ts:711-727` re-records the effective level only when the branch
  implies a different one.

The restored **model** is different: `sdk.ts:223-231` restores the session's model only when
`options.model` is absent, and `main.ts:517-539` sets `options.model` from `--model`. Because
`cloud.launch_args()` always injects `--provider/--model`, a replayed session runs on the
launcher-selected model (asserted as A6-model-precedence).

## Fixtures

Built by `fixtures.mjs` into the temp workspace (never committed; the long variant is ~240 KB).

| Variant | Shape | Used by |
|---------|-------|---------|
| `thinking-<model>-<level>` | `session(version 3)` → `model_change` → user → assistant → `thinking_level_change <level>`; one per level ∈ {off, minimal, low, medium, high, xhigh, max} for both GPT-OSS IDs, plus `high` for `deepseek-v4.1-flash` | A1, A2, A3, A5, A6 |
| `plain-<model>` | same minus the `thinking_level_change` entry | A5, A7 |
| `long-<model>` | 6 user/assistant pairs, 20 000 chars each (≈60 000 text tokens) and a final assistant `usage.input = 60000`, so Pi's usage-preferred estimate and the per-message text estimate agree | A4 |

The assistant messages carry `provider/model/api/stopReason/usage` exactly as a real transcript does.
The `long` fixture is intentionally longer than `contextWindow - reserveTokens` for the `long` profile
and shorter for `coding`/`legacy` under the pinned `gpt-oss:20b` window (131 072).

## Materialization fidelity

`materialize.py <agent-dir> -- <launcher args>` calls the launcher modules directly:

1. `cloud.read_policy()` → validated catalog;
2. `budget_policy.extract_launch()` then `reasoning_policy.extract()` → same option split as `launch()`;
3. `cloud.launch_args()` → the CLI argument vector (asserted: A2a-args);
4. `reasoning_policy.report(policy, level, arguments[3])` → `reasoning-plan.json` payload;
5. `budget_policy.launch_plans(policy, profile)` → `budget-plan.json` payload;
6. `cloud.atomic_json()` of `models.json`, `auth.json`, `settings.json`, `policy.json` (+ plan files)
   — the same writer and the same files `launch()` produces (asserted: A2a-files, A4-coding-files).

The CLI is then started as `node <dist/bundle/cli.js …arguments>` with `PI_CODING_AGENT_DIR` pointing
at that directory (exactly how `local/pi` + `cloud.launch()` run it), not with `--agent-dir`.

### Divergences from `cloud.launch()` (all deliberate, all test-only)

| Launcher | Replay harness | Why |
|----------|----------------|-----|
| `resolve_key()` (1Password / env) | literal `offline-stub` key, `auth.json {}` | no credential access, no spend |
| `NODE_OPTIONS=--import=<fetch-guard.mjs>` | `NODE_OPTIONS=--import=<rpc-offline.mjs> --import=<fetch-guard.mjs>` | the fake transport must be the innermost layer the guard wraps; the guard itself is the same file, loaded the same way. Ordering is required because `NODE_OPTIONS` preloads run before `argv --import`, which is why this is not done on the command line (same technique as `summary-policy/test-rpc.mjs`) |
| real `HOME`, `~/.local/state/pi-ollama-cloud/sessions` | throwaway `HOME` and `PI_CODING_AGENT_SESSION_DIR` inside a `mkdtemp` | isolation; nothing outside the temp workspace is written |
| ambient environment minus `clean_environment()` allowlist | the same `clean_environment()` output, with `T3_*` removed before it runs and `REPLAY_CAPTURE` added | a stale T3 bridge URL must not influence the run; the capture file is the only test hook |
| `--cloud-summary` → staged extension | rejected by the materializer | out of scope for replay |
| interactive vs piped stdio forwarding and `check_rpc()` gate | direct RPC to the CLI child | this suite tests Pi; `check-rpc.py` covers the launcher gate |
| `local/pi` wrapper (`runtime.sh`) | `node dist/bundle/cli.js` | identical command; the wrapper only resolves `$pi_node`/`$pi_cli` |

## Observation points (what the supported RPC surface exposes)

| Claim | Observation used |
|-------|------------------|
| Effective thinking level | `get_state.thinkingLevel` (`modes/rpc/rpc-mode.ts:466-481`) |
| Available levels | `get_available_thinking_levels` → `agent-session.ts:2879-2882` |
| Model metadata | `get_state.model` (`reasoning`, `thinkingLevelMap`, `samplingParams`, `maxTokens`) |
| Emitted effort | request body captured by the fake transport (`reasoning_effort`, `think`, `max_tokens`) |
| Restored transcript | the session JSONL after the run (append-only history is not rewritten) |
| Compaction threshold | behavioural: Pi's pre-request check (`agent-session.ts:854-869`, `shouldCompact` in `compaction/compaction.ts:267-270`) fires only above `contextWindow - reserveTokens`, yielding `compaction_start`/`compaction_end` events and a persisted `compaction` entry with `tokensBefore`/`firstKeptEntryId` |
| Context accounting | `get_session_stats.contextUsage` (`agent-session.ts:4460+`) |

## Results (run of 2026-12-04, `test-replay.mjs`)

```
207/207 checks passed; 0 failure(s)
```

| Group | Assertion | Passed |
|-------|-----------|--------|
| A0 | transport blocks every socket/DNS/TLS/fetch path | 4/4 |
| A1 | startup restore + documented clamp, both GPT-OSS IDs, seven saved levels | 98/98 |
| A2 | `get_state` reports the effective restored level, not the requested one | 16/16 |
| A3 | no `--cloud-reasoning`: restored state does not enable unsupported controls | 16/16 |
| A4 | materialized budget reserve is the operative compaction threshold after restore | 34/34 |
| A5 | restored non-GPT-OSS session equals the fresh baseline | 20/20 |
| A6 | mid-session model switching and `switch_session` restore | 11/11 |
| A7 | a session without a saved thinking entry falls back to Pi's Medium default | 8/8 |

Key rows (verbatim from the run; the full 207-row table is printed by the runner):

| id | claim | expected | observed |
|----|-------|----------|----------|
| A0a | fake transport rejects a non-inference fetch | true | true |
| A0b | socket connect throws in the replay preload | true | true |
| A0c | `tls.connect` throws in the replay preload | true | true |
| A0d | `dns.lookup` throws in the replay preload | true | true |
| A1-gpt-oss:20b-off-level | saved `off` reports the clamped effective level | low | low |
| A1-gpt-oss:20b-minimal-level | saved `minimal` reports the clamped effective level | low | low |
| A1-gpt-oss:20b-medium-level | saved `medium` reports the clamped effective level | medium | medium |
| A1-gpt-oss:20b-xhigh-level | saved `xhigh` reports the clamped effective level | high | high |
| A1-gpt-oss:120b-max-level | saved `max` reports the clamped effective level | high | high |
| A2a-plan | launcher reported the requested level | high | high |
| A2a-state | restored Off wins over requested High and clamps to Low | low | low |
| A2a-body | the request carries the effective level, not the requested one | low | low |
| A2a-history | saved transcript still records the unsupported saved level | `["off"]` | `["off"]` |
| A2b-state | restored Max wins over requested Low and clamps to High | high | high |
| A2b-body | the request carries the effective level, not the requested one | high | high |
| A3-gpt-oss:20b-meta | baseline metadata keeps reasoning disabled | false | false |
| A3-gpt-oss:20b-think | baseline metadata keeps `samplingParams.think` | `{"think":false}` | `{"think":false}` |
| A3-gpt-oss:20b-restore | restored High clamps to Off without effort metadata | off | off |
| A3-gpt-oss:20b-body-effort | request carries no `reasoning_effort` | null | null |
| A4-legacy-no-plan | legacy materializes no compaction override | undefined | undefined |
| A4-legacy-threshold | reserve 16384 predicts auto-compaction=false | false | false |
| A4-coding-threshold | reserve 62976 predicts auto-compaction=false | false | false |
| A4-long-threshold | reserve 84900 predicts auto-compaction=true | true | true |
| A4-long-tokens | compaction recorded the restored context size | 60008 | 60008 |
| A4-long-kept | compaction kept a real saved entry | true | `user-4` |
| A4-long-summary | a summary request plus the ordinary request were sent | 2 | 2 |
| A4-split | the same 60008-token session compacts only under the long profile | `{"legacy":false,"coding":false,"long":true}` | same |
| A5-equal-plain | restored plain session equals the fresh baseline | full snapshot | identical |
| A5-equal-saved | restored saved-High session equals the fresh baseline | full snapshot | identical |
| A6-clamp | a hidden Xhigh clamps to High | high | high |
| A6-restore | the second saved session restores its clamped level | high | high |
| A6-model-precedence | CLI `--model` still wins over the saved `model_change` | gpt-oss:20b | gpt-oss:20b |
| A7-low-state | no saved thinking entry falls back to Pi default Medium | medium | medium |
| A7-high-state | no saved thinking entry falls back to Pi default Medium | medium | medium |

The three A4 reserves above are the ones the sibling F1 change produced at run time; earlier in the
same session they were `53248`/`78304`. Both runs split identically because the assertion compares the
threshold implied by the **materialized** override with the observed compaction, not a constant.

## Limits — claims the supported RPC surface cannot observe

1. **`compaction.reserveTokens` has no direct read-out.** `get_state` exposes no settings, and no RPC
   command returns the resolved compaction settings (`rpc-types.ts` command list). It is observed
   only behaviourally (A4): a restored 60 008-token session compacts under `long` and not under
   `legacy`/`coding`, which is exactly `contextTokens > contextWindow - reserveTokens`. Proving a
   *different* value would need either an extension that reports
   `settingsManager.getCompactionSettings(model)` or a session sized into the gap between two
   candidate reserves.
2. **`compaction.keepRecentTokens` cannot be discriminated.** Every profile writes `20000`, which is
   also Pi's built-in default (`settings-defaults.ts`), so the override is present in the materialized
   file (asserted) but has no distinguishable effect. The cut point is observable
   (`firstKeptEntryId`) but identical with or without the override. Discriminating it would require a
   launcher profile with a different `--keep-recent`, or a settings-manager probe.
3. **Whether the restored thinking level survives a *real* session save/restore cycle is inferred, not
   replayed.** The fixtures are hand-built to the pinned v3 schema and validated by Pi's own reader
   (`messageCount`, restore behaviour) — but they were not produced by an interactive session. The
   shape is pinned by the source references above; a hosted session capture would close the residual
   doubt.
4. **Reasoning content in restored context is not asserted.** Whether Pi re-sends saved `thinking`
   blocks as `reasoning_effort`/thinking content is provider-side (`openai-completions.ts`), and the
   fixtures contain text-only assistant messages. Testing it needs a fixture with a `thinking` content
   block and a body-level assertion; deliberately out of scope here.
5. **Usage-based vs text-based compaction estimates.** The long fixture is usage-denominated at its
   tail, so both of Pi's estimate scales agree (`60008`). A text-only restore would exercise the
   `COMPACT_ESTIMATE_RATIO` domain difference; that belongs to the planner tests, not this suite.
6. **Model restoration cannot be tested through the launcher path.** `cloud.launch_args()` always
   passes `--model`, so Pi ignores the saved `model_change` (A6). Testing Pi's model restore would
   require invoking the CLI without `--model`, i.e. outside what the launcher ever does.

## Findings for the parent

1. **`--model` overrides the restored model.** `REASONING-POLICY.md` says restored sessions take
   precedence over per-model defaults; that is true for the *thinking level* but not for the *model*.
   A restored `gpt-oss:120b` session launched with `--model gpt-oss:20b` continues on `20b` and its
   `thinking_level_change` is clamped against `20b`. Worth one sentence in `REASONING-POLICY.md`.
2. **A saved session without a `thinking_level_change` entry ignores `modelThinkingLevels`.**
   `sdk.ts:257-259` uses `getDefaultThinkingLevel() ?? DEFAULT_THINKING_LEVEL` (`medium`) whenever the
   branch has messages but no thinking entry — so `--cloud-reasoning low|high` on such a session runs
   at `medium` (A7), contradicting the "fresh sessions never silently accept Pi's Medium fallback"
   statement if read as covering restored sessions. Real CLI-created sessions always append a thinking
   entry (`sdk.ts:448-452`), so this affects legacy/hand-written sessions only. Suggested wording:
   *"a restore without saved thinking state falls back to Pi's Medium default."*
3. **`reasoning_policy.py` expectations match the pinned clamp exactly** — no discrepancy found. The
   `LEVEL_MAP` with `null` for Off/Minimal/Xhigh/Max produces `["low","medium","high"]` and the
   up/down walk in `clampThinkingLevel` yields precisely Off/Minimal→Low, Xhigh/Max→High (A1, 14
   combinations per model, both IDs). `expectedFreshLevel` semantics also hold for restored sessions
   only as "fresh"; A2 shows the diverging effective value.
4. **`check-rpc.py` could gain a saved-session case** if the parent wants the launcher-side gate
   covered too; this directory intentionally drives Pi directly.
