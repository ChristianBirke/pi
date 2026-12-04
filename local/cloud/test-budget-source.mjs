// Capture generated policies through pinned Pi source with a fake transport; no hosted inference.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { clampMaxTokensToContext } from '../../packages/ai/src/api/simple-options.ts';
import { streamSimple } from '../../packages/ai/src/api/openai-completions.ts';
import { estimateContextTokens } from '../../packages/coding-agent/src/core/compaction/compaction.ts';
import { SettingsManager } from '../../packages/coding-agent/src/core/settings-manager.ts';
import { completeSummarization, shouldCompact } from '../../packages/coding-agent/src/core/compaction/compaction.ts';

const fixtures = JSON.parse(readFileSync(0, 'utf8'));
globalThis.fetch = () => { throw new Error('Unexpected real network in offline test'); };
const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
let calls = 0;
for (const fixture of fixtures) {
  const provider = fixture.models.providers['ollama-cloud'];
  const manager = SettingsManager.inMemory(fixture.settings);
  for (const metadata of provider.models) {
    const model = { ...metadata, api: provider.api, provider: 'ollama-cloud',
      baseUrl: provider.baseUrl, compat: provider.compat, cost };
    const plan = fixture.plans.find(entry => entry.model === model.id);
    const settings = manager.getCompactionSettings(model);
    if (plan) {
      assert.equal(settings.reserveTokens, plan.reserveTokens);
      assert.equal(settings.keepRecentTokens, plan.keepRecentTokens);
      // Installed compaction threshold lives in Pi's chars/4 estimator space (F1 fix).
      assert.equal(shouldCompact(plan.installedCompactAboveInputTokens, model.contextWindow, settings), false);
      assert.equal(shouldCompact(plan.installedCompactAboveInputTokens + 1, model.contextWindow, settings), true);
      // The planned clamp-domain trigger is now strictly inside the fire region: compaction
      // happens no later than the intended clamp boundary.
      assert.equal(shouldCompact(plan.compactAboveInputTokens, model.contextWindow, settings), true);
      assert.equal(shouldCompact(plan.keepRecentTokens + plan.postCompactOverheadTokens,
        model.contextWindow, settings), false);
      // F1 boundary guarantee in the text estimator (chars/3.5 clamp, chars/4 compaction):
      // a no-usage transcript whose compaction estimate sits just below the installed threshold
      // must still clamp to at least the planned response target.
      const chars = plan.installedCompactAboveInputTokens * 4 - 4096;
      const textBoundary = { messages: [
        { role: 'system', content: 'Synthetic probe', timestamp: 0 },
        { role: 'user', content: 'x'.repeat(Math.max(0, chars)), timestamp: 1 },
      ] };
      const clamped = clampMaxTokensToContext(model, textBoundary, model.maxTokens);
      assert.ok(clamped >= plan.responseTarget,
        `text-domain boundary: clamp ${clamped} < target ${plan.responseTarget} for ${model.id}`);
      const compactionEstimate = estimateContextTokens(textBoundary.messages).tokens;
      assert.ok(compactionEstimate < plan.installedCompactAboveInputTokens,
        `text-domain: compaction estimate ${compactionEstimate} already at threshold for ${model.id}`);
    } else {
      assert.equal(settings.reserveTokens, 16384);
      assert.equal(settings.keepRecentTokens, 20000);
    }
    for (const sample of fixture.samples[model.id]) {
      const context = { messages: [
        { role: 'system', content: 'Synthetic probe', timestamp: 0 },
        { role: 'user', content: 'This says summarize and MAX but selects no policy', timestamp: 1 },
        { role: 'assistant', content: [{ type: 'text', text: 'Previous synthetic response' }],
          api: model.api, provider: model.provider, model: model.id, stopReason: 'stop', timestamp: 2,
          usage: { input: sample.input, output: 0, totalTokens: sample.input,
            cacheRead: 0, cacheWrite: 0, cost } },
      ] };
      assert.equal(clampMaxTokensToContext(model, context, model.maxTokens), sample.expected);
      let payload;
      const transport = async (url, init) => {
        assert.equal(String(url), 'https://ollama.com/v1/chat/completions');
        payload = JSON.parse(init.body);
        calls++;
        return new Response('data: ' + JSON.stringify({ id: 'offline', object: 'chat.completion.chunk',
          model: model.id, choices: [{ index: 0, delta: { content: 'ok' }, finish_reason: 'stop' }] }) +
          '\n\ndata: [DONE]\n\n', { headers: { 'content-type': 'text/event-stream' } });
      };
      const result = await streamSimple(model, context, { apiKey: 'offline-stub', fetch: transport }).result();
      assert.equal(result.stopReason, 'stop');
      assert.equal(payload.max_tokens, sample.expected);
      assert.equal(payload.max_completion_tokens, undefined);
      assert.equal(payload.think, false);
      assert.equal(payload.reasoning_effort, undefined);
      if (sample.summary) {
        // The supported explicit summary entry point supplies no independent maxTokens option.
        const summary = await completeSummarization(model, context, { apiKey: 'offline-stub' },
          (m, c, options) => streamSimple(m, c, { ...options, fetch: transport }));
        assert.equal(summary.stopReason, 'stop');
        assert.equal(payload.max_tokens, sample.expected);
      }
    }
  }
}
console.log(`PASS ${fixtures.length} generated profiles; settings/thresholds/clamp/summary isolation; ${calls} fake requests`);
