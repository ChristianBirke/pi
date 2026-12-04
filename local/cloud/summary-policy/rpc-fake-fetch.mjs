// Disposable RPC test preload: replace every network operation with fake SSE.
// Loads FIRST (before local/cloud/fetch-guard.mjs --import in test-rpc.mjs), which then
// wraps this stub as its nativeFetch. The bundled CLI's configureHttpDispatcher also
// runs after preloads: it would capture the preloaded chain as "pristine" and call
// undici.install(), displacing it with the real transport (the earlier 3-hosted-request
// incident). A getter returning a fresh facade per read defeats every identity
// comparison there (globalThis.fetch === originalGlobalFetch/installedGlobalFetch), so
// install() is skipped while every reader still reaches the latest installed chain —
// here guard -> fake — and a real `set` (undici.install, manual override) is preserved
// through the same wrapper.
import { appendFileSync } from 'node:fs';
import { Socket } from 'node:net';
// Backstop against future transport/global replacement: no socket can connect anywhere.
Socket.prototype.connect = function () { throw new Error('RPC test forbids socket connections'); };
const fakeFetch = async (input, init) => {
  const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
  if (url.href !== 'https://ollama.com/v1/chat/completions') throw new Error('RPC test forbids network');
  const body = JSON.parse(init.body);
  appendFileSync(process.env.SUMMARY_TEST_CAPTURE, JSON.stringify(body) + '\n');
  return new Response('data: ' + JSON.stringify({ id: 'stub', object: 'chat.completion.chunk', model: body.model,
    choices: [{ index: 0, delta: { content: 'Synthetic RPC summary' }, finish_reason: 'stop' }],
    usage: { prompt_tokens: 40, completion_tokens: 8, total_tokens: 48 } }) + '\n\ndata: [DONE]\n\n',
    { headers: { 'content-type': 'text/event-stream' } });
};
const original = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
if (!original?.configurable) throw new Error('RPC test requires configurable globalThis.fetch');
let chain = fakeFetch;
Object.defineProperty(globalThis, 'fetch', {
  configurable: true, enumerable: true,
  // Snapshot at read time: a live wrapper would let an installed chain (fetch-guard)
  // route back into itself through wrappers captured before installation (infinite
  // recursion). Snapshotting keeps each captured facade stable while identity checks
  // still fail on every read.
  get: () => { const snapshot = chain; return (input, init) => snapshot(input, init); },
  set: value => { chain = typeof value === 'function' ? value : chain; },
});
