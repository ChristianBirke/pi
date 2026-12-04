// Restrict Pi's inference transport, including restored session models, to hosted Ollama models.
import { readFileSync } from 'node:fs';

const policy = JSON.parse(readFileSync(process.env.PI_CLOUD_POLICY, 'utf8'));
const nativeFetch = globalThis.fetch;
const bridge = process.env.T3_MCP_URL;
globalThis.fetch = async (input, init) => {
  const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
  // T3's per-session MCP bridge is independent of the inference service.
  if (bridge && url.href === new URL(bridge).href) return nativeFetch(input, init);
  if (url.origin !== 'https://ollama.com' || url.pathname !== '/v1/chat/completions' || url.search || url.hash) {
    throw new Error('Cloud-only policy: inference endpoint rejected');
  }
  let body;
  try {
    body = JSON.parse(init?.body ?? await input.clone().text());
  } catch {
    throw new Error('Cloud-only policy: invalid inference body');
  }
  if (!policy.models.some(model => model.id === body.model)) {
    throw new Error('Cloud-only policy: model rejected');
  }
  return nativeFetch(input, { ...init, redirect: 'error' });
};
