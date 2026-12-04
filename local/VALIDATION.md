# Validation, 2026-12-04

- Upstream: `https://github.com/earendil-works/pi.git`, tag `v1.8.0`, HEAD `867444aa64f64a5dd69efe74a620530fa5fd37ea`.
- Tools: Node `/opt/homebrew/bin/node` v25.2.1, npm 11.6.2, Python 3.12.8. T3 environment reports server 0.1.13, macOS arm64.
- `npm ci --ignore-scripts`: exit 0, 342 packages added. No dependency lifecycle scripts run.
- `npm run build`: exit 0; all root build packages completed; coding-agent bundle produced 91 files, 9.7 MiB.
- `./local/pi --version`: exit 0, `1.8.0`. `./local/pi --help`: exit 0 (unauthenticated-model warning expected).
- `env PATH=/opt/homebrew/opt/node@20/bin:/usr/bin:/bin ./local/pi --version`: exit 0, `1.8.0`.
- `python3 local/check-rpc.py`: exit 0. Real child process accepted `get_state`, `get_available_models` (0 models), `get_commands` (0 with discovery disabled), then exited 0 on stdin EOF.
- `python3 local/check-rpc.py --model-task`: exit 1 after successful inventory checks, with `No configured default model is available. Log into Pi first.` No prompt submitted and no model charge incurred.
- `npm run check`: exit 0; Biome checked 2874 files, no fixes applied; pinned dependencies, runtime imports, TS imports, entry graphs, install lock, TypeScript, example TypeScript, browser smoke checks passed.
- `bash -n local/pi local/setup local/runtime.sh`: exit 0.
- No full model-backed task or native T3 Pi worker was run: authentication is the remaining blocker. No full test suite was run.
- Live T3 discovery after the binary-path change reports `Provider is not authenticated.` The previous CLI startup failure is resolved. `canRunChildTask` and `canRunCrossProviderChildTask` remain false until authenticated.
- T3 project readback confirms repository identity `github.com/earendil-works/pi` and all four saved actions; project default model remains unset.

## Diagnosis

`~/.bun/bin/pi` points to `~/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js`, installed version 1.8.0. T3's shell cache prepends `/opt/homebrew/opt/node@20/bin`. Running the installed CLI with that PATH reproduces Node 20.19.4's `SyntaxError: The requested module 'node:module' does not provide an export named 'enableCompileCache'`. Pi's official minimum is Node 22.19. The local wrapper selects supported Node for Pi only. The T3 Pi setting `config.binaryPath` was confirmed against the installed provider settings schema before applying it to the JSON settings file; no T3 database was modified directly.

Pi's `~/.pi/agent/auth.json` has no provider entries and no provider API-key environment variables are present. `pi auth check --provider openai-codex --json --no-refresh`, invoked with supported Node, returns `credentials_not_configured`. Existing Codex authentication does not establish Pi authentication.

## Upstream dependency notices

The pinned upstream install reports 4 high-severity audit entries (`ws`, `miniflare`, `wrangler`, `@cloudflare/vitest-plugin`), zero critical entries. These are advisory propagation entries, not evidence of exploitation. Dependencies and lockfile were preserved; no automatic audit fix was applied. Review upstream upgrades before exposing optional server/test tooling.

npm 11.6.2 warns about upstream `min-release-age` / `min-release-age-exclude` config keys and the p3/p4 application workspaces' Node >=26.3.1 engine requirements (outside this CLI setup); install, build and checks still exit 0. These warnings remain. Raw command logs and audit JSON are in `/tmp/145-pi-{install,build,check}.log` and `/tmp/145-pi-audit.json` for this session; those temporary files are not durable project artifacts.
