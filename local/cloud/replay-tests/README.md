# Saved-session replay for cloud reasoning and budget profiles

Closes the validation gap recorded in `local/cloud/REASONING-POLICY.md`: *"The RPC tests exercise the
same clamp through explicit commands; they do not replay a saved real session."*

This directory replays **saved Pi 1.8.0 session files** through the **real bundled CLI**
(`packages/coding-agent/dist/bundle/cli.js --mode rpc`) with the **real launcher materialization** and
**no hosted inference**. Every claim below is an observation from that process, not a re-derivation
from the policy modules.

| File | Purpose |
|------|---------|
| `test-replay.mjs` | The replay suite: spawns the CLI per scenario, asserts through RPC, prints a results table |
| `fixtures.mjs` | Builds version-3 `session.jsonl` fixtures (thinking / plain / long / non-GPT-OSS variants) |
| `materialize.py` | Materializes a launcher-equivalent private agent dir by calling `cloud.py`'s own functions |
| `rpc-offline.mjs` | Socket/DNS/TLS-blocking preload that serves canned SSE for the inference endpoint |
| `VALIDATION.md` | Environment, commands, results, divergences, limits, findings |

## Run it

```sh
cd <REPO>/local/cloud/replay-tests
/opt/homebrew/bin/node test-replay.mjs            # ~12 s, 207 checks
/opt/homebrew/bin/node test-replay.mjs --keep     # keep the temp workspace for inspection
/opt/homebrew/bin/node test-replay.mjs --verbose  # echo RPC traffic and child stderr
```

Exit code 0 means every check passed. The runner prints `=== REPLAY RESULTS ===` (one row per check),
`=== GROUP SUMMARY ===`, and a JSON summary line.

The suite is offline by construction and needs no credential: no 1Password, no `OLLAMA_API_KEY`, no
network. Each CLI child gets a throwaway `HOME`, a throwaway agent dir, the stub key `offline-stub`,
and preloads that make any socket, DNS lookup, TLS connect or non-inference `fetch` throw.

Fixtures can be inspected on their own:

```sh
/opt/homebrew/bin/node fixtures.mjs /tmp/pi-fixtures      # writes all variants, prints name<TAB>path
```

## What is asserted

| Group | Claim |
|-------|-------|
| A0 | The replay preload blocks `fetch`, `net.Socket#connect`, `tls.connect` and `dns.lookup` |
| A1 | A saved thinking level is restored for **both** GPT-OSS IDs and clamped exactly as `REASONING-POLICY.md` documents (Off/Minimal→Low, Low/Medium/High kept, Xhigh/Max→High) |
| A2 | `get_state` reports the **effective** level, never the requested one; the request body carries the effective level; saved history keeps the unsupported value |
| A3 | Without `--cloud-reasoning`, a restored GPT-OSS session still gets baseline metadata (`reasoning:false`, `think:false`, no `thinkingLevelMap`, only `off` available) |
| A4 | For a restored long session, the materialized `compaction.modelOverrides` reserve is the operative auto-compaction threshold (legacy/coding/long split on the same 60008-token session) |
| A5 | A restored non-GPT-OSS session (plain or saved-`high`) is byte-for-byte equivalent to a fresh baseline session on every observable field |
| A6 | Mid-session `set_model` uses per-model defaults, hidden levels clamp, `switch_session` restores another saved session's level |
| A7 | A saved session with messages but **no** `thinking_level_change` entry falls back to Pi's `DEFAULT_THINKING_LEVEL` (`medium`), not to `modelThinkingLevels` |

## Guarantees and non-goals

* **Offline only.** Socket, DNS and TLS entry points all throw; the fake transport only answers
  `https://ollama.com/v1/chat/completions` and only from the guard-wrapped preload chain.
* **No worker touched.** Every CLI process is a disposable child of the test, with its own temporary
  agent dir, terminated with `SIGTERM` at the end of its scenario.
* **Nothing outside this directory is written.** Fixtures, agent dirs and captured requests live in a
  `mkdtemp` workspace that is deleted unless `--keep` is passed.
* **Not covered here:** hosted inference semantics, answer quality/latency, T3 UI adoption, the staged
  `--cloud-summary` extension, and the launcher's own RPC gate (`check_rpc()`), which
  `local/cloud/check-rpc.py` already covers.

See `VALIDATION.md` for the exact commands, results table, divergences from `cloud.launch()`, the
limits of what the supported RPC surface can observe, and findings for the parent.
