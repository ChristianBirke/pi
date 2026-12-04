# Opt-in GPT-OSS reasoning

Implemented locally for pinned Pi 1.8.0 (`867444aa64f64a5dd69efe74a620530fa5fd37ea`). Defaults, saved catalog, T3 settings and active workers are unchanged. The saved [readiness report](research/reasoning-readiness-20261204/report.md) remains evidence, not runtime configuration.

## Fresh-process control

Choose an effort deliberately on a new standalone process:

```sh
./local/pi-cloud --model gpt-oss:20b --cloud-reasoning low
./local/pi-cloud --model gpt-oss:120b --cloud-reasoning high --cloud-profile coding
```

Prompts in these sessions use hosted inference. Starting a fresh session with `--no-session` avoids restoring saved thinking state. `--cloud-reasoning=medium` is equivalent to the two-argument form. Omit the option for the original generated configuration and behavior, including existing `--thinking` forwarding. There is no environment-driven activation.

Only exact `gpt-oss:20b` and `gpt-oss:120b` entries change in an opted-in process. Both must exist in the saved catalog. The option requires one of them as the startup model; the current DeepSeek default plus a global reasoning request is rejected. Specify `--model` explicitly unless a separately chosen saved default is eligible. Missing, unsupported, malformed or repeated efforts and combining this option with Pi's `--thinking` fail before credential lookup. Values of Pi options and text after `--` are preserved as text. No aliases, publisher/native ladders, arbitrary sampling fields or inference routes are added.

The private model entries use `reasoning:true`, OpenAI compatibility with `supportsReasoningEffort:true` and `thinkingFormat:openai`, and an explicit map exposing only Low/Medium/High. Off, Minimal, Xhigh and Max map to null. The conflicting baseline `samplingParams.think:false` is omitted only on these two entries. Their canonical request field is `reasoning_effort:low|medium|high`. All other entries retain the baseline `reasoning:false`, `think:false` and inherited effort suppression. Their hosted controls are **unknown**; baseline `think:false` is not proof of disabled reasoning. GPT-OSS itself always reasons according to the documented contract.

## Requested versus effective state

Private `settings.json` uses supported `modelThinkingLevels["ollama-cloud/<exact-id>"]` entries for both eligible models. No global thinking default is installed. Fresh sessions start at the requested level, including Low, rather than silently accepting Pi's Medium fallback. Switching into either eligible model uses its per-model setting; switching to an ineligible model clamps to Off. Deliberate later Pi/T3 thinking changes may update those private session defaults.

Restored sessions have precedence over per-model defaults. Pi may clamp an unsupported restored/requested level upward or downward: Off/Minimal become Low and Xhigh/Max become High on these GPT-OSS entries. Those four levels are hidden choices, not supported launcher values. This implementation preserves Pi's restoration and switching behavior. It does not force the launcher request over saved state or subsequent user changes. Precedence is about the thinking level only: an explicit `--model` overrides the restored session's model (sdk.ts:223-231 restores the session model only when no model option was given), so a saved gpt-oss:120b session replayed with `--model gpt-oss:20b` runs on 20b. Restored sessions without a saved thinking entry use Pi's fixed default (`medium`), not the per-model map default; with `--cloud-reasoning` set, `get_state` then reports `medium` until a level is set (replay-tests group A7).

Private `reasoning-plan.json` records `requestedLevel`, `expectedFreshLevel`, model support labels and `effectiveLevel:null` until observed. Startup stderr distinguishes the requested/fresh default from restored/current state. Use RPC `get_state` after startup, model switching, restore or `set_thinking_level` to observe `thinkingLevel`; the latter command's success alone does not establish the effective level. The no-inference RPC tests report requested and effective values separately. Source fixtures also assert unsupported-level clamping and exact emitted effort.

## Output policy remains independent

`--cloud-profile legacy|coding|long|max` continues to select response allowances/reserves independently. MAX output does not select High reasoning. All four profiles work with all three allowed efforts; no catalog or model selection changes occur. Pi's remaining-context clamp and the existing direct-host routing guard remain active.

Reasoning consumes the shared completion allowance and leaves less room for a visible answer and tool output. Hosted accounting confirms this: the service folds reasoning into `completion_tokens` and exposes reasoning content only as message-level `reasoning` text (no separate usage counter) — see the [verification batch](research/verification-20261204/VALIDATION.md). Synthetic accounting tests remain not-hosted-billing validation. There is no separate reasoning token cap, guaranteed answer length, cost cap or latency/quality ladder. Built-in summaries still share the model's response allowance and may use its reasoning controls. See [BUDGET-POLICY.md](BUDGET-POLICY.md) for reserve assumptions and summary limitations.

## Validation and adoption boundary

Run without credentials or inference:

```sh
python3 -m unittest discover -s local/cloud -p 'test_*.py' -v
PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin npm run check
```

The tests use actual generated metadata/settings, pinned source schema validation, fake request transport, isolated captured shipped T3 descriptor functions, and disposable **built** Pi RPC processes with temporary homes, scrubbed environments and a CI stub key. They send inventory/state/model/thinking commands only. Research evidence files are read without rewriting them. No `/login`, real credential access, cloud request, upstream rebuild or active-worker inspection is needed.

Hosted effort acceptance/semantics on both exact IDs are now verified for the three exposed efforts with one bounded batch ([verification 20261204](research/verification-20261204/VALIDATION.md)): `reasoning_effort` low/medium/high accepted on `gpt-oss:20b`, high on `gpt-oss:120b`; reasoning content present and effort-dependent; reasoning folded into `completion_tokens` (no separate usage counter); baseline `think:false` without effort accepted while GPT-OSS still reasons. Still untested: answer quality/latency per effort, restored-session integration, `120b` baseline control, and actual T3 UI adoption. The RPC tests exercise the same clamp through explicit commands; they do not replay a saved real session. Paid checks beyond this batch need a separately approved budget. No T3 launchArgs registration, refresh/reload/restart or process replacement was performed. Parent activation must choose model and effort deliberately at an idle boundary and prove a new process adopted the metadata and effective state; a new thread alone may reuse an old process. Generic Pi and active workers must remain intact.

Rollback for future launches: omit `--cloud-reasoning`. Private files disappear at launcher exit. Let existing workers finish; do not edit their temporary settings to apply or undo this policy.
