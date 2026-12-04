# Pi harness in T3

For the current **cloud-only Ollama worker** connection, use **Pi · Ollama Cloud** (`pi-ollama-cloud`) or `./local/pi-cloud`. Default: `deepseek-v4.1-flash`; 26 hosted models are selectable in T3. Authentication and a real Pi tool loop passed. See [cloud setup and changing models](cloud/README.md) and [cloud validation](cloud/VALIDATION.md). Fresh standalone cloud processes can opt into GPT-OSS Low/Medium/High with `--model gpt-oss:20b --cloud-reasoning low`; see [reasoning controls and limits](cloud/REASONING-POLICY.md). Defaults and active workers are unchanged. The generic Pi setup below is retained separately.

This directory adds local setup to the upstream [Pi v1.8.0 checkout](https://github.com/earendil-works/pi/tree/v1.8.0). The root README and packages remain upstream. Source revision: `867444aa64f64a5dd69efe74a620530fa5fd37ea`, branch `local/pi-1.8.0` (shallow checkout).

## Use

From the project directory:

```sh
./local/pi --version
./local/pi
python3 local/check-rpc.py
```

The T3 project has saved actions **Pi terminal**, **Pi RPC check**, **Pi default model check**, and **Pi install and build**. The first opens Pi's interactive CLI in the project terminal. It is separate from selecting Pi as the provider of a T3 thread.

Node >=22.19 is required. The launcher tries `PI_NODE`, Homebrew Node, `/usr/local/bin/node`, and PATH Node; it selects the first supported executable. It preserves the caller's working directory. Rebuild the pinned checkout with:

```sh
./local/setup
```

Setup uses `npm ci --ignore-scripts`, followed by the upstream `npm run build`, version validation, and an RPC check. It requires network access to install dependencies and hydrate upstream model data. Use upstream `npm run build:offline` after hydration if an offline rebuild is needed. No self-update runs automatically.

## Authentication and native T3 threads

T3 now starts this checkout through `local/pi`. Live T3 discovery changed from **Pi CLI is installed but failed to run** to **Provider is not authenticated**. Pi has no configured credentials or available models, so native Pi workers remain unavailable until login.

Run `./local/pi`, then `/login` and select your provider. Pi supports the OpenAI Codex subscription login, among others. This machine's Codex CLI has an existing account credential file, but Pi uses its own authentication store; those credentials were neither transferred nor printed. No model or provider default was chosen by this setup. After login, use `/model` if Pi needs a default selection, then run:

```sh
python3 local/check-rpc.py --model-task
```

This uses the existing Pi default model and checks for `PI_OK`, with tools and extension discovery disabled. It does not choose a different model. Once it passes, refresh Pi in T3's provider settings and select **Pi / Pi default** for a new worker or project thread. The orchestrator can then target provider instance `pi`, model `default`. Keep the orchestrator's current provider unchanged unless requested.

Pi extensions, skills, prompt templates, MCP integrations, and tools execute in the Pi worker or Pi terminal. They do not automatically become tools in an existing Codex thread. Project-local resources need trust approval in Pi; the verification script ignores them so it can check protocol startup without executing project extensions. No additional extensions or MCP servers were installed.

## Machine configuration and rollback

The only global setting changed is `providerInstances.pi.config.binaryPath` in `~/.t3/userdata/settings.json`, pointing to this checkout's `local/pi`. T3 loaded it live; no restart was required. The previous Pi config had no binary path. The original settings backup is `~/.t3/caches/145-pi-setup/settings.before-pi.json` (private mode 0600). To undo only this setup's provider change, remove the Pi `config.binaryPath` field in T3 settings; restoring the whole backup could overwrite later preferences.

The existing global `~/.bun/bin/pi` symlink and `.zshrc` remain unchanged. Bare `pi` can still fail when that shell selects Node 20; use the project launcher. Moving or deleting this checkout requires updating T3's Pi binary path. This path is machine-local, not a portable T3 project setting. Saved actions use relative paths.

The setup leaves its local additions uncommitted. Commit them before creating dependent worktrees if they must be available there. No remote push or PR was made. See [VALIDATION.md](VALIDATION.md) for results and limitations, and [the upstream RPC guide](../packages/coding-agent/docs/rpc.md) and [provider guide](../packages/coding-agent/docs/providers.md) for the interface.
