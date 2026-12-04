# Maximal usable Ollama Cloud limits in this T3 integration

> **Status update 2026-12-04** (superseded items only; evidence below unchanged): [verification](../verification-20261204/VALIDATION.md) confirms DeepSeek MAX acceptance (HTTP 200 + stream start at 393,216) now on ALL three evidence-bound IDs including Pro/:0813 and the dated :1017 alias; GPT-OSS `reasoning_effort` low/medium/high accepted hosted on both entries with reasoning folded into `completion_tokens`; and the configured 131,072 flash allowance generates sustained output. Full-length 393,216 generation and long-context quality remain unmeasured.

Research date: 2026-12-04. Pi 1.8.0, checkout `867444aa64f64a5dd69efe74a620530fa5fd37ea`; installed T3 **0.1.13**, build `bc0f04da94f6`. The maintained setup notes' 0.1.10 schema description is older than the installed app; the relevant fields remain supported in 0.1.13.

**The largest justified immediate output increase is DeepSeek: 131,072 → 393,216 requested tokens, subject to remaining context. The larger API ceilings on other models are request envelopes, not proof of useful generation. Improving response room and exposing verified thinking controls matters more than simply raising every catalog number.**

No live defaults, catalog entries, T3 settings, active workers, upstream/package files, StudioPilot files, or Live state were changed. No commit, push, PR, extra agent, or successor thread. Only this research directory was written. The working tree began with untracked `ORCHESTRATION.md` and `local/`; those were preserved.

## Evidence and how to read the numbers

The machine-readable [matrix.json](matrix.json) covers **every current hosted tools+completion model**, 26 at collection time. It includes immutable context sources, output-ceiling provenance, configured budget, published output maximum where found, DEFAULT and MAX profiles, thinking evidence, unknown service limits, and effective budgets at 25%, 50%, 75%, 90% and 98% estimated input occupancy. [matrix.md](matrix.md) is the complete compact table. [proposed-settings.json](proposed-settings.json) is a reviewable settings/change plan, **not an input to apply wholesale**.

Evidence layers are deliberately separate:

1. **Architecture/publisher claim:** the model's design or publisher API capability. A publisher's API quota, tokenizer, or maximum does not automatically apply to Ollama hosting.
2. **Registry-served context C:** exact `context_length` from each hosted config blob. All 26 blobs and current manifests were fetched again; SHA-256 digests, values, and catalog identities match. Live tags still contain the same 26 models. This is served metadata, not a 26-model full-context inference benchmark.
3. **API validation ceiling S:** previous same-day numeric HTTP 400 evidence in `local/cloud/output-limits.json`, timestamp 10:17:10 UTC. All configured budgets previously received separate short-stream HTTP 200 responses. Those 52 requests were performed before this research; they were not repeated here.
4. **Configured/requested budget B:** a chosen upper allowance. Pi may reduce it before sending. HTTP 200 proves acceptance only; it does not prove generation to B or quality at C.
5. **Actually observed output:** this research measured only short probes, not a generation maximum. No model has a measured maximum generated length in the matrix. `null` means unknown, not zero.
6. **Useful context:** accurate retrieval, instruction adherence, code consistency and reliable tool loops at a given occupancy. None of those claims was validated across the catalog.

Public registry/model-page captures, hashes and times are in [public-evidence.json](public-evidence.json) and `public/`. All sources below were checked live on 2026-12-04 unless a prior same-day probe is explicitly identified. No account plan, per-model entitlement, RPM/TPM, concurrency quota, service timeout or maximum stream duration was inferred. Pi's zero cost counters do not establish free inference.

## Findings by model and proposed profiles

DEFAULT below is a **policy recommendation**, not a reduction applied to the user's maximal-capability setup: allow 65,536 tokens for ordinary turns, usually plan around a 32,768 response target, and opt into MAX for long answers/reasoning. A generous allowance does not itself force generation; the reasons for a lower default are runaway/latency exposure and bounded continuation, not a claim that the service charges for unused allowance.

MAX uses the API envelope unless a smaller published generation maximum creates a known contradiction. For models with no independently documented output maximum, MAX is explicitly an **experimental request-envelope profile**, not a confirmed generation capability. Keep that status visible when offering it. The separate `experimentalApiEnvelope` field retains every API ceiling, including the GLM million-token allowances, so nothing is silently relabeled as a model limit.

| Models (full IDs in matrix) | Proposed MAX requested B | Why / evidence strength |
| --- | ---: | --- |
| DeepSeek V4-Pro-0813 and both V4.1-Flash IDs | 393,216 | Publisher says 384K, API reports 393,216; fresh Flash HTTP 200 at this budget. Pro/dated alias raised-budget acceptance still pending. |
| GLM-5.3, GLM-5.3-Flash, GLM-5.4 | 131,072 | Published 128K conflicts with API 1,048,576. Retain 128K policy; expose 1,048,576 only as an experimental allowance with no established benefit. |
| Gemma4:31b, Kimi-K2.6, Kimi-K2.7-Code, Mistral-Large-4 | 262,144 | API envelope; independent actual generation maximum not established. Shared context particularly constrains the 256K models. |
| Kimi-K3, Kimi-K3.1-Pro, Muse-Spark-Open | 1,048,576 | API envelope only; full response cannot fit beside nonempty input under Pi's shared-window clamp. Long generation is untested. |
| MiniMax-M3.1-Flash | 524,288 | API envelope only, exact served context 1,000,000. Long generation is untested. |
| Nemotron-3-Super / Ultra | 65,536 | Served API ceiling; no output gain from raising the catalog. Registry C is 262,144 despite 1M architecture prose. |
| Beam, Ergo, GLM-5.2, both GPT-OSS sizes, HY4, Inkling-2-Small, both MiMo-V2.6, MiniMax-M3 | 131,072 | Current budget already reaches API ceiling. For GPT-OSS, C itself is 131,072, so actual output must be smaller. |

The current 131,072 cap is below S on **14 models**: three DeepSeek, three GLM with documented contradictions, four 262K-envelope models, three 1M-envelope models, and MiniMax-M3.1-Flash. The proposed MAX plan increases **11** entries while retaining the documented GLM cap. Of those increases, only the three DeepSeek entries have corroborating publisher output documentation in this research; the other eight remain experimental. The untagged/dated Flash aliases share their registry config digest but remain separate served IDs and matrix rows.

### Contradictions and rounding

- [Z.ai GLM-5.3](https://docs.z.ai/guides/llm/glm-5.3), [GLM-5.3-Flash](https://docs.z.ai/guides/llm/glm-5.3-flash), and [GLM-5.4](https://docs.z.ai/guides/llm/glm-5.4) each document 128K output; Ollama's GLM-5.4 page agrees. The million-token error ceiling is likely a permissive request-validation boundary, but its implementation/reason is unknown. It is not evidence that these weights produce useful million-token answers.
- [DeepSeek's current model table](https://api-docs.deepseek.com/quick_start/pricing/) identifies V4.1-Flash-1017 and V4-Pro-0813 and specifies 384K maximum output. This supports investigating the 3× allowance. Its prices and concurrency values describe DeepSeek's own service, not this account's Ollama contract.
- [Ergo](https://ollama.com/library/ergo) and [GLM-5.2](https://docs.z.ai/guides/llm/glm-5.2) document 128K; the API ceiling matches the binary interpretation used by the current policy. [GPT-OSS-120b](https://developers.openai.com/api/docs/models/gpt-oss-120b) and [20b](https://developers.openai.com/api/docs/models/gpt-oss-20b) explicitly list 131,072 context and output.
- The [Gemma 4 model card](https://gemma.ai/models/gemma-4/model-card/) establishes up to 256K context, not a separately verified Ollama 256K generation maximum. [Mistral Large 4](https://docs.mistral.ai/models/mistral-large-4) documents 1M context; no separate generation maximum was established here.
- `K`/`M` prose is not an exact integer. The matrix preserves labels separately. The profile uses 128K=131,072 and 384K=393,216 as policy interpretations corroborated by the API, not as a claim about publisher notation. MiniMax-M3 is **512,000**, MiniMax-M3.1-Flash **1,000,000**; many other models are **1,048,576**. Do not normalize these to one rounded number.
- Nemotron architecture pages advertise 1M while hosted config is 262,144. MiniMax-M3 prose says up to 1M with 512K minimum while hosted config is 512,000. Use the hosted integers until service evidence changes. Local `num_ctx` cannot enlarge the hosted service and is not a knob in this integration.

## Complete effective token path

### 1. Hosted service and API protocol

This integration uses only `https://ollama.com/v1/chat/completions`, provider `ollama-cloud`, API `openai-completions`. [Ollama's compatibility documentation](https://docs.ollama.com/api/openai-compatibility) explicitly supports direct cloud access, `max_tokens`, streaming usage, tools and reasoning effort. It does not list `max_completion_tokens` for Chat Completions.

The hosted bound is service-controlled; registry metadata and numeric error validation expose parts of it. Account usage/rate limits may bind before architectural limits. [Usage documentation](https://docs.ollama.com/cloud/usage) directs billing checks to the account usage/balance APIs; these were not called, and the task's direct-v1 inference boundary was kept.

The API is stateless for this Chat Completions path: Pi sends the selected system/history/tool declarations/results again. Neither T3 process reuse nor a model's KV-cache design gives the client unlimited context or a portable continuation handle. Stable prefixes may help service-managed caching, but no cache retention guarantee or cache-size entitlement was verified for Ollama. Pi's OpenAI-specific prompt-cache-key detection does not automatically enable that field for `ollama.com`.

### 2. Guard, catalog and launcher

`local/cloud/fetch-guard.mjs` permits the exact HTTPS host/path and catalog model IDs, rejects redirects, and separately permits only the exact T3 bridge endpoint. It **does not change output/context values or truncate messages**. Keep this boundary unchanged.

`cloud.py` validates `1 <= maxTokens <= contextWindow`, and budgets above 8,192 require served-limit provenance. `pi_config()` copies each C/B into private startup model metadata; it currently sets every model `reasoning:false`, text-only input, `samplingParams:{think:false}`, and compatibility `maxTokensField:'max_tokens'`, `supportsReasoningEffort:false`.

Refresh retains output evidence only for unchanged model ID + immutable config URL. New/changed configs revert to 8,192 pending separate validation. That safety rule is useful; do not make catalog refresh trigger inference. A future profile selector should remain an explicit launcher policy and preserve provenance, model IDs and the cloud-only endpoint. No generic `--max-tokens`, model-config override, alternate agent directory or arbitrary extension bypass is accepted by the current wrapper.

The launcher creates fresh temporary `models.json`, `settings.json`, `auth.json` and policy files per process. Global Pi settings are not reused through the usual agent directory; its generated settings include default/model scope but no compaction/timeout overrides. A real fresh RPC process rechecked all 26 C/B values and routing without inference. This verifies propagation to a **new disposable process**, not a reload of active T3 processes.

### 3. Pi estimate and request clamp

Actual source: `packages/ai/src/api/simple-options.ts`, `utils/estimate.ts`, `api/openai-completions.ts` (source hashes in matrix).

Pinned official source links: [Pi clamp at the installed checkout commit](https://github.com/earendil-works/pi/blob/867444aa64f64a5dd69efe74a620530fa5fd37ea/packages/ai/src/api/simple-options.ts), [custom-model metadata](https://github.com/earendil-works/pi/blob/867444aa64f64a5dd69efe74a620530fa5fd37ea/packages/coding-agent/docs/models.md), [supported settings](https://github.com/earendil-works/pi/blob/867444aa64f64a5dd69efe74a620530fa5fd37ea/packages/coding-agent/docs/settings.md). The local checked-out content supplies the detailed algorithm evidence.

Let I be **Pi's estimated current request occupancy**, not just the user's text. For C>0:

```text
margin = max(4096, ceil(0.15 * I))
room = C - I - margin
if room < 32768:
    room = min(32768, C - I - 4096)
sent max_tokens = min(chosen B, max(1, room))
```

The 15% rule originated as protection against tokenizer differences on OpenRouter but applies here too. The fallback is intentional: it drops the ratio margin near fullness and caps room at 32,768. It is **not a smooth proportional reserve** and can increase output room at the branch boundary. Do not model it as simply `C-I-4096` everywhere. If I already exceeds C, Pi can still send `max_tokens=1`; it does not make the oversized input fit or guarantee a preflight failure.

I uses recent applicable service usage plus estimated trailing messages when available. Without usage, it estimates text at 3.5 characters/token, tool declaration JSON as part of system messages, thinking and tool-call arguments, and image approximations. It does not run each hosted tokenizer. Existing prefix/schema changes and multilingual/code inputs can diverge from estimates. A 15% heuristic is not proof of safety. T3's bridge comments identify a previous-usage/prefix mismatch concern and apply a 32K workaround **only to `openrouter`**, not `ollama-cloud`.

The request builder converts transcript/system/tool history into OpenAI form, sends streaming plus usage, and uses `max_tokens` because of the explicit compatibility setting. `samplingParams` merge last and could overwrite named fields; current `think:false` does not overwrite the clamp. Any future configurable sampling must prohibit `max_tokens`, `max_completion_tokens`, model or routing overrides that would evade the decided budgeting policy.

Concrete source-backed examples (I is simulated estimate, not a real long prompt):

| C / input | Current B → sent | Proposed MAX → sent |
| --- | ---: | ---: |
| DeepSeek C=1,048,576, I=524,288 (50%) | 131,072 → 131,072 | 393,216 → 393,216 |
| DeepSeek I=786,432 (75%) | 131,072 → 131,072 | 393,216 → 144,179 |
| DeepSeek I=943,718 (90%) | 131,072 → 32,768 | 393,216 → 32,768 |
| GPT-OSS C=131,072, I=98,304 (75%) | 131,072 → 28,672 | same |
| GPT-OSS I=117,964 (90%) | 131,072 → 9,012 | same |
| 256K context, I=235,929 (90%) | 131,072 → 22,119 | even B=262,144 → 22,119 |

Therefore a larger output ceiling primarily helps **lower input occupancy**. Even with near-zero input, C=B leaves at least the fixed 4,096 safety reserve unavailable. One cannot maximize both input and output simultaneously in a shared window.

### 4. Reasoning and visible answer

All current catalog models advertise thinking. The launcher deliberately hides Pi reasoning control for every one. `--thinking high` alone cannot fix that: model metadata says reasoning is disabled and the payload still contains `think:false`. `supportsReasoningEffort:false` suppresses the standard effort field. This is an actual integration limitation, independent of B.

[Ollama thinking docs](https://docs.ollama.com/capabilities/thinking) explain that false requests lowest supported behavior where thinking cannot be disabled, and named levels are model-defined. The OpenAI compatibility docs say GPT-OSS cannot disable thinking; `none` maps to low, with low/medium/high supported. Publisher GLM-5.3/Flash/5.4 docs specify always-on reasoning and low/high/max. Do not transfer a publisher's exact wire format to Ollama without validation.

Reasoning, final answer and tool-call generation consume completion capacity; a large budget need not produce a long visible answer. A hard independent hosted reasoning-token cap was not established for any model. Pi supports reasoning budgets and answer-room clamps for compatible providers, but the current Ollama metadata does not enable a verified budget field. Do not invent `thinking_token_budget` support here. Under a shared ceiling, answer room is a scheduling objective rather than a guaranteed separate bucket.

For MAX reasoning, propose enabling **only verified model-specific controls** in `pi_config()` and checking them with fresh RPC + captured requests + bounded hosted probes. Follow Pi's existing model metadata pattern (`reasoning`, `thinkingLevelMap`, verified compatibility fields, optionally per-thinking-level sampling). For GPT-OSS, low/medium/high is documented on the Ollama path. Remove the conflicting global `think:false` if using documented `reasoning_effort`; verify precedence rather than sending both. Other hosted ladders remain unknown until read-only model metadata is available through an authorized path or bounded field tests establish them. No `/api/show` call was made because this task restricted authenticated hosted probes to direct `/v1`.

### 5. Compaction, recovery and continuation

`settings-defaults.ts` enables compaction, reserves 16,384, and keeps roughly 20,000 recent tokens. `shouldCompact()` triggers when estimated occupancy is **greater than C-reserveTokens**. This trigger is independent of model B and the API request clamp. At threshold on a 1M model, output can already have collapsed to about 12,288 with only the fixed margin left. At exact threshold, `>` does not yet trigger.

Compaction has a separate estimator using roughly four characters/token and applicable usage/projected context, so threshold and request estimates are not identical on unmeasured input. Increasing `keepRecentTokens` preserves more verbatim work but makes compaction less effective; keeping entire old tool logs is expensive and usually harms focus. Summaries are lossy. Keep exact decisions, file references and raw artifacts outside the transcript for rereading.

**Important:** `compaction.reserveTokens` is not a summary-output cap. `generateSummaryWithUsage()` ignores its historical reserve parameter and uses model output settings plus the normal request clamp. A million-token MAX model allowance also affects summary generation unless a separate request policy is introduced. Incomplete (`length`) summaries are rejected rather than saved; split-turn compaction can make two summarization calls. This is another reason to separate task output policy from the model's capacity metadata.

Pi recognizes `length` separately from `stop`/`toolUse`; incomplete streams without a required finish reason become errors. A `length` response below the model's desired output allows one bounded compact-and-retry recovery; a response at the desired cap does not automatically authorize unlimited continuation. A very large metadata B with a smaller real generation cap can therefore trigger unnecessary compaction/retry. Do not classify every short length stop as context exhaustion. The error pattern and actual sent B/usage are needed.

For long code/research answers, use numbered artifact sections or complete file/function boundaries, persist them, then request the next missing section with a short checkpoint. That is a new API response with a new input bill and context occupancy; it does not enlarge one response's limit. Validate that tool-call arguments are complete before executing or continuing them. Never concatenate a truncated JSON call blindly. Explicit over-context errors should reduce/retrieve/compact input, not switch endpoints or providers.

### 6. Tool/system overhead and T3

System instructions, tools and their descriptions/schemas, previous assistant reasoning, tool-call arguments, returned content, user messages and summaries all compete for context. `read` and `bash` builtins cap returned text at **2,000 lines / 50 KiB** (read keeps the head with offset continuation, bash keeps the tail and can save the full log). Grep defaults to 100 matches, 500-character match lines and 50 KiB. These are tool visibility limits, not model context limits. Raising C/B does not remove them.

The injected T3 bridge at `~/.t3/caches/pi-t3-mcp-extension.ts` is an additional path: it converts model-facing MCP text/image blocks and uses structured results as text only if no such blocks exist. It has no equivalent universal 50 KiB content cap in that conversion. The 4,000-character `toolInputSummary` cut is an approval-display summary, **not a model-result truncation**. T3 tools/transport can impose their own response limits; those are not catalog limits.

For `openai-completions`, the bridge eagerly activates T3 schemas to prevent undeclared historical tool calls being dropped by gateways. Consequently deferred registration does not imply a small wire tool set here. The exact current schema-token overhead in a real T3 worker was not measured. Do not remove tool declarations as an optimization without preserving this compatibility behavior. Prefer task-specific permitted tool loadouts and measured payload size, pagination, artifact references and targeted results.

Installed T3 source was read directly from its shipped ASAR, without extracting/altering the app. Retained `t3-source-*.json` files identify bundle offsets. Its Pi settings schema exposes `binaryPath`, `launchArgs`, `customModels`; model options are thinking/service-tier descriptors, not an arbitrary max-output slider. `rememberModelContextWindow()` reads C from RPC state/model inventory and feeds session context metadata. UI context capacity is not the selected response B. No further T3-side output clamp was found on the inspected Pi prompt/selection path; the bridge's 32K cap is OpenRouter-only.

T3 can call `new_session`/`switch_session` on an existing Pi RPC connection. That does not rerun this Python launcher or replace its temporary startup catalog snapshot. Even a new thread/session can therefore retain old process metadata. Fresh RPC proves only fresh-process behavior. There is no validated per-worker metadata reload procedure in this setup.

### 7. Time, rate and stream limits

Pi's `httpIdleTimeoutMs` defaults to **300,000 ms**. `sdk.ts` also supplies that value as the provider request timeout unless `retry.provider.timeoutMs` overrides it. HTTP idle timeout, SDK request timeout and a service/T3 turn deadline are distinct. Inspect the SDK's stream behavior before interpreting the request timeout as a guaranteed total generation timer. The OpenAI library's own 10-minute default is superseded on this agent path. Catalog `request_json()` uses 45 seconds for its own calls; that is not the Pi streaming agent timeout. The bridge has a 10-second startup catalog handshake deadline, not a 10-second inference cap. T3's **separate text-generation helper** has a 180-second timeout in shipped code; that must not be generalized to interactive Pi agent turns.

Finite larger timeouts can help slow prefill/reasoning once verified. They do not raise C/S or account quotas. Do not disable all timeouts as a default. Monitor stalled streams, throughput and finish reason separately. [Ollama errors](https://docs.ollama.com/api/errors) distinguish 400/429/5xx and warn that streams can fail after HTTP 200 (the documentation's NDJSON example is for the native API; this integration consumes OpenAI SSE). Status 200 alone never proves a completed answer. Service rate/timeout/stream constraints remain unknown per model.

## Validation performed and inference exposure

- Public read-only collection: live tags, **26 immutable configs + 26 manifests + 26 model pages**, all successful; digests/context/catalog IDs match. Collection uses four concurrent HTTP requests at most and no inference/authentication.
- Actual Pi source offline: **26 models × five occupancies + three finish tests = 133 fake transport requests**. Passed clamp equality, chosen `max_tokens`, absence of `max_completion_tokens` and reasoning effort, `think:false`, tool declaration preservation, stop/length/incomplete SSE handling. Synthetic usage represents occupancy; large prompts were not sent or synthesized. This proves source behavior, not service quality, actual long-context tokenization or complete T3 overhead.
- Fresh real launcher RPC: all 26 C/B metadata values, only direct cloud endpoint/provider, default, hosted switch and invalid-model rejection passed. Zero inference. Only the disposable checker switched models and was terminated normally.
- **Three authenticated hosted requests** using the existing shared key through the maintained credential resolver, key in memory only, direct `https://ollama.com/v1` only:

| Model / field | Requested | Observed | Interpretation |
| --- | ---: | --- | --- |
| deepseek-v4.1-flash / max_tokens | 393,216 | HTTP 200, closed after headers, no received output | Raised allowance accepted; no generation/quality measurement. |
| ergo / max_tokens | 8 | HTTP 200, `length`, reported 16 completion / 86 prompt tokens | Field affects termination, but observed usage exceeds requested 8. Rounding/minimum/accounting cause unknown. Do not promise byte-exact or hard token billing enforcement. |
| ergo / max_completion_tokens | 8 | HTTP 200, `stop`, reported 377 completion / 86 prompt tokens | Not an enforced eight-token ceiling on this route. Keep explicit max_tokens; no blanket claim about every model's alias behavior. |

Two completed probes report **172 prompt + 393 completion = 565 tokens**. Flash cancellation has no returned usage; actual server generation/cancellation and total charge are unknown. Request payloads were small. The high allowance did not bound actual exposure in theory; prompt demanded only 100 integers and the client closed at headers. Other probes used a 20-second socket/time check and ~1,024 received-character stop bound; a socket read can extend the overall wall bound and one chunk may cross the character bound. Closing a stream does not prove immediate server-side cancellation. No 1M output generation or 26-model expensive sweep was run.

Sanitized results: [offline-results.json](offline-results.json), [hosted-results.json](hosted-results.json). The latter contains statuses/counts/usage only, no provider text, prompt secrets or credentials. Existing baseline tests are identified separately and not claimed as new research inference.

## Ranked implementation-ready recommendations

| Priority / proposed change | Gain | Tradeoff / compatibility | Verify / rollback |
| --- | --- | --- | --- |
| 1. Separate immutable service capacity from DEFAULT/MAX per-task output policy in launcher-generated metadata/request options | Preserves all capability while controlling summary/tool-turn exposure; makes current cap visibly a policy | Requires local launcher policy code and schema; Pi/T3 do not currently expose an arbitrary output option | Generate disposable configs; offline request captures at occupied contexts; fresh RPC; revert only profile code/owned catalog fields, drain processes |
| 2. Offer documented DeepSeek 393,216 MAX | Up to 3× request budget at low occupancy; 50% occupancy can use all of it | Longer reasoning/output latency and usage; alias/Pro elevated acceptance not rechecked | Bounded elevated-budget probes on remaining IDs, then staged long-generation tests; restore prior per-model B=131,072 |
| 3. Reserve response room based on task before tool results arrive | Avoids 128K budget shrinking to 12K at compaction threshold; preserves long coherent output | Earlier compaction sacrifices raw history and costs a summary call | Offline threshold/clamp + tool-growth traces, short agent-loop fixtures, then retrieval checks; restore generated compaction overrides |
| 4. Expose verified hosted reasoning levels per model | Enables maximum reasoning for hard coding/research; removes universal lowest/off behavior | More latency and completion usage; effort names/always-on differences; answer may shrink | RPC descriptors + payload assertions; short hosted on/off/level tests; restore reasoning:false/think:false |
| 5. Tier experimental MAX allowances for eight models; retain documented GLM 128K default/MAX | Removes arbitrary 128K request cap where API permits; keeps evidence uncertainty visible | No proven useful generation gain; repeated length-recovery risk; input room often dominates | One acceptance probe/model then staged generation budget; stop on length plateau/no quality gain; restore previous B |
| 6. Measure current request/system/tool overhead and keep logs/artifacts paged | More usable context for actual repository/research content | Requires careful loadout compatibility; eager T3 schema behavior is intentional | Compare sanitized payload/schema token estimates and task success, not just fewer bytes; restore loadout/result policy |
| 7. Separate summary budgets, continuation checkpoints and finite long-task timeout policy | Prevents MAX output settings affecting every summary and enables controlled long responses | Requires code for per-request behavior; timeout tuning cannot defeat service quota | Simulated slow SSE/drop/length fixtures, summary persistence checks, bounded hosted task; remove overrides |

Concrete settings plan is in `proposed-settings.json`. It lists all changed MAX values and supported per-model Pi compaction settings keyed by exact `ollama-cloud/<id>`. The DEFAULT example targets 32,768 ordinary response tokens under a 65,536 allowance, with 16,384 prospective tool-result growth, retaining ~32,768 recent tokens. These are explicit operating choices, not discovered model facts. This file must be merged into launcher generation deliberately; changing a global Pi settings file will not configure its private agent directory. No wrapper override or unsupported T3 setting should be used.

For a task requiring Q tokens of response and T prospective input growth, derive an initial input target under the existing ratio rule:

```text
I_after_tools <= floor((C - Q) / 1.15)
reserveTokens >= C - floor((C - Q) / 1.15) + T
```

Also check the fixed 4,096 margin and the exact fallback branch. This is planning under an estimate, not a tokenizer guarantee. For C=1,048,576 and Q=131,072 with no tool growth, reserve is about 250,747, substantially above 16,384. For Q=393,216, reserve is about 478,698. If Q approaches C, the task must use little input or smaller chunks; blindly setting reserveTokens=B can trigger constant compaction. Before final long generation, explicitly reclaim enough input room and use a persisted retrieval/artifact index. Keep a minimum viable retained history/system/tool set and refuse an impossible target clearly.

Dynamic Q, summary-specific caps, pre-tool-growth admission checks, accurate current-prefix accounting, and an ergonomic per-turn MAX selector need **code changes**. Supported Pi compaction/timeout settings can be generated without upstream edits, but passing them through this wrapper still needs local launcher generation changes. C/S, account quotas, service tokenizer/generation implementation and backend caching remain **service-controlled**. Independent hosted reasoning caps and reload-without-process-replacement are **unverified**, not configuration promises.

A later optional optimization is a provider-specific safety-margin policy calibrated against actual Ollama prompt usage. The current 15% rule can withhold about 150K tokens near a million-token window before its fallback activates. Reducing it could reclaim input/output room, but only after measuring code, multilingual text, tool schemas and changed prefixes across representative models. Keep a fixed floor and fail clearly on over-limit input; do not remove the margin based on request acceptance alone. This needs code and tokenizer-error evidence, not a local `num_ctx` setting.

## Future benchmark plan with budgets and stop conditions

These are proposals, not jobs started. Approve an explicit account spend/token budget before broad long-generation/context tests. Use current Ollama model-page prices and actual usage, not Pi's zero counters or another publisher's prices. For any test, estimated charge = uncached_input/1M × input_rate + cached_input/1M × cache_rate + completion/1M × output_rate; reasoning may be included in completion accounting. Record returned usage and account billing when authorized.

| Tier | Scope / upper token plan | Time estimate and cost illustration | Stop conditions |
| --- | --- | --- | --- |
| 0, no inference | Rerun public collector, source probe, disposable RPC, static profile generation | Seconds to a few minutes; zero hosted inference | Catalog identity/digest drift, unexpected endpoint/model or live writes |
| 1, field/effort compatibility | Up to 3 tiny requests per selected model; 128–512 completion cap; start with 3 representative models, then extend only if needed | Usually minutes; <=4,608 requested completion tokens for 9 requests, but caps/accounting need validation. Cost from each model's live rates, not a fixed account promise | 400/429, ignored control, inconsistent finish reason, response cap not respected, client watchdog |
| 2, useful context | Three representatives, 32K/128K/256K input (skip impossible cases), two seeds; <=18 requests, ~2.5M planned input + <=18K output with 1K answer budgets | At 0.3/1.2 USD per million, illustrative ~$0.77 without cache; at 1.4/4.4, ~$3.58. These rates are examples visible on Ollama pages today, not applicable to all models. ~10–45 min, highly load-dependent | Failed literal retrieval, lost required constraint, hallucinated path/citation, repeated overflow, account budget reached |
| 3, generation quality | One selected model, 8K → 32K → 64K desired structured output; then 128K only if useful. Never jump to 1M | First three stages <=106,496 desired output; 128K brings <=237,568. At $4.40/M, output alone about $1.05 through 128K; reasoning/input/retries add cost. 237K output at assumed 20–100 tok/s is ~40–198 min, **not measured throughput** | Missing/duplicated sections, invalid code, repeated EOS before target, no gain over chunked output, latency/cost cap |
| 4, exceptional capacity | One model/task only, explicit new budget; compare 25/50/75/90% occupancy, real tool schemas, multilingual/code input and long loop checkpoints | Price/time per captured task and measured prefill/decode, potentially hours; no exhaustive 26×1M campaign | Quality regressions, retrieval plateau, stalled stream, cost cap, two similar failures; preserve partial artifacts and stop |

Use answerable synthetic repositories with exact expected file paths/symbol relationships, hidden facts at beginning/middle/end, contradictory obsolete/current facts, and a required structured answer with citations. Measure literal recall, cross-file reasoning, instruction retention, successful edits/tests, actual prompt/completion/reasoning usage, time to first token, throughput, finish reason and complete tool-call arguments. A single needle pass or HTTP 200 does not establish useful 1M context. Compare compaction/retrieval against full stuffing at equal task budget. Repeat seeds only when it will resolve an uncertainty; no automatic expensive sweep.

## Activation and rollback plan that preserves running threads

1. Review the proposed local launcher/profile changes and provenance first; do not edit active temporary model snapshots. Back up only the owned local integration files being changed, never credentials/settings stores wholesale.
2. Validate new generated configs offline, then use a **new disposable launcher process** for RPC. Verify every ID/C/B, selected profile, exact endpoint, reasoning descriptors and a captured request budget. Existing active processes remain untouched.
3. Let active T3 work finish and persist its sessions/artifacts. A new T3 session is insufficient evidence of a new process. No safe per-worker reload is currently validated.
4. At a convenient idle boundary, restart T3 normally if existing managed workers must adopt new launcher metadata. Resume saved threads and confirm RPC/UI model context and bounded request behavior. Do not restart during live tasks. The user has not authorized a restart in this assignment.
5. Roll back only the profile/launcher/catalog fields introduced by the eventual implementation. Wait for in-flight work to finish, then replace processes at the same idle boundary. Do not restore an entire historical T3 settings file or lose newer provider preferences.

## Reproduction and limitations

From the project root (all output stays in this owned directory):

```sh
python3 local/cloud/research/maximal-limits-20261204/collect-public.py
/opt/homebrew/bin/node local/cloud/research/maximal-limits-20261204/offline-probe.mjs
python3 local/cloud/check-rpc.py
python3 local/cloud/research/maximal-limits-20261204/build-matrix.py
```

The RPC checker resolves credentials but performs no inference. `hosted-probe.py` is a **separate paid-inference reproduction**; do not include it in routine no-inference checks. It performs the three requests described above. No keys/config copies are part of these artifacts. Source imports avoid relying on rebuilt `dist/`; the real launcher uses the existing built Pi binary as maintained by the setup. Source/binary parity of every internal algorithm was not independently rebuilt in this research; fresh RPC matches limits but does not prove every built function equals source. No package/dependency/source implementation changed.

Final checks: artifact consistency validator PASS (all 26 models, 11 proposed MAX increases, JSON/Python syntax, source hashes and secret-pattern scan); actual source offline probe PASS; fresh RPC PASS. `PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check` exited 0, Biome reported 2,874 files and no fixes. Existing npm warnings about `min-release-age` / `min-release-age-exclude` remain; no dependencies/config were changed to suppress them. The initial check with the shell's older Node failed to recognize `node:sqlite`; the supported Homebrew Node v25.2.1 rerun passed. No `npm test` or full vitest suite was run. Root `git diff --stat` remained empty; untracked integration files were preserved. These checks do not expand the inference/quality evidence described above.

Remaining gaps: independent output/reasoning maxima for most models; full-length generation for every model; precise hosted token-accounting cause for Ergo's 8→16 result; named hosted thinking ladders beyond documented GPT-OSS behavior; raised-budget acceptance for proposed non-Flash entries; actual T3 schema/prefix token overhead; model-specific over-context handling/truncation; account quotas/rates/billing; long stream total deadlines; reliable per-worker reload; useful long-context quality. The older `CONTEXT-LIMITS.md` still contains an 8,192-output historical paragraph; the newer `OUTPUT-LIMITS.md`, catalog and RPC establish the current B values. No report here treats that stale paragraph as current configuration.
