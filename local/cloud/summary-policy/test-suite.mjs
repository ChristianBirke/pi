// Shared offline hook contract tests; never use credentials or a real network.
import assert from 'node:assert/strict';
import { installSummaryPolicy, parsePolicy } from './handler.ts';

export async function runSuite(algorithms, streamSimple, label) {
  globalThis.fetch = () => { throw new Error('Real network forbidden'); };
  const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
  const model = { id: 'deepseek-v4.1-flash', name: 'stub', api: 'openai-completions', provider: 'ollama-cloud',
    baseUrl: 'https://ollama.com/v1', contextWindow: 1048576, maxTokens: 393216, reasoning: false,
    input: ['text'], cost, compat: { maxTokensField: 'max_tokens', supportsStore: false, supportsDeveloperRole: false },
    samplingParams: { think: false } };
  const policy = parsePolicy({ version: 1, modelIds: [model.id], maxTokens: 8192, timeoutMs: 2000, branchReserveTokens: 16384 });
  const handlers = new Map();
  const pi = { on: (name, handler) => handlers.set(name, handler) };
  installSummaryPolicy(pi, algorithms, policy);
  assert.deepEqual([...handlers.keys()], ['session_before_compact', 'session_before_tree']);
  let mode = 'stop';
  const requests = [];
  const transport = async (url, init) => {
    assert.equal(String(url), 'https://ollama.com/v1/chat/completions');
    const body = JSON.parse(init.body);
    requests.push(body);
    if (mode === 'throw') throw new Error('synthetic transport failure');
    if (mode === 'hang') return new Promise(() => {});
    const delta = mode === 'tool_calls' ? { tool_calls: [{ index: 0, id: 'tool', type: 'function', function: { name: 'read', arguments: '{}' } }] } : { content: mode === 'empty' ? '' : 'Synthetic summary' };
    return new Response('data: ' + JSON.stringify({ id: 'stub', object: 'chat.completion.chunk', model: model.id,
      choices: [{ index: 0, delta, finish_reason: mode === 'empty' ? 'stop' : mode }],
      usage: { prompt_tokens: 20, completion_tokens: 4, total_tokens: 24 } }) + '\n\ndata: [DONE]\n\n',
      { headers: { 'content-type': 'text/event-stream' } });
  };
  const ctx = { model, thinkingLevel: 'off', ui: { notify() {} }, modelRegistry: {
    streamSimple(m, c, options) {
      assert.equal(options.maxRetries, 0);
      return streamSimple(m, c, { ...options, apiKey: 'offline-stub', fetch: transport });
    },
  } };
  const user = { role: 'user', content: 'Keep exact constraints and summarize code', timestamp: 0 };
  const preparation = { firstKeptEntryId: 'keep', messagesToSummarize: [user], turnPrefixMessages: [],
    isSplitTurn: false, tokensBefore: 23456, fileOps: { read: new Set(['read.ts']), written: new Set(['write.ts']), edited: new Set() },
    settings: { enabled: true, reserveTokens: 16384, keepRecentTokens: 20000 } };
  const event = { type: 'session_before_compact', preparation, branchEntries: [], reason: 'manual', willRetry: false,
    customInstructions: 'Preserve TODOs', signal: new AbortController().signal };
  const compact = handlers.get(event.type);
  for (const reason of ['manual', 'threshold', 'overflow']) {
    const result = await compact({ ...event, reason }, ctx);
    assert.equal(result.compaction.firstKeptEntryId, 'keep');
    assert.equal(result.compaction.tokensBefore, 23456);
    assert.equal(result.compaction.usage.output, 4);
    assert.deepEqual(result.compaction.details.readFiles, ['read.ts']);
    assert.deepEqual(result.compaction.details.modifiedFiles, ['write.ts']);
    assert.match(requests.at(-1).messages.at(-1).content[0].text, /Preserve TODOs/);
  }
  const start = requests.length;
  const split = await compact({ ...event, preparation: { ...preparation, isSplitTurn: true, turnPrefixMessages: [user] } }, ctx);
  assert.equal(requests.length - start, 2);
  assert.equal(split.compaction.usage.output, 8);
  assert.match(split.compaction.summary, /Turn Context/);
  assert.equal(requests.slice(start).reduce((sum, body) => sum + body.max_tokens, 0), 16384);
  assert.equal(model.maxTokens, 393216);
  assert.equal(preparation.fileOps.read.size, 1);
  assert.deepEqual(await compact({ ...event, signal: AbortSignal.abort() }, ctx), { cancel: true });
  for (const bad of [{ ...model, provider: 'other' }, { ...model, baseUrl: 'http://localhost:11434/v1' }, { ...model, id: 'unlisted' }]) {
    const before = requests.length;
    assert.deepEqual(await compact(event, { ...ctx, model: bad }), { cancel: true });
    assert.equal(requests.length, before);
  }
  const tree = handlers.get('session_before_tree');
  const entries = [{ type: 'message', id: 'a', parentId: null, timestamp: new Date(0).toISOString(), message: user },
    { type: 'branch_summary', id: 'b', parentId: 'a', timestamp: new Date(0).toISOString(), summary: 'Prior', fromHook: true,
      details: { summaryPolicy: 1, readFiles: ['old.ts'], modifiedFiles: ['older.ts'] } }];
  const treeEvent = { type: 'session_before_tree', signal: event.signal, preparation: { userWantsSummary: true,
    entriesToSummarize: entries, customInstructions: 'Only exact instructions', replaceInstructions: true, label: 'Keep label' } };
  const branch = await tree(treeEvent, ctx);
  assert.equal(branch.summary.usage.output, 4);
  assert.deepEqual(branch.summary.details.readFiles, ['old.ts']);
  assert.deepEqual(branch.summary.details.modifiedFiles, ['older.ts']);
  assert.match(requests.at(-1).messages.at(-1).content[0].text, /Only exact instructions/);
  assert.equal(entries[1].fromHook, true);
  assert.equal(await tree({ ...treeEvent, preparation: { ...treeEvent.preparation, userWantsSummary: false } }, ctx), undefined);
  const repeated = await compact({ ...event, branchEntries: [{ ...entries[1], type: 'compaction' }] }, ctx);
  assert.deepEqual(repeated.compaction.details.readFiles.sort(), ['old.ts', 'read.ts']);
  for (mode of ['length', 'tool_calls', 'empty', 'throw']) {
    const before = requests.length;
    assert.deepEqual(await compact(event, ctx), { cancel: true }, mode);
    assert.equal(requests.length - before, 1, 'no HTTP or summary retries');
    assert.deepEqual(await tree(treeEvent, ctx), { cancel: true }, mode);
  }
  mode = 'hang';
  const timed = new Map();
  installSummaryPolicy({ on: (n, h) => timed.set(n, h) }, algorithms, { ...policy, timeoutMs: 25 });
  assert.deepEqual(await timed.get(event.type)(event, ctx), { cancel: true });
  const aborted = new AbortController();
  setTimeout(() => aborted.abort(), 10);
  assert.deepEqual(await compact({ ...event, signal: aborted.signal }, ctx), { cancel: true });
  const invalid = new Map();
  installSummaryPolicy({ on: (n, h) => invalid.set(n, h) }, algorithms, undefined);
  assert.deepEqual(await invalid.get(event.type)(event, ctx), { cancel: true });
  assert.throws(() => parsePolicy({ ...policy, maxTokens: 8193 }));
  mode = 'stop';
  // Ordinary prompts use unchanged original metadata, even when their text says summarize.
  const before = requests.length;
  await streamSimple(model, { messages: [user] }, { apiKey: 'offline-stub', fetch: transport }).result();
  assert.equal(requests[before].max_tokens, 393216);
  for (const body of requests.slice(0, -1)) assert.ok(body.max_tokens <= 8192);
  console.log(`${label}: PASS; ${requests.length} fake HTTP requests; no real inference`);
}
