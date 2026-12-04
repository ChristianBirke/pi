# Bounded hosted verification — results (2026-12-04)

Eight direct endpoint probes (`PROBES.md`, run 12:08:20 full batch + 12:08:38 medium-only
rerun). All HTTP 200. No raw error bodies, no credential material recorded. Raw sanitized
data: `results.json`. Charges: five small completions (70 prompt + ≤72 completion tokens
each, per reported usage) plus three streams aborted after ≤6,001 chars of generated
output; the aborted streams returned no usage, so their provider-side accounting is
unknown but bounded by abort time/chars.

## Findings

1. **DeepSeek MAX 393,216 acceptance now covers all three evidence-bound IDs.**
   `deepseek-v4-pro:0813` (A1) and `deepseek-v4.1-flash:1017` (A2) return HTTP 200,
   `text/event-stream`, and begin streaming immediately at `max_tokens 393216` — matching
   the base-alias Flash evidence from the maximal-limits research. This is **acceptance
   and stream start only**; full-length generation at 393,216 remains unmeasured (an
   expensive campaign, deliberately not in scope).
2. **GPT-OSS canonical `reasoning_effort` is accepted by the hosted service on both
   entries, and effort visibly changes reasoning.** `gpt-oss:20b` (B1/B2/B5) and
   `gpt-oss:120b` (B3) accepted low/medium/high; message-level `reasoning` content was
   present in every response (39 / 223 / 258 / 183 chars for low/medium/high on 20b,
   high on 120b — same 70-token prompt). Hosted usage does **not** expose a separate
   reasoning counter: service-accounted reasoning is included in `completion_tokens`
   (22 low → 62 medium → 72 high), consistent with the REASONING-POLICY claim that
   reasoning consumes the shared completion allowance.
3. **Baseline compatibility preserved.** B4 (no effort field, `think:false`) returns 200
   with `finish_reason: stop`; GPT-OSS still emits `reasoning` content at baseline,
   confirming the documented "always reasons" contract and that baseline `think:false`
   is not proof of disabled reasoning.
4. **The configured non-MAX output allowance actually generates.** C1: flash at
   `max_tokens 131072` (the live configured allowance) streamed 1,631 chunks / 6,008
   content chars in 9.5 s (≈150–160 chars/s of generated text) before the deliberate
   abort — no instant truncation to small caps, no error. This is the first measured
   evidence that a large configured allowance produces real sustained generation, though
   not full-length completion.

## Remaining limits

- Acceptance/wire behavior ≠ exact billing: provider-side accounting on aborted streams
  (A1/A2/C1) is unknown; the Ergo `max_completion_tokens` accounting anomaly is unaffected.
- No model other than flash has generation-at-allowance evidence (C1); no long-context
  retrieval/quality benchmark, no full 393,216 generation, no quota/rate-limit data.
- `gpt-oss:20b`/`120b` effort semantics verified for one trivial prompt each; quality,
  latency and restored-session behavior untested. Hosted semantics for ALL other models'
  reasoning controls remain unknown (they are intentionally hidden in the launcher).
