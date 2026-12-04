# Bounded hosted verification — 2026-12-04

Parent-approved small verification batch (7 direct probes + 1 follow-up = 8 calls, ~5–8 call scope). Direct endpoint
probes only; no launcher process launched, no worker restarted, no T3 change, no upstream
edit. The single credential is read via 1Password by the run wrapper and passed to the
runner as argv; it is never printed, logged or persisted. Raw model output is not
persisted except a ≤140-char sample for the small completions.

Probes and what each establishes (acceptance ≠ generation; generation ≠ measured maximum):

| ID | Request shape | Establishes |
| --- | --- | --- |
| A1 | `deepseek-v4-pro:0813`, `max_tokens 393216`, stream, close early | The third DeepSeek ID's raised-budget acceptance (prior evidence covered Flash base alias only) |
| A2 | `deepseek-v4.1-flash:1017`, `max_tokens 393216`, stream, close early | The dated Flash alias raises with its base alias |
| B1 | `gpt-oss:20b`, `reasoning_effort low`, 256 cap | Hosted accepts/reports the canonical effort field, small effort run |
| B2 | `gpt-oss:20b`, `reasoning_effort high`, 256 cap | Effort semantics: reasoning accounting differs from low |
| B3 | `gpt-oss:120b`, `reasoning_effort high`, 256 cap | The 120b entry accepts the effort field |
| B4 | `gpt-oss:20b`, baseline `think:false`, no effort field | Baseline compatibility is preserved on these entries |
| B5 (follow-up rerun 12:08:38) | `gpt-oss:20b`, `reasoning_effort medium`, 256 cap | All three **exposed** launcher efforts verified hosted (medium sat between low/high) |
| C1 | `deepseek-v4.1-flash`, `max_tokens 131072` (current live allowance), stream, abort after ~6,000 chars or 50 s | The configured non-MAX allowance is accepted AND actually generates well beyond small caps |

Results: `results.json` (sanitized). Interpretation and limits are recorded in
`VALIDATION.md` in this directory and summarized in [../../VALIDATION.md](../../VALIDATION.md).

Known limits: per-request acceptance/billing accounting stays provider-side; an aborted
stream may return no usage; these probes do not measure full-length generation at
393,216 (that would be an expensive campaign, explicitly out of scope here).
