// Exercise actual Pi source clamping, request construction, and SSE termination without network.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { clampMaxTokensToContext } from '../../../../packages/ai/src/api/simple-options.ts';
import { streamSimple } from '../../../../packages/ai/src/api/openai-completions.ts';
import { isRecoverableLength } from '../../../../packages/ai/src/utils/overflow.ts';

const here = new URL('./', import.meta.url);
const catalog = JSON.parse(readFileSync(new URL('../../catalog.json', here)));
const results = [];
const zeroCost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
function modelFor(entry) {
  return { ...entry, name: entry.id, provider: 'ollama-cloud', api: 'openai-completions',
    baseUrl: 'https://ollama.com/v1', reasoning: false, input: ['text'], cost: zeroCost,
    samplingParams: { think: false }, compat: { supportsStore: false, supportsDeveloperRole: false,
      supportsReasoningEffort: false, maxTokensField: 'max_tokens' } };
}
function contextFor(model, input) {
  return { messages: [
    { role: 'system', content: 'Synthetic probe', timestamp: 0,
      toolsAdded: [{ name: 'echo', description: 'Echo a string', parameters: { type: 'object', properties: { value: { type: 'string' } } } }] },
    { role: 'user', content: 'Hi', timestamp: 1 },
    { role: 'assistant', content: [{ type: 'text', text: 'Previous synthetic response' }],
      api: model.api, provider: model.provider, model: model.id, stopReason: 'stop', timestamp: 2,
      usage: { input, output: 0, totalTokens: input, cacheRead: 0, cacheWrite: 0, cost: zeroCost } },
  ] };
}
async function request(model, context, reason) {
  let captured;
  const fakeFetch = async (url, init) => {
    assert.equal(String(url), 'https://ollama.com/v1/chat/completions');
    captured = JSON.parse(init.body);
    const chunk = { id: 'synthetic', object: 'chat.completion.chunk', created: 0, model: model.id,
      choices: [{ index: 0, delta: { content: 'ok' }, finish_reason: reason }],
      usage: { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 } };
    return new Response('data: ' + JSON.stringify(chunk) + '\n\ndata: [DONE]\n\n',
      { headers: { 'content-type': 'text/event-stream' } });
  };
  const response = await streamSimple(model, context, { apiKey: 'offline-dummy', fetch: fakeFetch }).result();
  return { captured, response };
}

for (const entry of catalog.models) {
  const model = modelFor(entry);
  const occupancies = [];
  for (const fraction of [0.25, 0.5, 0.75, 0.9, 0.98]) {
    const input = Math.floor(model.contextWindow * fraction);
    const context = contextFor(model, input);
    const expected = clampMaxTokensToContext(model, context, model.maxTokens);
    const { captured, response } = await request(model, context, 'stop');
    assert.equal(captured.max_tokens, expected);
    assert.equal(captured.max_completion_tokens, undefined);
    assert.equal(captured.think, false);
    assert.equal(captured.reasoning_effort, undefined);
    assert.equal(captured.tools.length, 1);
    assert.equal(response.stopReason, 'stop');
    occupancies.push({ fraction, syntheticInputTokens: input, actualMaxTokens: captured.max_tokens,
      maxCapabilityClamp: clampMaxTokensToContext(model, context, entry.servedMaxTokens) });
  }
  results.push({ id: entry.id, occupancies });
}
const model = modelFor(catalog.models[0]);
const context = contextFor(model, 100);
const termination = [];
for (const reason of ['stop', 'length', null]) {
  const { response } = await request(model, context, reason);
  const expected = reason === null ? 'error' : reason;
  assert.equal(response.stopReason, expected);
  termination.push({ syntheticFinishReason: reason, stopReason: response.stopReason,
    recoverableLength: isRecoverableLength(response, model.maxTokens), error: response.errorMessage });
}
const output = { checkedAt: new Date().toISOString(), inferenceRequests: 0,
  source: 'Pi source imports, synthetic prior usage and fake HTTPS transport; no large prompts sent',
  modelCount: results.length, transportCalls: results.length * 5 + 3, results, termination };
writeFileSync(new URL('offline-results.json', here), JSON.stringify(output, null, 2) + '\n');
console.log(`PASS ${results.length} models, ${output.transportCalls} fake requests; clamp, max_tokens, think=false, tools, stop/length/incomplete SSE`);
