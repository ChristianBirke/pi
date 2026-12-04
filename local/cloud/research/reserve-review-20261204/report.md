# Independent review — estimate-based reserve/planning assumptions (cloud budget profiles)

Review date: 2026-12-04. Reviewer: offline review sub-agent (read-only).
Target: `local/cloud/budget_policy.py`, `local/cloud/cloud.py`, and the reserve derivation documented in
`local/cloud/BUDGET-POLICY.md`.

Evidence base (all pinned, no network, no inference, no credential access):

- Pi 1.8.0 source at commit `867444aa64f64a5dd69efe74a620530fa5fd37ea` (`packages/ai`, `packages/coding-agent`).
- `local/cloud/catalog.json` (26 models, `checkedAt` 2026-12-04T10:11:24Z).
- `local/cloud/BUDGET-POLICY.md`, `OUTPUT-LIMITS.md`, `CONTEXT-LIMITS.md`,
  `research/maximal-limits-20261204/report.md`, `research/verification-20261204/VALIDATION.md`.
- Staged extension `local/cloud/summary-policy/handler.ts` (read-only).
- Offline suite: `Ran 35 tests in 13.093s — OK`.

No file outside this directory was written; no process was started, restarted or registered; no
`op`/credential/inference call was made; no commit/push/PR.

---

## Verdict summary

| # | Question | Verdict | Severity |
|---|----------|---------|----------|
| 1 | `request_budget()` mirror of `clampMaxTokensToContext` | **Correct** (formula exact; parity tested against pinned TS) | note |
| 2 | Default assumptions (20,000 / 16,384 ×3) vs Pi compaction reality | **Concern** — plausible but partly unverifiable, and `keep_recent` is a lower bound, not an upper bound | minor |
| 3 | `compactAboveInputTokens = limit − toolGrowth` soundness | **Concern** — formula sound, but the installed threshold and the clamp are expressed in *different Pi estimators*; invariant is exact only in the clamp's units | **major** |
| 4 | `allowance_for()` DEEPSEEK_MAX gate; MAX feasibility with allowance | **Correct** (fail-closed, allowance not baseline) | note (coarse failure scope) |
| 5 | `summary_policy()` / `extract_launch()` vs `parsePolicy` | **Correct with a materialization gap** (`branchReserveTokens < contextWindow` not checked before writing) | minor |
| 6 | plan-budget CLI option interplay | **Correct**; cosmetic parser notes | note |

No blocker found. No evidence of silent spend, wrong-model routing, or capacity/catalog mutation.
No real *bug* in the mirror math; the one material issue (F1) is a units/estimator contract problem
that the docs acknowledge qualitatively but never quantify.

---

## Q1 — Is `request_budget()` a faithful mirror of the pinned clamp?

**Verdict: correct. Severity: note.**

Pinned clamp (`packages/ai/src/api/simple-options.ts:26-35`), constants `:15,:18,:22,:23`:

```ts
if (model.contextWindow <= 0) return Math.max(MIN_MAX_TOKENS, maxTokens);
const input = estimateContextTokens(context).tokens;
const margin = Math.max(CONTEXT_SAFETY_TOKENS, Math.ceil(input * CONTEXT_SAFETY_RATIO));
let room = model.contextWindow - input - margin;
if (room < MIN_OUTPUT_WITH_RATIO_MARGIN) room = Math.min(MIN_OUTPUT_WITH_RATIO_MARGIN, model.contextWindow - input - CONTEXT_SAFETY_TOKENS);
return Math.min(maxTokens, Math.max(MIN_MAX_TOKENS, room));
```

Planner (`local/cloud/budget_policy.py:29-35`) reproduces all three operations in the same order, with
`max(4096, ceil(.15·I))`, fallback `min(32768, C−I−4096)`, `min(B, max(1, room))`. Verified:

- `I = 0` → `C − 4096` (ratio branch), e.g. `request_budget(131072, 0, 131072) = 126976`; identical in Pi.
- `room < 0` after the fallback (e.g. `I > C−4096`) → `max(1, room) = 1`; Pi's `Math.max(MIN_MAX_TOKENS, room)` is identical (the suite asserts `request_budget(1048576, 1048576, 131072) == 1`,
  `test_budget_policy.py:69-79`).
- Small `C` (e.g. `C=10, I=0`) → `1`; identical.
- Non-monotonic fallback jump is preserved and is the reason `input_limit()` binary-searches rather than inverting (`budget_policy.py:38-51`). The predicate `I + max(4096, ceil(.15I)) ≤ C − Q` is non-decreasing in `I`, so the "contiguous prefix" claim holds; above `Q>32768` the fallback can never satisfy `Q` (it caps at 32768), so excluding it is justified.
- Cross-language parity is genuinely tested, not asserted: `test_budget_policy.py:118-141` feeds 5 occupancies + fallback boundary + `C` itself + `trigger+growth` for all 26 models × 4 profiles into `test-budget-source.mjs`, which calls the real pinned `clampMaxTokensToContext` and also checks the wire `max_tokens` (`test-budget-source.mjs:41`, `:52-53`). 1,014 fake requests, no network.

Two scope notes (not defects):

- Pi's `contextWindow <= 0` early return `max(1, maxTokens)` has **no** counterpart: `budget_policy.py:30` raises `BudgetError` via `integer('context', context, 1)`. Unreachable for the catalog, because `cloud.validate()` requires `contextWindow > 8192` (`cloud.py:59-60`). The mirror is a partial function on the catalog domain, not a total mirror — worth one line in the docstring.
- `math.ceil(I*0.15)` vs `Math.ceil(I*0.15)`: same IEEE-754 double, same result; `integer()` caps inputs at `2^53−1` (`budget_policy.py:21-23`), so no representation drift.

---

## Q2 — Are the default assumptions (20,000 / 16,384 / 16,384 / 16,384) justified?

**Verdict: concern. Severity: minor.** The four assumptions are internally consistent and documented as
estimates (`BUDGET-POLICY.md` §"Reserve derivation and constraints", last two paragraphs), but three of
them are not derived from anything measurable, and one is used as if it were an upper bound.

Evidence for the good part:

- `keep_recent = 20000` **is** Pi's default `keepRecentTokens`
  (`packages/coding-agent/src/core/compaction/compaction.ts:127-130`), and it is installed back unchanged
  as the per-model override (`cloud.py:204-213`, asserted in `test_budget_policy.py:33-35`).
- The override key is `ollama-cloud/<id>`, matching `settings-manager.ts:874`
  (`const modelKey = \`${model.provider}/${model.id}\``), resolution order override → ordinary → default at
  `settings-manager.ts:881-887`; `shouldCompact` uses strict `>` (`compaction.ts:267-270`), which the plan's
  `reserveTokens = C − trigger` semantics match (`BUDGET-POLICY.md` explicitly notes "triggers only when
  input **exceeds**"). Schema allows only non-negative safe integers with no upper bound
  (`settings-schema.ts:17-29`), so a plan can never install `reserveTokens ≥ C` — the floor check prevents
  it (`budget_policy.py:112-115`, verified: `tool_growth=1_048_576` raises).

Where it under- or over-reserves:

1. **`overhead = 16384` is over-generous for stock Pi and unrelated to the actual tool set.** Measured
   offline against the built dist of this commit: base system prompt with default tools = 1,690 chars
   ≈ 483 tokens @3.5; all eight built-in tool declarations = 5,398 chars ≈ 1,543 tokens @3.5 / 1,350 @4.
   So a stock session's system+tool overhead is ≈ 2.0K tokens, versus the assumed 16,384. It is
   *under*-reserve only when the T3 MCP bridge tool set, large context files, or a MAX-sized compaction
   summary are attached — and the summary case is documented. Net: the number is defensible as a
   ceiling, but it is a guess, not a measurement. Suggested change: replace the prose with the measured
   stock figure plus the T3 bridge schema size, or state that `overhead` must be re-measured per tool set.
2. **Tool *declarations* are counted by neither Pi estimator.** `estimateContextTokens` only consumes
   `context.messages` (`packages/ai/src/utils/estimate.ts:97-98`); the system message contributes
   `getSystemMessageText` + `toolsAdded`/`toolsRemoved` deltas only (`estimate.ts:46-52`). The request's
   `tools` array is a separate request field. Consequence: the provider-side input includes the tool
   schemas while both the clamp and the compaction check do not — the planner's `overhead` is the only
   cushion for them, and it is not reserved (see item 3). This is a Pi-side estimator gap, not a planner
   bug, but it directly bounds how much trust the `overhead` assumption deserves.
3. **`overhead` and `runway` do not appear in the installed reserve at all.** They only raise
   `minimum_input` and the floor (`budget_policy.py:92-97`, `:113`), i.e. they shrink the *default* target
   for tight models (gpt-oss:20b: `minimum_input = 69,152` → target 51,547 instead of 70,388). They do not
   reserve anything post-compaction, so if real post-compaction content exceeds `keep_recent + overhead`,
   the runway is shorter than planned rather than "not enough reserve installed". That asymmetry is
   documented only obliquely.
4. **`keep_recent` is a lower bound on retained tokens, not an upper bound.** `findCutPoint`
   (`compaction.ts:433-480`) walks backwards and breaks at `accumulatedTokens >= keepRecentTokens`
   (`:474`), and when trailing tool results exceed the budget by themselves it keeps the *preceding*
   assistant tool call (`:475-478`, split-turn path). Post-compaction retained content can therefore
   exceed 20,000 by an unbounded single entry, which is exactly the term the feasibility check treats as
   fixed (`budget_policy.py:113`). `BUDGET-POLICY.md` does say the runway check "cannot guarantee absence
   of repeated compaction"; this review quantifies *why*: `keep_recent` is a floor, and a single large
   tool result re-entering the retained window can exceed `overhead + runway`.
5. **Semantics of the two 16,384s.** Pi's `16384` is a *reserve* (output/compaction headroom,
   `compaction.ts:128`); the planner's `overhead = 16384` is *post-compaction content*. They coincide
   numerically but nothing ties them together; for `legacy` the planner reports a *hypothetical*
   reserve (`C − trigger`, e.g. 267,131 for flash) while Pi actually runs with 16,384 — documented
   ("A `legacy` plan is hypothetical", `BUDGET-POLICY.md`), and the tests pin the non-installation
   (`test_budget_policy.py:24-30`).
6. **Interaction with the override mechanism is correct but coarse.** `launch_plans` plans *all* models,
   so a `/model` switch inside the process finds an override (`cloud.py:204-213`). Verified against
   `SettingsManager.inMemory` in `test-budget-source.mjs:20-30` (exact `reserveTokens`,
   `keepRecentTokens`, `shouldCompact(trigger)==false`, `shouldCompact(trigger+1)==true`,
   post-compaction floor). Residual risk: if the key ever stops matching (id rename, provider rename),
   Pi silently falls back to 16,384 (`settings-manager.ts:887`) and the clamp, not compaction, absorbs the
   difference — i.e. a smaller `max_tokens` rather than an error. A startup assertion that the effective
   reserve equals the plan would make that failure loud.

---

## Q3 — Is `compactAboveInputTokens = limit − toolGrowth` sound?

**Verdict: concern. Severity: major.** The arithmetic is sound and the boundary is exact *in one
estimator's units*; but the threshold is installed into Pi's compaction check, which uses a different
estimator than the clamp the limit was derived from.

Evidence:

- Compaction check estimator: `estimateProjectedContextTokens` → local `estimateContextTokens`
  (`compaction.ts:196-262`), trailing messages at **chars/4** (`compaction.ts:298-346`); the post-run path
  uses the same chars/4 estimate or provider usage (`agent-session.ts:3265-3302`).
- Clamp estimator: `packages/ai/src/utils/estimate.ts:15` `CHARS_PER_TOKEN = 3.5` — for the same trailing
  text the clamp counts **14.29% more tokens**. Measured offline on this commit with a no-usage
  transcript: clamp 114,298 vs compaction 100,011 (ratio 1.1429).
- The planner installs `reserveTokens = C − (limit − tool_growth)` from a `limit` that was solved with
  `max(4096, ceil(.15·I))` in `I` units, while the installed number is compared against a chars/4 estimate.
  `budget_policy.py:37-51,104-107`; `BUDGET-POLICY.md` derives the reserve in the same one-estimator
  space and says only that "Pi's request and compaction estimators differ".

Consequences, quantified (flash, C=1,048,576, Q=131,072, trigger=781,445, limit=797,829):

- Same transcript, tool growth expressed in chars/4: clamp sees `limit + ceil(16384·4/3.5) − 16384`
  = 800,169 → `room = 128,380` → `max_tokens = 128,380` instead of 131,072 (**−2.1%**). The
  `tool_growth` cushion is exactly consumed at `limit`, so the plan has zero slack at its own boundary.
- Pathological, but reachable on a *first* request (no assistant usage at all, so both estimators use
  their text heuristic for the whole transcript): a transcript whose chars/4 estimate is exactly
  `trigger` yields a clamp input of ~911,805 → `room` ≤ 0 → fallback → **`max_tokens = 32,768`**, i.e. a
  quarter of the target. No error is raised; the response is merely capped.
- The compaction guard is real but does not close the gap: compaction is evaluated before each subsequent
  assistant request (`agent-session.ts:1019-1021` → `_compactBeforeNextAssistantResponse`
  `:863-871`, and `_checkCompaction` `:3299`), so growth that pushes the **chars/4** estimate over the
  threshold is compacted first. Growth that stays below the threshold in chars/4 but above `limit` in
  chars/3.5 is not compacted and lands in the clamp. `tool_growth = 16,384` is a crude cushion for that
  window, sized to nothing in particular.
- A single oversized tool result is not bounded by `tool_growth` at all; the real protection is the
  compaction check. So "any realistic sequence where growth overshoots in a single turn" exists
  (one large `read`/`bash` result, or a 1M-token first turn), and its outcome is *compaction* (safe) —
  unless compaction is cancelled, in which case the next request is clamp-starved (see F6).

Is the feasibility check "meaningful given estimates"? Yes as a guard, no as a guarantee:
`plan()` rejects retention/reserve combos without runway (`budget_policy.py:112-115`) and rejects
`input_tokens + tool_growth > limit` (`:117-122`); the tests assert the exact threshold behaviour
(`test_budget_policy.py:81-94`). But the second clause (`trigger <= keep_recent + overhead`) is
load-bearing only in the degenerate `runway == 0` case (verified: `runway=0, keep=0, overhead=0,
tool_growth=1` passes with `trigger=797,828`; `tool_growth=limit` is caught). That is fine, but it should
be commented as intentional rather than "redundant".

Suggested concrete change (text only): state the units contract explicitly — `input_tokens`,
`tool_growth`, `keep_recent`, `overhead`, `runway` must be **chars/4 (Pi compaction) estimates**, and
`maximumInputAfterTools` must first be converted into that space, e.g. keep
`trigger = input_limit(C, Q) − ceil(tool_growth · 4 / 3.5)` and/or document the ≤ 14.3% clamp
over-estimate plus a 15% safety discount on `Q`. Alternatively keep the current formula and state the
invariant as "Q is supported at `trigger` in chars/4 units, and degrades gracefully" instead of "largest
contiguous input range supporting Q".

---

## Q4 — `allowance_for()`: DEEPSEEK_MAX gate and MAX feasibility

**Verdict: correct. Severity: note (one coarse-failure finding, F4).**

- Gate (`budget_policy.py:65-83`): requires exact `contextSource ==
  https://registry.ollama.ai/v2/library/<id-without-tag>/blobs/sha256:<digest>` **and**
  `servedMaxTokens >= 393216`; otherwise `BudgetError('DeepSeek MAX evidence changed; independent review
  required')`. Digests match `CONTEXT-LIMITS.md` rows for the three IDs (e.g.
  `deepseek-v4.1-flash` → `59e7a5e6…67e2`, `deepseek-v4-pro:0813` → `ecb49716…ba96`). Aliases cannot
  inherit: `'new-flash'` is not a key, so it keeps 131,072 (`test_budget_policy.py:45-56`).
- No silent 393,216 after a config change: `refresh()` copies `maxTokens/servedMaxTokens` only when
  `contextSource` is unchanged (`cloud.py:166-177`); a changed digest drops the budget to 8,192 and the
  gate then raises. Confirmed by simulation: patching one DeepSeek `contextSource` makes
  `launch_plans(policy, 'max')` raise.
- MAX feasibility **does** use the raised allowance, not the baseline: `plan()` takes
  `allowance, evidence = allowance_for(...)` and computes `feasible = request_budget(context,
  minimum_input, allowance)` (`budget_policy.py:91-93`), so flash/max plans `Q = 393,216`,
  `limit = 569,878`, `trigger = 553,494`, `reserve = 495,082`, and
  `request_budget(C, trigger) = 393,216` (dump of all 26 × 4 plans reproduces every number quoted in
  `BUDGET-POLICY.md`, incl. coding 53,248 / long 267,131 / MAX 495,082).
- Two honest limitations, both documented: `servedMaxTokens` is point-in-time acceptance evidence with
  no expiry or revalidation on launch (`OUTPUT-LIMITS.md`, `VALIDATION.md:12-16`), and full 393,216
  generation remains unmeasured (`measuredGenerationMaximum: null` in every plan).
- **F4 (minor):** because `launch_plans` plans *every* catalog model (`budget_policy.py:127-133`), drift
  in *one* DeepSeek config blocks the whole `max` profile launch even when the requested model is
  unrelated (verified: `--profile max` with a drifted Pro config raises before any credential lookup;
  `coding` still returns 26 plans). Fail-closed is right; the blast radius is not. Suggested change: gate
  hard only for the selected model and report other drifted models as a plan field (e.g.
  `allowanceError`) instead of raising from the loop.

---

## Q5 — `summary_policy()` / `extract_launch()` vs the staged `parsePolicy`

**Verdict: correct with one materialization gap. Severity: minor.**

Side-by-side check of `budget_policy.py:136-152` against `summary-policy/handler.ts:15-26`:

| Field | launcher | `parsePolicy` | match |
|---|---|---|---|
| `version` | 1 | `=== 1` | ✓ |
| `modelIds` | non-empty; `^[a-z0-9][a-z0-9._:-]*$`; rejects `*.endswith(':cloud')` | same, `!id.endsWith(':cloud')` | ✓ (see nuance) |
| `maxTokens` | int 1..8192, bools/floats rejected | `Number.isInteger`, 1..8192 | ✓ |
| `timeoutMs` | fixed 120000 | integer 1..120000 | ✓ |
| `branchReserveTokens` | `max(requested, 16384)` → always 16,384 | integer `>= maxTokens` | ✓ |
| `branchReserveTokens < contextWindow` | **not checked** | not checked in parser; enforced at runtime (`handler.ts:39-41`) | **gap (F5)** |

Nuances / findings:

- **F5 (minor):** the window relation is only enforced at hook time, not at materialization.
  `cloud.validate()` accepts any `contextWindow > 8192`, so a catalog model with a 8,193–16,383 window
  would materialize a policy that cancels **every** summary (fail-closed, history retained, warning only).
  Unreachable with today's catalog (min window 131,072), so this is a latent gap, not a live bug.
  Suggested change: validate `branchReserveTokens < min(contextWindow of modelIds)` in `summary_policy`
  (it would need the catalog, or pass the minimum window in) and fail before credential access.
- "Invalid-but-passing combination": only that one. `branchReserveTokens == maxTokens` is allowed by both
  and is harmless (`branch-summarization.ts:321-331` uses it as `tokenBudget = C − reserveTokens`).
- Regex nuance (note): JS `/…$/` matches before a trailing newline, Python `fullmatch` does not, so the
  launcher is *stricter* than the parser — safe direction, worth a comment so a future edit does not
  "fix" it the wrong way.
- `summary_policy` performs no catalog cross-check of `modelIds`; the only caller passes all catalog ids
  (`cloud.py:305-313`), and a non-catalog id would simply never match at hook time (fail-closed), so this
  is a note, not a defect.
- Interaction worth documenting (note): the branch-summary budget is `C − 16,384`
  (`branch-summarization.ts:329`), i.e. the *input* may be nearly the whole window. Combined with
  `legacy` (no override) plus `--cloud-summary`, a near-full context makes the clamp cap the summary at
  the fallback (`min(32768, C−I−4096)`), which can be far below 8,192 and, when `I ≥ C−4096`, degrade to 1
  token → empty summary → fail-closed cancel. With coding/long/max plans the installed reserve keeps the
  context far below that region, so this only bites in overflow/legacy situations.

---

## Q6 — plan-budget CLI option interplay

**Verdict: correct. Severity: note.**

- `--response-target` bounds: argparse `type=int` (`cloud.py:219-238`) only parses; the real bounds are in
  `plan()` — `1 ≤ target ≤ 2^53−1` via `integer()` (`budget_policy.py:97`, `:21-23`), `target ≤ allowance`
  (`:98-99`), and `target > C − 4096` rejected inside `input_limit` (`:41-42`). `plan(self.flash,'max',
  response_target=393217)` and `1048576` both raise (test `:96-106`).
- Integer checks: `integer()` uses `type(value) is not int`, so `bool` is rejected even though it is an
  `int` subclass, and floats are rejected (`--keep-recent true` → argparse error; `keep_recent=True` →
  `BudgetError`; both covered).
- `--cloud-summary` value skipping: `value_flags` (`budget_policy.py:168-171`) is consulted only for
  *non*-launcher flags, so system prompts, `--models`, `--tools`, `--session*`, `--system-prompt` etc.
  never select policy; `--` terminates parsing and is preserved verbatim (`:175-177`), asserted in
  `test_budget_policy.py:169-186`.
- Double flags: `--cloud-profile`/`--cloud-summary` reject a second occurrence in either form
  (`:180-183`, `:195-198`), including `=value` forms.
- Notes (all cosmetic, none affecting policy):
  - `plan-budget` itself has **no** duplicate-flag rejection (argparse last-wins). It only prints a plan,
    so this is fine, but it differs from the launcher's rule.
  - Bad `int` values reach argparse's `SystemExit(2)`, which bypasses `main()`'s error mapping
    (exit 1 with a one-line message) — inconsistent exit codes on the offline CLI.
  - Python `int()` accepts `+5`, `1_0` and non-ASCII digits; harmless, but "safe integer" is then enforced
    by `integer()`, not by the parser.
  - `extract_launch`'s `value_flags` omits Pi's other value-taking options (`--api-key`, `--fork`,
    `--export`, `--skill`, `--prompt-template`, `--theme`; `packages/coding-agent/src/cli/args.ts:163-243`).
    No policy impact, because `launch_args` rejects all of them (`cloud.py:242-...`) and it runs **before**
    any materialization or credential access (`cloud.py:322-332`). Residual oddity: a *value* of such an
    option that is literally `--cloud-profile` would be read as the flag. Suggested change: derive the
    skip list from Pi's parser or add a test that the two lists agree.

---

## Findings (ordered)

| ID | Sev. | Type | Finding | Evidence |
|----|------|------|---------|----------|
| F1 | **major** | unquantified drift | The installed compaction threshold (chars/4) is derived from a clamp limit (chars/3.5). Same text costs 14.29% more in the clamp; at the plan's own boundary the target drops 2.1% (128,380 vs 131,072) and a no-usage transcript can drop to the 32,768 fallback (−75%). The docs say "estimators differ" but never quantify or compensate. | `estimate.ts:15`; `compaction.ts:298-346`; `simple-options.ts:26-35`; `budget_policy.py:38-51,104-107`; measured 114,298/100,011 |
| F2 | minor | estimate, documented | `overhead = 16384` is not derived from anything: measured stock system prompt + 8 built-in tool declarations ≈ 2.0K tokens @3.5. Over-reserve for stock Pi, under-reserve for a large MCP/T3 bridge tool set or a MAX summary. Tool *declarations* are counted by neither Pi estimator. | measured via `dist/core/system-prompt.js`, `dist/core/tools/index.js`; `estimate.ts:46-52,97-98`; `BUDGET-POLICY.md` §Reserve |
| F3 | minor | soundness | `keep_recent` is a lower bound on retained tokens (`>= keepRecentTokens`, plus the preceding assistant tool call for oversized trailing tool results), so the "retained + overhead + runway ≤ trigger" check is optimistic by up to one unbounded entry. | `compaction.ts:433-480` (esp. `:474-478`) |
| F4 | minor | robustness | Any DEEPSEEK_MAX evidence drift aborts the whole `max` profile, even for an unrelated requested model, because `launch_plans` plans all 26 models and `plan()` raises. | `budget_policy.py:65-83,127-133`; simulated drift → `BudgetError` |
| F5 | minor | gap | `branchReserveTokens < contextWindow` is runtime-only (`handler.ts:39-41`); `summary_policy()` can materialize a policy that cancels every summary for a 8,193–16,383-token window (none in today's catalog). | `budget_policy.py:136-152`; `summary-policy/handler.ts:15-26,39-41`; `cloud.py:59-60` |
| F6 | note | interaction | With `--cloud-summary`, a failed/cancelled summary does `{cancel:true}` and keeps history; the next ordinary request is then clamp-starved (down to 1 token in overflow) instead of compacted. Not covered by the reserve plan. | `handler.ts:105-110,116-118`; `agent-session.ts:863-871` |
| F7 | note | mirror scope | Pi's `contextWindow <= 0` early return has no mirror; the planner raises. Unreachable for the catalog. | `simple-options.ts:27`; `budget_policy.py:30` |
| F8 | note | doc | The second runway clause is load-bearing only when `runway == 0` (verified); comment as intentional. | `budget_policy.py:113` |
| F9 | note | doc | `legacy` plans print a hypothetical `reserveTokens` (e.g. 267,131) while Pi runs with 16,384; and `long` reserves ~25% of a 1M window, so the *usable* context before compaction is ~75% of the window. Correct but easy to misread as a "long context" profile. | `budget_policy.py:110-112`; `BUDGET-POLICY.md` §Reserve |
| F10 | note | evidence | `servedMaxTokens` (incl. 393,216) has no expiry/revalidation; `refresh()` preserves it for an unchanged config. Stale acceptance is a documented trade-off, but a provider-side reduction would surface as an HTTP 4xx, not as a plan change. | `cloud.py:166-177`; `OUTPUT-LIMITS.md`; `VALIDATION.md:12-16` |
| F11 | note | writer scope | `pi_config` writes `responseAllowance` straight into models.json `maxTokens`; Pi only requires `maxTokens > 0` (`model-config.ts:63-64,83`), so the catalog's `maxTokens ≤ contextWindow` invariant is not re-applied to the derived allowance. Harmless today (393,216 < 1,048,576) and the clamp always caps. | `cloud.py:189-202`; `model-config.ts:83` |
| F12 | note | parser | Cosmetic CLI notes from Q6 (argparse last-wins in `plan-budget`, `SystemExit(2)`, `int()` leniency, `value_flags` list narrower than Pi's). No policy impact: `launch_args` rejects unsupported options before materialization. | `cloud.py:219-238,242-...`; `budget_policy.py:168-171`; `cli/args.ts:163-243` |

### Real bugs vs deliberate trade-offs

- **Real bug: none found.** The mirror math, the gate, the policy mirror and the CLI gating all behave as
  documented, and every quoted number in `BUDGET-POLICY.md` reproduces exactly.
- **Deliberate, documented trade-offs:** every plan is an estimate, not a tokenizer guarantee
  (`BUDGET-POLICY.md` closing paragraphs; `research/maximal-limits-20261204/report.md:184`); tool results
  may exceed `tool_growth`; MAX summaries may exceed `overhead`; legacy plans are hypothetical;
  `servedMaxTokens` is acceptance evidence, not a generation measurement; `measuredGenerationMaximum` is
  null everywhere.
- **Genuinely unquantified gap:** F1 (cross-estimator units) and F2's tool-declaration blind spot. These
  are the only places where the code's stated invariant ("request budget at `limit` supports `Q`") can be
  false in practice while every test passes — the tests' occupancy samples feed the clamp as *usage*
  tokens (`test-budget-source.mjs:33-40`), which is exactly the case where the two estimators agree.

## Proposals to the parent orchestrator (outside my write scope)

1. Add the units contract to `budget_policy.plan()`'s docstring and `BUDGET-POLICY.md` (F1): either
   convert `tool_growth` into clamp units when deriving `trigger`, or document the ≤14.3% clamp
   over-estimate and require a safety discount on `Q`.
2. Add one offline fixture where the transcript has **no** assistant usage (so both estimators use their
   text heuristics) at `trigger` and `trigger + growth`, and assert the expected shorter `max_tokens`
   rather than the planned target. This is the missing test that would have surfaced F1.
3. Re-measure `overhead` for the actual T3 bridge tool set and record the number next to the assumption
   (F2), or rename the field's documentation to "unmeasured ceiling".
4. Narrow F4 (selected-model gating) and add the F5 materialization check, both testable offline.

## Reproduce (offline only)

```sh
cd local/cloud && /opt/homebrew/bin/python3.12 -m unittest test_cloud test_budget_policy test_reasoning_policy   # Ran 35 tests … OK
# plan dump for all 26 models × 4 profiles: budgets above match BUDGET-POLICY.md
# clamp-vs-compaction estimator ratio (no network, pinned source via node type-stripping)
/opt/homebrew/bin/node /tmp/est-gap.mjs    # {"clampInput":114298,"compactionInput":100011,"ratio":1.1429}
```

The estimator-gap script and the drift simulation were run from `/tmp` and from in-memory copies; nothing
in the checkout was modified.
