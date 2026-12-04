// Validate actual launcher metadata and pinned request paths with synthetic transport only.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import vm from 'node:vm';
import { Value } from 'typebox/value';
import { ModelConfig } from '../../packages/coding-agent/src/core/model-config.ts';
import { SettingsSchema } from '../../packages/coding-agent/src/core/settings-schema.ts';
import { SettingsManager } from '../../packages/coding-agent/src/core/settings-manager.ts';
import { streamSimple } from '../../packages/ai/src/api/openai-completions.ts';
import { getSupportedThinkingLevels, clampThinkingLevel } from '../../packages/ai/src/models.ts';
import { clampMaxTokensToContext } from '../../packages/ai/src/api/simple-options.ts';

globalThis.fetch = () => { throw new Error('Network forbidden'); };
const fixtures = JSON.parse(readFileSync(0, 'utf8'));
const eligible = new Set(['gpt-oss:20b', 'gpt-oss:120b']);
const levels = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];
const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
const snapshot = JSON.parse(readFileSync(new URL('./research/reasoning-readiness-20261204/t3-source-c9c6d8d121.json', import.meta.url)));
const excerpt = snapshot.matches[0].excerpt;
const start = excerpt.indexOf('const PI_THINKING_LEVELS$1');
const end = excerpt.indexOf('// ../../packages/provider-pi/src/server/commands.ts');
assert.ok(start >= 0 && end > start);
const t3 = vm.runInNewContext(excerpt.slice(start, end) + '\n({thinkingDescriptor})', {
  createModelCapabilities: x => x, isNotUndefined: x => x !== undefined,
  isObject$2: x => typeof x === 'object' && x !== null
});
let calls = 0;
const temporary = mkdtempSync(join(tmpdir(), 'reasoning-schema-'));
try {
  for (const fixture of fixtures) {
    const path = join(temporary, 'models.json');
    writeFileSync(path, JSON.stringify(fixture.models));
    const config = await ModelConfig.load(path);
    assert.equal(config.getError(), undefined);
    assert.equal(Value.Check(SettingsSchema, fixture.settings), true);
    const settings = SettingsManager.inMemory(fixture.settings);
    const provider = config.getProvider('ollama-cloud');
    for (const metadata of provider.models) {
      const enabled = fixture.level !== null && eligible.has(metadata.id);
      const model = { ...metadata, provider: 'ollama-cloud', api: provider.api,
        baseUrl: provider.baseUrl, cost, compat: { ...provider.compat, ...metadata.compat } };
      assert.equal(settings.getModelThinkingLevel('ollama-cloud', model.id), enabled ? fixture.level : undefined);
      assert.deepEqual(getSupportedThinkingLevels(model), enabled ? ['low', 'medium', 'high'] : ['off']);
      const descriptor = t3.thinkingDescriptor(model, enabled ? fixture.level : 'off');
      if (enabled) assert.deepEqual(Array.from(descriptor.options, o => o.id), ['low', 'medium', 'high']);
      else assert.equal(descriptor, undefined);
      for (const requested of enabled ? levels : ['high']) {
        let payload;
        const context = { messages: [{ role: 'user', content: 'Synthetic fixture', timestamp: 0 }] };
        const fetch = async (url, init) => {
          assert.equal(String(url), 'https://ollama.com/v1/chat/completions');
          payload = JSON.parse(init.body);
          calls++;
          return new Response('data: ' + JSON.stringify({ id: 'offline', object: 'chat.completion.chunk',
            model: model.id, choices: [{ index: 0, delta: { content: 'ok', reasoning_content: 'synthetic' },
              finish_reason: 'stop' }], usage: { prompt_tokens: 4, completion_tokens: 6, total_tokens: 10 } }) +
            '\n\ndata: [DONE]\n\n', { headers: { 'content-type': 'text/event-stream' } });
        };
        const response = await streamSimple(model, context, { apiKey: 'offline-stub', fetch, reasoning: requested }).result();
        assert.equal(response.stopReason, 'stop');
        assert.equal(payload.reasoning_effort, enabled ? clampThinkingLevel(model, requested) : undefined);
        assert.equal(payload.think, enabled ? undefined : false);
        for (const key of ['thinking', 'reasoning', 'thinking_token_budget', 'max_completion_tokens']) {
          assert.equal(payload[key], undefined);
        }
        assert.equal(payload.max_tokens, clampMaxTokensToContext(model, context, model.maxTokens));
        assert.equal(response.usage.output, 6);
      }
    }
  }
} finally {
  rmSync(temporary, { recursive: true });
}
console.log(`PASS ${fixtures.length} generated configs/settings; ${calls} fake requests; exact effort, clamp, accounting and shipped T3 descriptors`);
