// Offline replay transport: serves canned SSE for the inference endpoint and forbids every
// real network operation. Adapted (with attribution) from
// local/cloud/summary-policy/rpc-fake-fetch.mjs, which proved the preload ordering trick
// against the pinned 1.8.0 bundle. Differences from that file:
//   * captures the request fields the replay assertions read (REPLAY_CAPTURE, JSONL),
//   * blocks the TLS and DNS entry points in addition to raw sockets,
//   * answers ANY intercepted request, so a summary turn and an ordinary turn both succeed.
//
// Why the getter: the bundled CLI's configureHttpDispatcher captures globalThis.fetch as
// "pristine" and calls undici.install(), which would displace this preload with the real
// transport (see summary-policy/VALIDATION.md). A getter returning a fresh facade per read
// defeats every identity comparison there, so install() is skipped while every reader still
// reaches the latest installed chain — here guard -> fake. A real `set` (fetch-guard wrapping
// this transport) is preserved through the same wrapper.
import { appendFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { Socket } from 'node:net';

const forbid = (what) => () => {
  throw new Error(`RPC replay test forbids ${what}`);
};

// Backstop against future transport/global replacement: no socket can connect anywhere.
// https/tls/http all end in net.Socket.prototype.connect, so this is the choke point.
Socket.prototype.connect = forbid('socket connections');

// Patch the CJS module objects too: a caller that reaches tls.connect()/dns.lookup()
// directly fails fast instead of relying on the socket backstop.
const require = createRequire(import.meta.url);
const tls = require('node:tls');
const dns = require('node:dns');
tls.connect = forbid('TLS connections');
dns.lookup = forbid('DNS lookup');
for (const name of ['resolve', 'resolve4', 'resolve6', 'resolveAny', 'resolveTxt']) {
  if (typeof dns[name] === 'function') dns[name] = forbid('DNS resolution');
}

const ENDPOINT = 'https://ollama.com/v1/chat/completions';

function stubResponse(body) {
  if (process.env.REPLAY_CAPTURE) {
    const messages = Array.isArray(body.messages) ? body.messages : [];
    appendFileSync(process.env.REPLAY_CAPTURE, JSON.stringify({
      url: ENDPOINT,
      model: body.model,
      stream: body.stream,
      max_tokens: body.max_tokens ?? null,
      reasoning_effort: body.reasoning_effort ?? null,
      think: body.think ?? null,
      messageCount: messages.length,
      firstUserChars: String(messages.find((message) => message.role === 'user')?.content ?? '').length,
    }) + '\n');
  }
  // Usage stays small so a completed turn never trips the post-run threshold check; the
  // pre-request check, which the budget assertions use, reads the restored session instead.
  return 'data: ' + JSON.stringify({
    id: 'replay-stub', object: 'chat.completion.chunk', model: body.model,
    choices: [{ index: 0, delta: { content: 'Synthetic replay response' }, finish_reason: 'stop' }],
    usage: { prompt_tokens: 100, completion_tokens: 8, total_tokens: 108 },
  }) + '\n\ndata: [DONE]\n\n';
}

const fakeFetch = async (input, init) => {
  const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
  if (url.href !== ENDPOINT) throw new Error(`RPC replay test forbids network: ${url.href}`);
  if (typeof init?.body !== 'string') throw new Error('RPC replay test requires a string request body');
  return new Response(stubResponse(JSON.parse(init.body)), {
    headers: { 'content-type': 'text/event-stream' },
  });
};

const original = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
if (!original?.configurable) throw new Error('RPC replay test requires configurable globalThis.fetch');
let chain = fakeFetch;
Object.defineProperty(globalThis, 'fetch', {
  configurable: true,
  enumerable: true,
  // Snapshot at read time: a live wrapper would let an installed chain (fetch-guard) route
  // back into itself through wrappers captured before installation (infinite recursion).
  get: () => {
    const snapshot = chain;
    return (input, init) => snapshot(input, init);
  },
  set: (value) => {
    chain = typeof value === 'function' ? value : chain;
  },
});
