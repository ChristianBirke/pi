// Verify the actual bundled Pi CLI loads this exact extension through its runtime aliases.
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { SessionManager } from '../../../packages/coding-agent/dist/index.js';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../../..');
const temp = mkdtempSync(join(tmpdir(), 'pi-summary-rpc-'));
let child;
try {
  const model = 'deepseek-v4.1-flash';
  const config = { providers: { 'ollama-cloud': { name: 'Offline stub', api: 'openai-completions', baseUrl: 'https://ollama.com/v1',
    apiKey: '${PI_OLLAMA_CLOUD_KEY}', authHeader: true,
    compat: { supportsStore: false, supportsDeveloperRole: false, maxTokensField: 'max_tokens' },
    models: [{ id: model, name: 'Offline stub', contextWindow: 1048576, maxTokens: 393216, reasoning: false, input: ['text'] }] } } };
  writeFileSync(join(temp, 'models.json'), JSON.stringify(config));
  writeFileSync(join(temp, 'settings.json'), JSON.stringify({ defaultProvider: 'ollama-cloud', defaultModel: model,
    compaction: { enabled: false, keepRecentTokens: 10, reserveTokens: 16384 }, retry: { enabled: false } }));
  writeFileSync(join(temp, 'policy.json'), JSON.stringify({ version: 1, modelIds: [model], maxTokens: 8192, timeoutMs: 2000, branchReserveTokens: 16384 }));
  writeFileSync(join(temp, 'cloud-policy.json'), JSON.stringify({ models: [{ id: model }] }));
  const timestamp = new Date(0).toISOString();
  const entries = [{ type: 'session', version: 3, id: '44cc14e1-cef3-4afd-ad70-b9ff26958836', timestamp, cwd: temp }];
  for (let i = 0; i < 6; i++) entries.push({ type: 'message', id: `entry${i}`, parentId: i ? `entry${i - 1}` : null, timestamp,
    message: { role: 'user', content: `Synthetic turn ${i}: ` + 'context '.repeat(100), timestamp: i } });
  entries.push({ type: 'message', id: 'assistant0', parentId: 'entry5', timestamp,
    message: { role: 'assistant', content: [{ type: 'text', text: 'Previous synthetic response' }], timestamp: 6,
      api: 'openai-completions', provider: 'ollama-cloud', model, stopReason: 'stop',
      usage: { input: 100, output: 4, cacheRead: 0, cacheWrite: 0, totalTokens: 104,
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } } } });
  const session = join(temp, 'session.jsonl');
  writeFileSync(session, entries.map(entry => JSON.stringify(entry)).join('\n') + '\n');
  assert.equal(SessionManager.open(session).buildSessionContext().messages.length, 7);
  const capture = join(temp, 'capture.jsonl');
  child = spawn(process.execPath, ['--import', join(here, 'rpc-fake-fetch.mjs'), '--import', join(root, 'local/cloud/fetch-guard.mjs'),
    join(root, 'packages/coding-agent/dist/bundle/cli.js'), '--offline', '--mode', 'rpc', '--agent-dir', temp,
    '--session', session, '--provider', 'ollama-cloud', '--model', model, '--no-extensions', '--extension', join(here, 'extension.ts'),
    '--no-skills', '--no-prompt-templates', '--no-themes', '--no-context-files', '--no-mcp', '--no-tools'], {
    cwd: temp, env: { PATH: '/opt/homebrew/bin:/usr/bin:/bin', HOME: temp, PI_OFFLINE: '1',
      PI_OLLAMA_CLOUD_KEY: 'offline-stub', PI_CLOUD_POLICY: join(temp, 'cloud-policy.json'),
      PI_CLOUD_SUMMARY_POLICY: join(temp, 'policy.json'), SUMMARY_TEST_CAPTURE: capture }, stdio: ['pipe', 'pipe', 'pipe'] });
  let stderr = '';
  child.stderr.on('data', data => { stderr += data; });
  const messages = [];
  const pending = new Map();
  createInterface({ input: child.stdout }).on('line', line => {
    let message;
    try { message = JSON.parse(line); } catch { return; }
    messages.push(message);
    if (message.type === 'response') pending.get(message.id)?.(message);
  });
  let serial = 0;
  async function send(command) {
    const id = String(++serial);
    return new Promise((resolveResponse, reject) => {
      const timer = setTimeout(() => reject(new Error(`RPC timed out: ${command.type}; ${stderr}`)), 15000);
      pending.set(id, response => { clearTimeout(timer); pending.delete(id); resolveResponse(response); });
      child.stdin.write(JSON.stringify({ id, ...command }) + '\n');
    });
  }
  for (let turn = 0; turn < 3; turn++) {
    await new Promise((resolveTurn, rejectTurn) => {
      const timer = setTimeout(() => rejectTurn(new Error('Synthetic turn timed out')), 15000);
      const listener = data => {
        if (String(data).includes('"type":"agent_end"')) {
          clearTimeout(timer);
          child.stdout.off('data', listener);
          resolveTurn();
        }
      };
      child.stdout.on('data', listener);
      send({ type: 'prompt', message: 'Synthetic context '.repeat(100) }).catch(rejectTurn);
    });
  }
  console.log(JSON.stringify(messages));
  console.log(stderr);
  const beforeBodies = readFileSync(capture, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  for (const body of beforeBodies) assert.equal(body.max_tokens, 393216);
  const result = await send({ type: 'compact', customInstructions: 'Preserve exact files' });
  assert.equal(result.success, true, JSON.stringify(result) + stderr);
  assert.ok(result.data.usage.output === 8 || result.data.usage.output === 16);
  const saved = readFileSync(session, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  const compaction = saved.find(entry => entry.type === 'compaction');
  assert.equal(compaction.fromHook, true);
  assert.equal(compaction.details.summaryPolicy, 1);
  assert.equal(typeof compaction.firstKeptEntryId, 'string');
  const state = await send({ type: 'get_state' });
  assert.equal(state.data.model.maxTokens, 393216);
  const bodies = readFileSync(capture, 'utf8').trim().split('\n').map(line => JSON.parse(line)).slice(beforeBodies.length);
  assert.ok(bodies.length >= 1 && bodies.length <= 2);
  for (const body of bodies) assert.equal(body.max_tokens, 8192);
  assert.ok(!stderr.includes('Failed to load extension'), stderr);
  console.log(`bundled RPC: PASS; ${bodies.length} fake HTTP request(s), persisted hook summary, normal maxTokens 393216`);
} finally {
  if (child) {
    const ended = new Promise(resolveExit => child.once('exit', resolveExit));
    child.kill('SIGTERM');
    await ended;
  }
  rmSync(temp, { recursive: true, force: true });
}
