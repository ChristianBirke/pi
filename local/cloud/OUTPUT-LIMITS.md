# Ollama Cloud output budgets

Checked 2026-12-04T10:17:10.931096+00:00; configured budgets accepted 2026-12-04T10:18:43.346142+00:00.

The previous configuration limited every response to 8,192 tokens. The new operating budget is the lower of 131,072 tokens and the served per-model API ceiling. It gives room for reasoning, code, and tool calls without routinely allowing million-token single responses. This is a chosen operating budget, not a claim that every model can generate its API's entire advertised allowance.

## Evidence

For every model, an authenticated request to https://ollama.com/v1/chat/completions with max_tokens=2147483647 received HTTP 400 and a numeric maximum-output-tokens error. Only the numeric limit, model ID, endpoint, method and check time were saved in [output-limits.json](output-limits.json); no credentials or provider bodies were retained.

A second short streaming request at each configured budget returned HTTP 200. Streams were closed immediately; these tests prove request-budget acceptance, not full-length generation. They can consume a small amount of account usage. Source: the served Ollama API validation, not a third-party model catalog.

Ollama's [GLM-5.4 model page](https://ollama.com/library/glm-5.4) documents 128K output, while its live API validation reported 1,048,576. The configured budget stays at 131,072. Similar API ceilings should not be treated as measured generation capabilities.

| Model | Old budget | API-reported ceiling | Configured budget | Acceptance |
| --- | ---: | ---: | ---: | --- |
| beam | 8,192 | 131,072 | 131,072 | HTTP 200 |
| deepseek-v4-pro:0813 | 8,192 | 393,216 | 131,072 | HTTP 200 |
| deepseek-v4.1-flash | 8,192 | 393,216 | 131,072 | HTTP 200 |
| deepseek-v4.1-flash:1017 | 8,192 | 393,216 | 131,072 | HTTP 200 |
| ergo | 8,192 | 131,072 | 131,072 | HTTP 200 |
| gemma4:31b | 8,192 | 262,144 | 131,072 | HTTP 200 |
| glm-5.2 | 8,192 | 131,072 | 131,072 | HTTP 200 |
| glm-5.3 | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| glm-5.3-flash | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| glm-5.4 | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| gpt-oss:120b | 8,192 | 131,072 | 131,072 | HTTP 200 |
| gpt-oss:20b | 8,192 | 131,072 | 131,072 | HTTP 200 |
| hy4 | 8,192 | 131,072 | 131,072 | HTTP 200 |
| inkling-2-small | 8,192 | 131,072 | 131,072 | HTTP 200 |
| kimi-k2.6 | 8,192 | 262,144 | 131,072 | HTTP 200 |
| kimi-k2.7-code | 8,192 | 262,144 | 131,072 | HTTP 200 |
| kimi-k3 | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| kimi-k3.1-pro | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| mimo-v2.6-flash | 8,192 | 131,072 | 131,072 | HTTP 200 |
| mimo-v2.6-pro | 8,192 | 131,072 | 131,072 | HTTP 200 |
| minimax-m3 | 8,192 | 131,072 | 131,072 | HTTP 200 |
| minimax-m3.1-flash | 8,192 | 524,288 | 131,072 | HTTP 200 |
| mistral-large-4 | 8,192 | 262,144 | 131,072 | HTTP 200 |
| muse-spark-open | 8,192 | 1,048,576 | 131,072 | HTTP 200 |
| nemotron-3-super | 8,192 | 65,536 | 65,536 | HTTP 200 |
| nemotron-3-ultra | 8,192 | 65,536 | 65,536 | HTTP 200 |

## Pi behavior

The launcher passes each catalog maxTokens to Pi. Pi's existing buildBaseOptions()/clampMaxTokensToContext() in packages/ai/src/api/simple-options.ts reduces the output budget to the remaining context room, including a safety margin. No upstream change is needed. Thinking and answer tokens can share the completion budget. A larger allowance does not force the model to generate that many tokens.

Catalog refresh preserves verified output budgets only for the same model ID and immutable registry config URL. New models or changed configs receive the original conservative 8,192 budget until verified. Routine refresh performs no inference. Rechecking the live output ceiling is a separate authenticated validation task.

## Generation evidence

Acceptance values are request ceilings, not generation guarantees (see Pi behavior above). A first bounded generation check ([verification 20261204](research/verification-20261204/VALIDATION.md)) confirms sustained generation at a configured allowance: `deepseek-v4.1-flash` streamed 1,631 chunks / 6,008 chars in 9.5 s at `max_tokens 131072` before a deliberate abort, with no instant truncation or error. Also confirmed: all three evidence-bound DeepSeek IDs begin streaming at `max_tokens 393216` (acceptance only). Full-length generation, generation checks for other models and exact billing accounting remain unmeasured.

## Application and validation

New Pi processes receive the budgets immediately. Existing T3/Pi processes keep their startup snapshot, including sessions reusing an existing process. No registration/reload/restart was performed. Wait for active workers to finish before restarting T3 normally if existing workers need the new values. Models and defaults are unchanged.

17 offline tests passed. Separate real Pi RPC exposed all 26 configured budgets and context limits, the direct cloud endpoint and existing default, and passed hosted model switching/rejection. Only that disposable validation process changed models.

`npm run check` passed with Homebrew Node v25.2.1, with no fixes applied. Existing npm warnings for min-release-age and min-release-age-exclude remain.

Backups: backups/output-limits-20261204/. Modified cloud.py, catalog.json, test_cloud.py, check-rpc.py, README.md, VALIDATION.md. Added OUTPUT-LIMITS.md and output-limits.json. No dependencies or tracked upstream files changed; no commit.

