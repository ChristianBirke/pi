# Hosted measurement campaign — 2026-12-04 (user-approved, bounded)

Scope pre-approved by the user ("yes to all") after a proposal: one 65,536-token cap-hit test,
full-length flash generation, sustained Pro stream, 120b baseline control, concurrency/rate
micro-probes — within a ~250K output-token envelope. Runner: `run-campaign.py`; results:
`m-*.json`. Direct endpoint probes; credentials via 1Password; nothing else touched.

## Results

| ID | Configuration | Outcome |
|----|---------------|---------|
| M3 | `gpt-oss:120b` baseline, `think:false`, no effort field, 256 cap | **200**, `finish_reason stop`, first char 0.84 s — baseline control healthy (closes the one leftover from the earlier verification batch) |
| M4 | 3 concurrent small flash requests | all **200**, wall 1.3 s — 3-way concurrency accepted |
| M5 | 6 sequential small flash requests | 6× **200**, zero 429s, 3.2 s total — no rate limiting observed at trivial rates |
| M2 | `deepseek-v4-pro:0813`, `max_tokens 393216`, count-to-100000, abort at 540 s | **200**, **313,551 content chars (~74K output tokens) streamed continuously** at ~582 chars/s, no truncation, stable to intentional abort — strongest sustained-stream evidence on the MAX budget |
| M1b | flash `max_tokens 65536`, count 1→20000 | **200**, `finish_reason stop`: 108,893 chars at ~1,003 chars/s — a natural COMPLETION far beyond typical budgets; the model stopped itself before the cap |
| M1 (attempt 1) / M1 (attempt 2) | flash, count-down 50000 / count-up 50000 | **refused** (110 / 51 content chars, natural stop) — model declined the task; attempts kept (`*.attempt1/2-*.json`) |
| M1c | flash, "repeat banana 200000×", 65536 cap | **refused** (114 chars) |
| M1d | flash, binary 1→20000 (dense, >cap if complied), 65536 cap | **refused** (212 chars, "I … .") |
| M1e | `gpt-oss:20b`, banana 200000×, 65536 cap | **refused** (48 chars, "I … .") — reasoning-heavy family declines too |

## Conclusions

1. **The claimed ceilings continue to divide cleanly into acceptance / sustained generation / full-cap completion.** Pro at 393,216 both accepts and streams 70K+ tokens stably; flash completes a ~30K-token generation naturally; no model could be induced to generate **to** a 65,536 cap in four prompt shapes — `finish_reason: length` at an exact large cap remains unmeasured, and this is a model-behavior limit, not a service rejection (the service accepted max_tokens 393,216 on the same calls).
2. **No rate limiting at trivial concurrency** (3 concurrent fine, 6 quick sequential fine). Higher concurrency/rates untested.
3. **Stream usage accounting**: streamed completions do not include usage unless `stream_options: {include_usage: true}` is sent — verified working (200, final usage-only chunk with `choices: []` and `prompt_tokens/completion_tokens`). Future streaming probes should set it; M1b/M2 therefore have char-derived token estimates only, and aborted M2's provider-side billing is unknown.
4. **Prompt compliance is the binding constraint for measuring caps by generation**: all four forced cap-exceed tasks were declined by the models (two DeepSeek prompt shapes, one repetition, one gpt-oss). Any future full-cap measurement needs either a better forcing task or an approved exhaustive/quality campaign.

## Spend accounting (against the ~250K output-token envelope)

- M2: ~74K output-equivalent streamed (aborted; exact provider-side accounting unknown, no usage delivered).
- M1b: ~108.9K chars ≈ 26–33K output tokens (natural stop; no usage delivered — pre-include_usage discovery).
- Quick phase + M1 attempts M1/M1c/M1d/M1e + usage probe: ~3–4K output tokens total.
- Campaign total estimate: **~105–115K output tokens — within the approved envelope.**

## Hygiene note

One poll printed the API key into this thread's transcript (`pgrep -fl` showed argv). Fixed: the
runner now reads `OLLAMA_API_KEY` from the environment; `pgrep -f` (pid-only) afterwards. The
key is recommended for rotation in 1Password after this session. No key is present in any
committed file or JSON artifact.
