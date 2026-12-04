// Exercise pinned Pi request building and isolated shipped T3 descriptors without auth or network.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import vm from 'node:vm';
import { streamSimple } from '../../../../packages/ai/src/api/openai-completions.ts';
import { clampMaxTokensToContext } from '../../../../packages/ai/src/api/simple-options.ts';
import { getSupportedThinkingLevels, clampThinkingLevel } from '../../../../packages/ai/src/models.ts';
import { ModelConfig } from '../../../../packages/coding-agent/src/core/model-config.ts';

globalThis.fetch = async () => { throw new Error('Network forbidden in readiness fixture'); };
const here = new URL('./', import.meta.url);
const matrix = JSON.parse(readFileSync(new URL('../maximal-limits-20261204/matrix.json', here)));
const map = { off: null, minimal: null, low: 'low', medium: 'medium', high: 'high', xhigh: null, max: null };
const zeroCost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
const compat = { supportsStore: false, supportsDeveloperRole: false, supportsReasoningEffort: false,
  maxTokensField: 'max_tokens', thinkingFormat: 'openai' };
const calls = [];
function modelFor(id, allow = false) {
  const entry = matrix.models.find(m => m.id === id);
  assert.ok(entry);
  return { id, name: id, api: 'openai-completions', provider: 'ollama-cloud', baseUrl: 'https://ollama.com/v1',
    contextWindow: entry.registryContextTokens, maxTokens: entry.configuredMaxTokens,
    reasoning: allow, input: ['text'], cost: zeroCost,
    ...(allow ? { thinkingLevelMap: map } : { samplingParams: { think: false } }),
    compat: { ...compat, supportsReasoningEffort: allow } };
}
function contextFor(model, input = 100) {
  return { messages: [
    { role: 'system', content: 'Synthetic fixture', timestamp: 0, toolsAdded: [
      { name: 'echo', description: 'Echo a value', parameters: { type: 'object', properties: { value: { type: 'string' } } } }] },
    { role: 'user', content: 'Return ok', timestamp: 1 },
    { role: 'assistant', content: [{ type: 'text', text: 'Previous synthetic response' }],
      api: model.api, provider: model.provider, model: model.id, stopReason: 'stop', timestamp: 2,
      usage: { input, output: 0, totalTokens: input, cacheRead: 0, cacheWrite: 0, cost: zeroCost } }
  ] };
}
async function request(model, level, input = 100) {
  let captured;
  const context = contextFor(model, input);
  const fakeFetch = async (url, init) => {
    assert.equal(String(url), 'https://ollama.com/v1/chat/completions');
    captured = JSON.parse(init.body);
    const chunk = { id: 'synthetic', object: 'chat.completion.chunk', created: 0, model: model.id,
      choices: [{ index: 0, delta: { reasoning_content: 'synthetic reasoning', content: 'ok' }, finish_reason: 'stop' }],
      usage: { prompt_tokens: input, completion_tokens: 4, total_tokens: input + 4 } };
    return new Response('data: ' + JSON.stringify(chunk) + '\n\ndata: [DONE]\n\n',
      { headers: { 'content-type': 'text/event-stream' } });
  };
  const response = await streamSimple(model, context, { apiKey: 'offline-dummy', fetch: fakeFetch, reasoning: level }).result();
  assert.equal(response.stopReason, 'stop');
  assert.ok(response.content.some(c => c.type === 'thinking'));
  assert.equal(captured.max_tokens, clampMaxTokensToContext(model, context, model.maxTokens));
  assert.equal(captured.max_completion_tokens, undefined);
  assert.equal(captured.tools.length, 1);
  calls.push({ model: model.id, requestedThinking: level ?? null, sent: captured });
  return captured;
}

const proposal = ['gpt-oss:20b', 'gpt-oss:120b'].map(id => modelFor(id, true));
const modelsPath = new URL('fixture-models.json', here);
writeFileSync(modelsPath, JSON.stringify({ providers: { 'ollama-cloud': {
  baseUrl: 'https://ollama.com/v1', api: 'openai-completions', apiKey: 'OFFLINE_NON_SECRET_PLACEHOLDER', models: proposal
} } }, null, 2) + '\n');
const parsed = await ModelConfig.load(modelsPath.pathname);
assert.equal(parsed.getError(), undefined);
assert.deepEqual(parsed.getProvider('ollama-cloud').models[0].thinkingLevelMap, map);

for (const model of proposal) {
  assert.deepEqual(getSupportedThinkingLevels(model), ['low', 'medium', 'high']);
  for (const level of ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', undefined]) {
    const sent = await request(model, level);
    const expected = level === undefined ? undefined : clampThinkingLevel(model, level);
    assert.equal(sent.reasoning_effort, expected);
    assert.equal(sent.think, undefined);
    assert.equal(sent.reasoning, undefined);
    assert.equal(sent.thinking, undefined);
    assert.equal(sent.thinking_token_budget, undefined);
  }
  const baseline = await request(modelFor(model.id), 'high');
  assert.equal(baseline.reasoning_effort, undefined);
  assert.equal(baseline.think, false);
}
const conflict = modelFor('gpt-oss:20b', true);
conflict.samplingParams = { think: false };
const conflicted = await request(conflict, 'high');
assert.equal(conflicted.think, false);
assert.equal(conflicted.reasoning_effort, 'high');
const unknown = await request(modelFor('glm-5.4'), 'max');
assert.equal(unknown.reasoning_effort, undefined);
assert.equal(unknown.think, false);
for (const id of ['deepseek-v4-pro:0813', 'deepseek-v4.1-flash', 'deepseek-v4.1-flash:1017']) {
  const model = { ...modelFor(id), maxTokens: 393216 };
  for (const fraction of [0.1, 0.5, 0.9]) {
    const sent = await request(model, undefined, Math.floor(model.contextWindow * fraction));
    assert.equal(sent.max_tokens, fraction === 0.9 ? 32768 : 393216);
  }
}

const t3Snapshot = JSON.parse(readFileSync(new URL('t3-source-c9c6d8d121.json', here)));
const excerpt = t3Snapshot.matches[0].excerpt;
const start = excerpt.indexOf('const PI_THINKING_LEVELS$1');
const end = excerpt.indexOf('// ../../packages/provider-pi/src/server/commands.ts');
assert.ok(start >= 0 && end > start);
// Only external boundary helpers are supplied; descriptor/level functions run verbatim from the shipped bundle.
const descriptorSource = excerpt.slice(start, end);
const t3 = vm.runInNewContext(descriptorSource + '\n({thinkingDescriptor, supportedPiThinkingLevelsFromModel, clampPiThinkingLevel})', {
  createModelCapabilities: x => x, isNotUndefined: x => x !== undefined,
  isObject$2: x => typeof x === 'object' && x !== null
});
const descriptors = [];
for (const model of proposal) {
  for (const defaultLevel of [undefined, 'off', 'medium', 'max']) {
    const descriptor = t3.thinkingDescriptor(model, defaultLevel);
    assert.deepEqual(Array.from(descriptor.options, o => o.id), ['low', 'medium', 'high']);
    const marked = Array.from(descriptor.options).find(o => o.isDefault)?.id;
    assert.equal(marked, defaultLevel === 'off' ? 'low' : defaultLevel === 'max' ? 'high' : defaultLevel);
    descriptors.push({ model: model.id, defaultLevel: defaultLevel ?? null, descriptor });
  }
}
assert.equal(t3.thinkingDescriptor(modelFor('glm-5.4')), undefined);
const naive = { ...proposal[0], thinkingLevelMap: undefined };
assert.deepEqual(Array.from(t3.supportedPiThinkingLevelsFromModel(naive)), ['off', 'minimal', 'low', 'medium', 'high']);
const result = { checkedAt: new Date().toISOString(), inferenceRequests: 0, authReads: 0,
  fakeRequests: calls.length, schemaValidated: true, source: 'Pinned Pi source imports; synthetic transport; isolated shipped T3 functions, no RPC process',
  t3DescriptorSourceSha256: createHash('sha256').update(descriptorSource).digest('hex'), calls, descriptors,
  caveat: 'No hosted behavior, actual T3 discovery, UI refresh, billing cap, or generation maximum validated.' };
writeFileSync(new URL('offline-results.json', here), JSON.stringify(result, null, 2) + '\n');
console.log(`PASS ${calls.length} fake requests; schema, Pi level clamp, payload, synthetic reasoning, MAX clamp, T3 descriptors; zero auth/network/inference`);
