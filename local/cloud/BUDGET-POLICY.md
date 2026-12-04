# Local response-budget policy

Implemented 2026-12-04 for pinned Pi 1.8.0, checkout `867444aa64f64a5dd69efe74a620530fa5fd37ea`. No persisted catalog/default change, active-worker replacement, T3 registration, credential lookup, hosted inference, dependency or upstream edit was performed during this implementation.

## Explicit fresh-process choices

With no new option, `local/pi-cloud` preserves its existing behavior: catalog allowances of 65,536 for Nemotron Super/Ultra, 131,072 for the other current models, default `deepseek-v4.1-flash`, and Pi's default compaction reserve/retention. There is no new environment-driven policy or silent global 64K cap.

`--cloud-profile` is consumed by the local launcher before Pi receives arguments. It affects all hosted model choices in that newly launched process, including later `/model` or RPC switches. It is not a per-turn selector. Repeated/unknown options fail before credential lookup. Values of Pi options and text after `--` are preserved; message contents never select profiles.

| Profile | Model allowance in private models.json | Compaction policy |
| --- | --- | --- |
| `legacy` (default) | Unchanged catalog `maxTokens` | No generated override; Pi default reserve 16,384, recent history 20,000 |
| `coding` | `min(current allowance, 65,536)` | Plan for up to 32,768 response tokens, subject to evidence allowance |
| `long` | Unchanged catalog allowance | Plan for the allowance where feasible; smaller planning target for small contexts |
| `max` | 393,216 for the three exact evidence-bound DeepSeek IDs; current allowance for all other models | Plan for that allowance where feasible; retain history, overhead, growth and runway |
| `summary` | Planner-only proposal, at most 8,192 | Launcher rejects this profile before credential access; the 8,192 proposal is applied to classified summaries instead via `--cloud-summary` |

Examples for a future, deliberately started standalone process (actual prompts use hosted inference):

```sh
./local/pi-cloud --cloud-profile coding
./local/pi-cloud --cloud-profile long --model gpt-oss:20b
./local/pi-cloud --cloud-profile max --model deepseek-v4.1-flash
```

The allowance is an upper request budget shared by generated reasoning, tools and visible answer. It is not a desired output length, forced generation, price guarantee or independently enforced reasoning budget. Profiles alone preserve existing `reasoning:false`, `think:false` and wire `max_tokens`. The independent explicit [GPT-OSS reasoning option](REASONING-POLICY.md) changes reasoning metadata and omits `think:false` only for its two eligible entries; it preserves response allowances and the clamp. The documented DeepSeek MAX candidate is opt-in and still needs useful long-generation validation. It is not a blanket claim that MAX reasoning is enabled.

## Capacity and evidence stay separate

`catalog.json` remains the service-capacity and baseline-policy record: exact registry `contextWindow` and immutable `contextSource`, numeric API validation envelope `servedMaxTokens` with endpoint/time provenance, and baseline allowance `maxTokens`. Profiles derive a separate `responseAllowance`; they never rewrite the catalog or label HTTP200 acceptance as measured generation. Every plan returns these capacity fields, evidence description, baseline allowance and a null `measuredGenerationMaximum`.

Fail-closed is deliberate: a drifted DeepSeek config raises before any credential lookup; review F4 documents the coarse blast radius (one drifted evidence ID aborts the whole 'max' launch, all 26 models planned) as an accepted property rather than narrowing the gate to the selected model. The only raised profile uses the three DeepSeek IDs in `budget_policy.DEEPSEEK_MAX`, each bound to its exact config URL/digest and the saved API envelope >=393,216. Publisher 384K output corroborates this candidate. All three IDs now carry raised-budget HTTP200 and stream-start evidence at 393,216 ([verification batch](research/verification-20261204/VALIDATION.md)); full-length generation remains unmeasured for all three. See [research report](research/maximal-limits-20261204/report.md), [matrix](research/maximal-limits-20261204/matrix.json), [short probe evidence](research/maximal-limits-20261204/hosted-results.json) and [baseline evidence](OUTPUT-LIMITS.md).

The other eight proposed increases and the GLM million-token experimental envelopes stay unused. `proposed-settings.json` is not read as runtime configuration. New/changed model IDs or immutable config URLs still lose retained output evidence on refresh and get 8,192 pending separate validation. MAX fails closed if a known DeepSeek ID's config/evidence has drifted; it does not silently inherit evidence across aliases or switch models.

## Reserve derivation and constraints

Pinned source: `packages/ai/src/api/simple-options.ts:clampMaxTokensToContext`, `packages/coding-agent/src/core/settings-schema.ts`, `settings-manager.ts:getCompactionTokenSetting`, and `compaction/compaction.ts:shouldCompact`.

For context C, estimated request occupancy I, and selected allowance B, Pi sends:

```text
room = C - I - max(4096, ceil(0.15 * I))
if room < 32768:
    room = min(32768, C - I - 4096)
sent = min(B, max(1, room))
```

The fallback can jump upward near its boundary. The planner finds the largest **contiguous input range** supporting target Q, rather than binary-searching the non-monotonic clamp:

- Q <=32,768: `maximumInputAfterTools = C - Q - 4096`. Both branches can support Q throughout that prefix.
- Q >32,768: solve `I + max(4096, ceil(.15*I)) <= C-Q` using integer binary search. The fallback cannot meet Q.
- `compactAboveInputTokens = maximumInputAfterTools - toolGrowth`.
- **Installed conversion (`compactEstimateRatio = 4/3.5`, review F1):** Pi's request clamp
  estimates text at `ceil(chars/3.5)` per message (`packages/ai/src/utils/estimate.ts`), while the
  compaction check estimates `ceil(chars/4)` (`compaction/compaction.ts`); both prefer the last
  assistant usage snapshot and agree only on usage-dominated context. Unconverted, a text-heavy
  history read up to 14.29% smaller to compaction than to the clamp, and at the plan's own boundary
  the realised `max_tokens` dropped 2.1% (128,380 vs 131,072 on flash) or to the 32,768 fallback on a
  no-usage transcript. The launcher therefore installs `reserveTokens = C - installedTrigger` with
  `installedTrigger = floor(compactAboveInputTokens / (4/3.5))`, so compaction fires **no later**
  than the intended clamp-domain boundary; the plan reports both
  `compactAboveInputTokens` (clamp planning units) and `installedCompactAboveInputTokens`
  (compaction units). Usage-dominated context behaves as before (equal estimates); text-heavy
  context may compact slightly earlier, which only preserves more response room.
- `reserveTokens = C - installedCompactAboveInputTokens`. Pi triggers only when input **exceeds** that threshold.

Explicit profile assumptions are: recent history 20,000; post-compaction system/tool-schema/summary overhead 16,384; prospective tool input growth 16,384; minimum usable runway after compaction 16,384. These are planning choices, not measured model/service facts (review F2: measured stock Pi overhead is only ~2.0K tokens and **tool declarations are counted by neither Pi estimator**, so the 16,384 overhead is an unmeasured ceiling meant to cushion large bridge tool sets and MAX summaries — re-measure for a materially different tool set). Review F3: Pi's `keepRecentTokens` is a **lower** bound on retained history (one oversized trailing tool result can re-enter the retained window), so the runway check is optimistic by up to one unbounded entry. The planner checks that retained history + overhead + runway fits beneath the threshold (the second runway clause is load-bearing only when runway == 0; intentional). For long/MAX the default Q is the greatest clamp-supported target at this minimum viable input plus prospective growth, bounded by B. A smaller Q never lowers B. On GPT-OSS, for example, the 131,072 allowance remains while the default planning target is 51,547, because the whole allowance cannot coexist with the chosen retained input and runway.

For Flash: coding Q=32,768 gives reserve 53,248; long Q=131,072 gives reserve 267,131; MAX Q=393,216 gives reserve 495,082. These include the 16,384 tool-growth allowance. The saved research settings used a different, more conservative 32K ratio-based reserve; those example settings were not copied wholesale.

Runtime generation uses supported `compaction.modelOverrides["ollama-cloud/<exact-id>"]` entries for `reserveTokens` and `keepRecentTokens`. Only opted-in processes receive these private settings plus private `budget-plan.json`. No global Pi settings change. Fresh processes still discover only the dedicated cloud provider and permitted T3 bridge, through the unchanged guard/key/routing path.

## Offline planning interface

These commands read only the local catalog, print a JSON plan, and do not resolve credentials or call inference:

```sh
python3 local/cloud/cloud.py plan-budget --profile max --model deepseek-v4.1-flash --input-tokens 524288
python3 local/cloud/cloud.py plan-budget --profile long --model gpt-oss:20b
python3 local/cloud/cloud.py plan-budget --profile summary --response-target 8192
python3 local/cloud/cloud.py plan-budget --profile long --response-target 65536 --tool-growth 32768 --keep-recent 20000 --overhead 24576 --runway 16384
```

`--input-tokens` must include system prompts, tool schemas, history and tool results, not just user text. The planner rejects negative/invalid counts, target > allowance, targets impossible beside the fixed margin, oversized projected input, and retention/reserve combinations that leave no runway. Planner-only numeric overrides are **not** applied by the launcher; launch profiles currently use the documented fixed assumptions. A `legacy` plan is hypothetical: its calculated reserve is not installed without an opt-in launch profile.

These are estimate-based static reserves, not dynamic tool admission or live hard caps. With the F1 conversion the two estimators' divergence is compensated at the installed threshold (see above); tool results can still exceed the planned growth, and actual summaries/system/schema overhead can exceed 16,384. In particular, a MAX summary can be much larger than the assumed overhead. The runway check prevents immediate compaction under its stated assumptions; it cannot guarantee absence of repeated compaction in an unconstrained live task. No margin was removed. Split/page large tool output, persist exact artifacts outside the transcript, and revise the offline plan for larger retained inputs.

## Summary isolation: opt-in enforcement via the staged extension

Pinned `createSummarizationOptions()` supplies no separate maxTokens, and `completeSummarization()` uses the selected model's allowance through `completeSimple` (also for branch-summary call sites). `reserveTokens` is a compaction/input threshold, **not** a summary output limit. The supported settings schema exposes no separate summary output budget. Changing `branchSummary.reserveTokens` would not solve this.

Since 2026-12-04 the staged, launcher-integrated extension in [summary-policy](summary-policy/README.md) closes this gap for explicit, opt-in launches: `--cloud-summary on` (or `--cloud-summary N` with 1..8192) classes only Pi's own summary hooks (`session_before_compact` for manual/threshold/overflow compaction and `session_before_tree` for explicit branch summaries) and bounds every classified summary request to `min(model allowance, N)` tokens, at most two capped requests per operation, retries disabled, a composite timeout, exact endpoint/model gating and fail-closed cancellation (no unbounded built-in summary fallback, history retained). Ordinary turns — including prompts containing "summarize" — are untouched and keep the full task allowance. No user-text, prompt, UUID, stack-trace or `cacheRetention:none` heuristic is used. The `summary` *profile* remains planner-only: it proposes summary request allowances offline and the launcher still rejects it as a task profile.

Without `--cloud-summary`, behavior is exactly the pre-summary baseline: no env var, no extension, built-in summaries within coding/long/MAX processes share that process's model allowance, and the launcher reports this on stderr. Do not select MAX for an auto-compacting long-running worker **without** `--cloud-summary` on the assumption that summaries have a separate 8K limit; with it they do, per request, fail-closed.

## Activation, rollback and validation

For parent review, start with the plans and offline tests. No active T3 worker adopted these changes. A new T3 thread does not prove a fresh Pi process. At an idle boundary, use a demonstrably new standalone launcher process with the explicit flag. Applying flags to the dedicated T3 instance would be a later deliberate `launchArgs` change and fresh-process adoption check; no such registration/edit/restart was done here. Preserve generic Pi and existing workers.

Rollback for future launches: omit `--cloud-profile` or use `--cloud-profile legacy`. This restores the original generated model/settings behavior; no catalog/default rollback is needed. A running process keeps its startup snapshot; let it finish before replacing it. Temporary settings and plans disappear when that launcher exits.

Run the bounded no-inference suite:

```sh
python3 -m unittest discover -s local/cloud -p 'test_*.py' -v
PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check
PATH=/opt/homebrew/bin:$PATH node local/cloud/replay-tests/test-replay.mjs  # 207 offline replay checks, ~12 s
```

The new tests generate private disposable configurations, exercise all 26 models across four profiles, compare the Python planner with pinned source and capture 1,014 fake transport requests at five occupancies, fallback boundaries, over-context input and profile reserve thresholds. The actual summary source path is captured explicitly to prove its shared allowance. Source `SettingsManager.inMemory` and `shouldCompact` validate override resolution, exact `>` threshold behavior and post-compaction runway. Four disposable built Pi RPC processes use scrubbed environments, temporary homes and an explicit CI stub credential; only inventory/state/model switching/rejection commands are sent. No 1Password access or hosted inference is needed. No active worker is interrupted. Fresh RPC validates binary metadata adoption, not every internal source/binary algorithm; no upstream rebuild was performed.

See [VALIDATION.md](VALIDATION.md) for results. Remaining follow-up: independently review reserve assumptions and opt-in DeepSeek evidence, explicitly classify/separate summary calls, validate useful long generation/actual token estimates under an approved inference budget, then consider idle-boundary T3 activation.
