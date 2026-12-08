# Ollama Cloud workers

Use the **Pi · Ollama Cloud** T3 provider instance (`pi-ollama-cloud`). Its Pi sub-provider is `ollama-cloud`, using `openai-completions` at `https://ollama.com/v1`. The default is **deepseek-v4.1-flash**. Codex remains the orchestrator. The original `Pi` instance and `local/pi` remain generic upstream launchers.

Activation of one opt-in per additive T3 instance (profiles, summary, reasoning) is documented in [ACTIVATION.md](ACTIVATION.md); the baseline below is unchanged.

## Change the model

In T3, select **Pi · Ollama Cloud** and choose a named **Ollama Cloud · …** model in the model picker. Its full ID is, for example, `ollama-cloud/deepseek-v4.1-flash`, `ollama-cloud/glm-5.4`, `ollama-cloud/kimi-k2.7-code`, or `ollama-cloud/gpt-oss:120b`. T3's `default` entry follows the catalog's default on a new launch. A named T3 selection takes precedence over that default. Running workers keep their selected model until changed or restarted.

From the project directory, list or change the default for future CLI launches and T3 workers using `default`:

```sh
python3 local/cloud/cloud.py list
python3 local/cloud/cloud.py set-default glm-5.4
```

The command validates the ID before writing atomically. It rejects local names, other providers, and gateway aliases such as `deepseek-v4.1-flash:cloud`. Use actual hosted IDs, including real size/version tags such as `gpt-oss:120b`.

For one CLI run:

```sh
./local/pi-cloud --model glm-5.4 -p 'Say hello in one sentence.'
```

Or open `./local/pi-cloud` in a real terminal and use `/model`. Interactive changes affect that run only; use `set-default` for a persistent default. In noninteractive shells use print or RPC mode. CLI sessions persist under `~/.local/state/pi-ollama-cloud/sessions`; T3 may supply its own session path.

## Refresh models

Run the saved project action **Refresh Ollama Cloud models**, or:

```sh
python3 local/cloud/cloud.py refresh
python3 local/cloud/cloud.py register-t3
```

Refresh reads `https://ollama.com/api/tags`, retaining models that advertise both `completion` and `tools`. For each hosted ID it reads the corresponding cloud manifest and config blob from `registry.ollama.ai`, verifies the remote host/model, and saves the exact integer `context_length` as `contextWindow`, with immutable `contextSource` and `contextManifest` URLs. It never discovers local Ollama models. Register updates this dedicated instance's picker entries and preserves other providers. Refresh leaves an existing catalog untouched on failure, including missing context metadata or a retired default. In that case select another existing hosted default, then refresh again. Restart or refresh the provider in T3 if its picker has not updated yet. No inference credits are consumed by catalog/RPC checks.

Context changes require no `register-t3` or application restart. Each newly launched Pi process gets a private `models.json` from the saved catalog. Existing processes retain their startup snapshot, including when T3 reuses a process for another session. T3 reads context limits from Pi RPC model metadata; picker registrations contain only IDs and names. Let active workers finish before replacing their process to adopt updated limits. See [CONTEXT-LIMITS.md](CONTEXT-LIMITS.md) for all values and sources.

## Explicit response profiles

The default launch is unchanged. For a deliberately new process, opt into `--cloud-profile coding`, `long`, or `max`. Coding allows up to 65,536 tokens; long preserves the current per-model allowance; MAX offers the documented, digest-bound DeepSeek 393,216 candidate and preserves other allowances. Opt-in profiles generate per-model compaction reserves from Pi's exact clamp plus planned tool growth and retained history. MAX is a request allowance, not enabled high reasoning or proven full-length generation. Built-in summaries still share the selected model allowance — unless you add `--cloud-summary on` (8,192 tokens per classified summary request) or `--cloud-summary N` (1..8,192), which bounds only Pi's own compaction/branch-summary hook calls with fail-closed cancellation; ordinary turns are untouched. See [summary-policy/README.md](summary-policy/README.md) and [BUDGET-POLICY.md](BUDGET-POLICY.md) for the design, safety decisions and limits.

Preview plans without credentials or inference:

```sh
python3 local/cloud/cloud.py plan-budget --profile max --input-tokens 524288
python3 local/cloud/cloud.py plan-budget --profile long --model gpt-oss:20b
python3 local/cloud/cloud.py plan-budget --profile summary
```

Summary is planner-only; the launcher rejects it because pinned Pi has no separate summary output setting. Numeric planner overrides are staged and do not alter launcher defaults. See [BUDGET-POLICY.md](BUDGET-POLICY.md) for precise controls, evidence, constraints, limitations, activation and rollback. No T3 instance flags or active-worker settings were changed; a new thread can reuse an existing process.

## Explicit GPT-OSS reasoning

For a deliberately fresh process, use `./local/pi-cloud --model gpt-oss:20b --cloud-reasoning low` (or exact `gpt-oss:120b`, effort `medium` or `high`). Only these two entries expose reasoning controls. The option requires an eligible startup model and rejects conflicting `--thinking`; invalid choices fail before key access. Per-model defaults preserve switching, while restored state can override/clamp the requested effort. Inspect RPC `get_state` for the effective level. Other models and default launches retain baseline behavior; their hosted reasoning controls remain unknown. Output profiles are independent: MAX output does not mean High reasoning. See [REASONING-POLICY.md](REASONING-POLICY.md) for fresh-process controls, accounting limits, validation and pending hosted checks. No T3 activation or active-worker replacement was performed.

## Credentials

The launcher resolves the API key in process through 1Password first (B-34a):

- **One exact reference, one read.** `OLLAMA_OP_REF` defaults to `op://Private/Ollama API Key/credential`. There is no second-field fallback. Each `op read` has a 12-second timeout, and a locked 1Password produces a clear "Unlock 1Password" error (op's own stderr is never shown).
- **No key for probes.** `--version`/`--help`, RPC status and discovery (`get_state`, `get_available_models`, `set_model`, …), `list`, `variants` and `plan-budget` never call `op`. This covers T3's 5-minute provider health checks for all six `pi-ollama-cloud*` instances.
- **Lazy, once per process.** RPC sessions resolve the key on the first `prompt`/`steer`/`follow_up`/`compact` (or the first time Pi itself needs it), then keep it in memory. Print/TTY launches always infer, so they resolve once at start.
- Manual `op signin` is attempted only in a human terminal. RPC never prompts for terminal input.
- `OLLAMA_API_KEY` is a fallback; CI uses it without calling 1Password.

How the key reaches Pi: `models.json` sets the provider `apiKey` to a Pi `!command` (`key-client.py`) that reads one line from a private FIFO (`broker/key.fifo`, mode 0600 in the 0700 temporary agent directory). The launcher's `KeyBroker` answers that FIFO from memory, so the key is never written to disk, the child environment or the generated configuration. Pi only runs the command when a request needs authentication. Auth/model/settings files live in that private temporary directory and are removed after exit. Existing application credential stores are not read or copied. RPC/print output redacts the resolved key and provider HTTP errors are reduced to safe status messages.

```sh
python3 local/cloud/cloud.py key-check
python3 local/cloud/check-rpc.py
python3 -m unittest discover -s local/cloud -p 'test_*.py' -v   # test_key_access.py proves zero op calls for probes
```

`key-check` only proves that a key is available. These optional live checks consume a small amount of account usage:

```sh
python3 local/cloud/cloud.py smoke
python3 local/cloud/cloud.py smoke-pi
```

The first tests a short cloud completion, an echo function call, and tool-result replay. The second runs the real Pi agent with only its read tool against a temporary marker file, then verifies the final answer and model identity. Both passed during setup; see [VALIDATION.md](VALIDATION.md).

## Cloud-only boundary

Every launch creates a configuration containing only the hosted Ollama provider. Ambient AI credentials, custom agent-directory overrides, Node preload settings, proxies, and Ollama host overrides are excluded from the worker environment. Project extension/resource discovery is disabled. Only T3's explicitly supplied session bridge extension is allowed. CLI configuration/auth/provider overrides are rejected, and the RPC adapter rejects model switches outside the hosted allowlist.

A Node fetch guard checks the exact inference host/path and model in each request, including requests from restored sessions. Redirects fail closed. Only the exact T3 per-session MCP bridge endpoint is separately allowed for tools. A request failure is returned to the worker; no alternative model or local inference route is attempted. This is inference routing policy, not an operating-system sandbox: Pi tools and the trusted T3 bridge retain their normal file/command capabilities. Adding arbitrary provider/extension integrations requires a separate review of this policy.

The catalog advertises tool support. Only the default was inference-tested during setup. Context limits use exact hosted registry metadata, not rounded library-page labels or publisher architecture maxima. Baseline response budgets use the lower of 131,072 tokens and each model's verified API output ceiling: 65,536 for nemotron-3-ultra/super and 131,072 for the other 24 models. All 26 budgets were accepted by the live API. These are operating budgets, not measured generation maxima. Pi reduces them when the conversation leaves less context room. Text input remains unchanged. See [OUTPUT-LIMITS.md](OUTPUT-LIMITS.md) and its sanitized evidence snapshot.

Refresh preserves verified output budgets only while the model ID and immutable registry config URL match. New or changed models receive the conservative 8,192-token budget until separately verified. Refresh never probes inference endpoints. New Pi processes pick up output changes; active processes retain their startup configuration. Ollama usage billing is not represented by Pi's default zero cost counters. Baseline launches request `think: false`; the service may still return reasoning. Explicit GPT-OSS reasoning launches omit that conflicting field only for the two eligible entries. Model support, limits, and entitlements can change.

## Configuration and rollback

T3 0.1.10's shipped Pi settings schema supports `binaryPath`, `launchArgs`, and `customModels`; model entries use `slug` and `name`. Setup adds `providerInstances.pi-ollama-cloud` to `~/.t3/userdata/settings.json`, with the binary path pointing to `local/pi-cloud`. The original settings snapshot is `~/.t3/caches/145-pi-cloud/settings.before-cloud.json` (0600). No database files are edited. Remove only the `pi-ollama-cloud` instance and the five cloud actions to roll back; a whole-file restore could overwrite newer preferences.

The implementation adds no dependencies and changes no upstream packages. No commit, push, or PR was made. Native T3 delegation passed with `providerInstanceId: pi-ollama-cloud`, executed model `ollama-cloud/deepseek-v4.1-flash`, and result `CLOUD_WORKER_OK`. The worker inherited the orchestration scratch workspace and read this project's README by absolute path; local `delegate_task` rejects `target.projectId`. Launching from the registered project itself was not separately tested. See [VALIDATION.md](VALIDATION.md).

Official sources verified on 2026-12-04: [direct cloud OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility), [cloud overview](https://docs.ollama.com/cloud), and [hosted model catalog](https://ollama.com/api/tags). Pi configuration and CLI/RPC behavior were checked against this checkout's v1.8.0 docs and running binary.
