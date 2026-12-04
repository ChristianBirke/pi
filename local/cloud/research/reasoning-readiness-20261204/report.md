# Reasoning controls and documented DeepSeek MAX readiness

> **Status update 2026-12-04** (superseded items only; evidence below unchanged): hosted effort acceptance/semantics for the exposed GPT-OSS levels are now verified — [verification](../verification-20261204/VALIDATION.md) and offline restore/replay coverage in [replay-tests](../../replay-tests/VALIDATION.md) (207 checks: restore clamping, effective-vs-requested levels, baseline parity). Still untested: per-effort answer quality/latency, T3 UI adoption.

Assessment: 2026-12-04. **Stage a two-model GPT-OSS reasoning allowlist; expose only Low, Medium and High. DeepSeek 393,216 MAX can be staged offline as an explicit allowance, but its hosted validation is incomplete. Neither recommendation changes defaults or existing workers.**

This assessment performed zero inference requests and zero credential/auth-store reads. It wrote only this directory. No catalog, launcher, settings, dependencies, upstream source, running process, routing guard or StudioPilot state was changed. The implementation worker's evolving configuration was not used as historical evidence.

## Evidence boundary

The transferred baseline is `../maximal-limits-20261204/{report.md,matrix.json,hosted-results.json,public-evidence.json}`. All four were read/parsed; their hashes and selected exact model evidence are in [provenance.json](provenance.json). Baseline metadata was `reasoning:false`, `samplingParams:{think:false}`, `supportsReasoningEffort:false`; requested budgets were 131,072 except the two Nemotron models at 65,536. These are transferred facts, not a claim about the concurrent worker's current files.

Ten inspected upstream source files match commit `867444aa64f64a5dd69efe74a620530fa5fd37ea` byte-for-byte, checked with `git show`. That is Pi 1.8.0. Installed T3 source was read from its ASAR at `apps/server/dist/server-B8LwMtOy.mjs`, without starting/reloading the app. The transferred inventory identifies T3 0.1.13, build `bc0f04da94f6`; the new bounded excerpt is [t3-source-c9c6d8d121.json](t3-source-c9c6d8d121.json).

Evidence levels remain distinct: documented API contract, accepted request, completed short generation, useful control semantics, and measured maximum generation are different claims. This assessment adds offline schema/payload/descriptor evidence only.

## Model decision

| Hosted IDs | Controls safe to stage | Readiness / limitation |
| --- | --- | --- |
| `gpt-oss:20b`, `gpt-oss:120b` | `reasoning_effort: low/medium/high`; hide Off/Minimal/Xhigh/Max | Official Ollama documentation and offline exact mappings support implementation. No hosted effort probes were performed or inherited. |
| `deepseek-v4-pro:0813`, `deepseek-v4.1-flash`, `deepseek-v4.1-flash:1017` | No effort ladder yet; independently stage output MAX=393,216 | Publisher controls do not establish Ollama-hosted controls. One elevated allowance has header-only acceptance; two remain unknown. |
| Remaining hosted models, including GLM | No new named effort, boolean toggle, or reasoning-token budget | Thinking capability alone is insufficient. Publisher ladders and model architecture do not establish Ollama wire semantics. |

Official sources checked on **2026-12-04**:

- [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility): direct cloud access and both effort field forms are documented. Unsupported names may resolve to defaults; aliases vary. GPT-OSS cannot disable thinking, and `none` maps to Low. Use one canonical field rather than relying on precedence between fields.
- [Ollama GPT-OSS model page](https://ollama.com/library/gpt-oss): documents Low/Medium/High for both model sizes. This corroborates the allowlist without testing service behavior for either hosted ID.
- [Ollama thinking controls](https://docs.ollama.com/capabilities/thinking): `/api/show` is the documented model-control discovery mechanism. False can mean the lowest supported level for always-on models. No `/api/show`, native inference API, or authenticated endpoint was called here.
- [DeepSeek model table](https://api-docs.deepseek.com/quick_start/pricing/): names V4.1-Flash-1017 and V4-Pro-0813 and documents maximum output of 384K. This is publisher evidence; its prices, quotas and wire controls do not establish Ollama account behavior. The exact proposed 393,216 is independently corroborated by the transferred Ollama numeric ceiling evidence.

Do not newly impose `think:false` on an always-on model or label it “reasoning disabled.” For untouched unverified models, preserve the transferred policy during this narrow change, hide unsupported controls and state that reasoning may still occur. A separate opt-in provider-default mode should **omit** `think` and effort fields, rather than inventing an Off/Max setting. Removing baseline `think:false` changes possible behavior/usage and needs its own validation; it is not silently bundled into this proposal.

The direct-v1 documentation lists effort controls, while top-level `think` is documented for the native API. Therefore the baseline's emitted `think:false` is **not proof that this OpenAI-compatible route honored a low/off request**. Native false semantics cannot establish hosted-v1 behavior, and neither its precedence nor its effect was tested here.

## Exact pinned Pi mapping and smallest patch

Use the existing model metadata mechanism, not a custom extension or upstream edit. This follows the sibling `packages/ai/catalog/reasoning.ts:getEffortThinkingLevelMap`, which makes unsupported entries null. The complete reviewable proposal is [recommendation.json](recommendation.json); [fixture-models.json](fixture-models.json) is a schema-valid disposable example, **not an installation file**.

In launcher-generated metadata, for the two exact GPT-OSS IDs only:

```json
{
  "reasoning": true,
  "thinkingLevelMap": {
    "off": null, "minimal": null,
    "low": "low", "medium": "medium", "high": "high",
    "xhigh": null, "max": null
  },
  "compat": {
    "supportsStore": false,
    "supportsDeveloperRole": false,
    "maxTokensField": "max_tokens",
    "supportsReasoningEffort": true,
    "thinkingFormat": "openai"
  }
}
```

Omit the baseline `samplingParams.think` for those entries. Also reject conflicting reasoning keys in any future free-form sampling input: Pi merges sampling last, so it can override named request fields. Do not send both `think:false` and `reasoning_effort:high`; the offline conflict fixture proves Pi would emit both, but does not establish server precedence. Preserve the existing endpoint/model guard and explicit `max_tokens`; no route or provider fallback is needed.

Exact source locations at the pinned commit (paths relative to project root):

| Source | Relevant behavior |
| --- | --- |
| `packages/coding-agent/src/core/model-config.ts:49` | `ModelDefinitionSchema` accepts `reasoning`, `thinkingLevelMap`, compatibility and per-level sampling fields in models.json. The map belongs in model metadata, not settings.json. |
| `packages/ai/src/providers/model-schema.ts:28` | String map value supplies the provider value; null hides a level. |
| `packages/ai/src/models.ts:1318` | Nonreasoning models support only Off; omitted entries Off through High remain offered on reasoning models. Xhigh/Max require explicit entries. |
| `packages/ai/src/models.ts:1329` | Unsupported requests clamp upward to an available level, then downward if needed. Off/Minimal become Low; Xhigh/Max become High with the proposed map. They are not exposed as valid choices. |
| `packages/ai/src/api/openai-completions.ts:652` | `streamSimple` clamps the requested Pi level; Off becomes undefined effort. |
| `packages/ai/src/api/openai-completions.ts:888` | OpenAI format emits `reasoning_effort` for reasoning models only when supported. A configured string for Off can be emitted; our null hides it instead. |
| `packages/ai/src/api/openai-completions.ts:922` and `api/simple-options.ts:37` | Sampling merges after named fields, with model defaults, per-level values, then request overrides. |
| `packages/coding-agent/src/core/sdk.ts:253`, `core/defaults.ts:3` | Session level comes from explicit/restored/per-model/global settings; upstream fallback is Medium, then clamped. Enabling metadata can thus change future GPT-OSS requests from baseline behavior to explicit Medium even without a settings edit. |
| `packages/coding-agent/src/modes/rpc/rpc-mode.ts:506` / `:515` | Inventory uses runtime available snapshot; `set_thinking_level` invokes session clamping. Its success response does not return the effective level; follow with `get_state` in a later authorized disposable RPC check. |

Activation must be deliberate. If the parent wants the lowest documented reasoning intensity, stage a per-model Low setting for **new GPT-OSS sessions** alongside metadata, rather than assuming Pi's Medium fallback preserves behavior. Baseline-equivalent intensity cannot be promised because the old hosted field effect is unknown. That is a reviewed activation choice, not something applied here. Restored sessions may carry Off and clamp it to Low.

No `thinking_token_budget`, native `think` value, publisher `thinking:{type:...}`, OpenRouter nested format or Z.ai format is necessary for GPT-OSS. Pi can produce those other forms, but their existence does not establish compatibility with Ollama. A per-level sampling workaround is more complex than the native effort map and gives no advantage for this allowlist.

## T3 propagation and offline verification

Shipped source section `packages/provider-pi/src/server/modelCapabilities.ts`, retained in the ASAR excerpt, derives a Thinking descriptor from RPC model `reasoning` plus `thinkingLevelMap`. Its null/omitted-level rules match Pi. It does not derive options from the catalog's generic “thinking” capability. `thinkingDescriptor` exposes exact level IDs and marks a default only when a state level is supplied. An inactive model's descriptor need not contain a default.

The transferred `t3-source-643021e454.json` also retains discovery and selection: `get_available_models` feeds `piModelCapabilities`; selection sends `set_model`, then a changed `thinking` option sends `set_thinking_level`. T3 remembers baseline thinking for inherited selections. These paths support metadata-driven integration, not arbitrary output sliders. Existing processes retain startup model snapshots; no reload was attempted.

Run the retained fixture from the project root:

```sh
/opt/homebrew/bin/node --experimental-strip-types local/cloud/research/reasoning-readiness-20261204/offline-readiness.mjs
python3 local/cloud/research/reasoning-readiness-20261204/capture-provenance.py
```

**PASS: 29 fake requests**, schema validation through actual `ModelConfig.load`, two GPT-OSS sizes across all seven Pi levels plus unspecified effort, transferred baseline suppression, conflicting fields, unverified GLM behavior, and three DeepSeek IDs at three synthetic occupancies. Assertions check direct URL, exact effort, absence of conflicting fields in the proposal, `max_tokens` clamping, tool declaration retention and synthetic reasoning parsing. A global fetch trap blocks accidental default transport; each inference uses an in-memory fake transport and a dummy key.

Actual shipped T3 level/descriptor functions execute in an isolated VM against those candidate models: exactly Low/Medium/High; Off/Max defaults clamp to Low/High; unverified model has no descriptor. Only unrelated external object/capability helpers are supplied by the fixture. The bounded source and hash are retained. **This is not a real RPC launch, T3 discovery refresh, UI test, tool-replay generation or hosted semantic test.** A first run reached descriptor extraction but failed on a snapshot filename typo; that fixture typo was corrected and the complete rerun passed.

## DeepSeek 393,216 opt-in MAX

All three transferred rows have registry context 1,048,576, API-reported output ceiling 393,216 and baseline configured allowance 131,072. Their publisher output documentation supports investigating the increase. Offline requests with 393,216 retain Pi's existing clamp: low/50% synthetic occupancy allows the whole allowance; 90% occupancy reduces it. These tests do not send large prompts.

| Exact hosted ID | Existing elevated allowance evidence | Remaining gap |
| --- | --- | --- |
| `deepseek-v4.1-flash` | 2026-12-04 10:26:41 UTC: HTTP 200 at 393,216; client closed after headers; zero text, no usage or finish reason | Completion, cancellation, effective cap and useful long generation unknown. |
| `deepseek-v4.1-flash:1017` | No elevated acceptance observation | Even acceptance remains unknown for this served ID. |
| `deepseek-v4-pro:0813` | No elevated acceptance observation | Even acceptance remains unknown for this served ID. |

The Flash IDs share an immutable registry config digest in transferred public evidence. That proves shared metadata, not equivalent request handling, entitlement, routing, cancellation or inference. Pro has distinct metadata. Do not mark the latter two validated from the Flash request or a common ceiling error.

Stage output policy independently from reasoning policy: exact three-ID MAX allowlist, requested allowance 393,216, explicit opt-in, unchanged default, service ceiling provenance, remaining-context clamp. An unknown/changed immutable identity should fail closed for promotion and retain the established conservative refresh behavior. Do not automatically promote all API ceilings or make MAX synonymous with highest reasoning effort.

Retain the conflicting field evidence from `hosted-results.json`: Ergo's `max_tokens:8` ended with Length but reported 16 completion tokens; `max_completion_tokens:8` ended normally with 377. This is one model, not blanket field behavior. It supports retaining `max_tokens` and warns that requested counts are not proven exact billing caps. None of the three DeepSeek models has a measured maximum generated length.

## Small next validation, with explicit exposure

No hosted plan below was executed. Obtain a concrete inference budget before running it; no hidden retries or automatic model sweep.

1. **Small effort-path check:** GPT-OSS-20b at Low/Medium/High, one completed request each; GPT-OSS-120b at High, one request. Input at most 256 estimated tokens/request; `max_tokens:512`; retries zero; finite 30-second client deadline. Planned request allowance: at most 2,048 completion + approximately 1,024 input tokens, subject to service accounting. Use a short deterministic answer request; collect status, finish reason, usage, reasoning/final presence and elapsed time. Stop on the first error, missing final/usage, or unexplained count excess. This establishes short-path compatibility, not a statistically verified effort/quality ladder. There is no need to run all six size/level pairs initially.
2. **Optional small DeepSeek completion check:** one request per exact ID, `max_tokens:1024`, input at most 256 estimated tokens, retries zero, finite 30-second deadline. Planned allowance 3,072 completion + approximately 768 input tokens. This tests each ID's short completion route; it does **not** validate the elevated MAX field. Keep it separate from effort work.
3. **Elevated acceptance is not a tiny hard-budget test:** the smallest missing set is two requests, one Pro and one dated Flash, at `max_tokens:393216`, tiny final-answer prompt, closed after headers as in the inherited probe. Such closure has no demonstrated server-side cancellation guarantee. Worst-case requested allowance is 786,432 completion tokens across the pair; actual charge is unknown. Do not present this as capped at a few hundred tokens. Run one at a time only with explicit approval of that exposure, or an account-side enforceable spending limit whose behavior has been verified. Under a strict small hard budget, leave elevated acceptance pending instead.

Only after acceptance, a separately budgeted long-generation study could establish effective length and usefulness; it is not required for offline staging and is intentionally outside this readiness task. Header-only acceptance cannot validate 384K generation. A fresh disposable RPC check can later use generated candidate metadata and a nonsecret dummy auth fixture to verify snapshot preservation and `get_state` clamping, without using the credential-resolving production checker. Actual T3 adoption remains a future-process integration check.

Blockers are therefore explicit: unverified hosted effort behavior for both GPT-OSS IDs, unknown effort metadata for other models, two missing elevated DeepSeek acceptance checks, no completed long-output evidence, and no confirmed hard cost/cancellation boundary for high-allowance requests. The offline implementation design is ready; hosted capability claims remain limited to the evidence above.
