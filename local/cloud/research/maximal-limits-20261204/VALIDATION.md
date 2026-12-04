# Research validation, 2026-12-04

- Live metadata: 26/26 immutable registry configs and manifests match catalog context/digests; 26/26 model pages fetched; tools+completion IDs match current hosted tags.
- Source probe: PASS, 133 fake requests across all models and five occupancies plus three termination cases. No network/inference.
- Fresh launcher RPC: PASS all contexts/budgets, provider/endpoint, default, hosted selection and invalid selection rejection. No inference; disposable process only.
- Hosted probes: exactly 3 requests, 2 models. Flash accepted max_tokens=393216 and was closed after headers. Ergo max_tokens=8 reported 16 completion tokens and length; max_completion_tokens=8 reported 377 and stop. No generation maximum or quality claim follows. Completed usage 172 prompt + 393 completion; Flash usage/actual charges unknown. See hosted-results.json.
- `validate-artifacts.py`: PASS 26 rows, 11 proposed changes, JSON/Python syntax, stable source hashes, secret-pattern scan. This scan is a bounded pattern check, not a proof against every secret format.
- Root check: supported Node v25.2.1, exit 0, no Biome fixes; existing npm min-release-age warnings remain. Initial old-Node run failed on node:sqlite recognition; no dependency changes.
- Root tracked diff: empty. No live integration/config/default/worker edits, restart, commit, push, PR, extra agent, or StudioPilot/Live action.

No-inference artifact check:

```sh
/opt/homebrew/bin/node local/cloud/research/maximal-limits-20261204/offline-probe.mjs
python3 local/cloud/research/maximal-limits-20261204/build-matrix.py
python3 local/cloud/research/maximal-limits-20261204/validate-artifacts.py
```

`collect-public.py` contacts public metadata only. `check-rpc.py` lives in the maintained integration and resolves the shared credential without inference. `hosted-probe.py` performs paid inference and is intentionally excluded above. `inspect-t3.py` reads shipped ASAR code; retained t3-source files contain only relevant excerpts. No broad account/config/log capture was performed.
