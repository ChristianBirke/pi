// Saved-session replay: drives the real bundled Pi 1.8.0 CLI end-to-end with no hosted inference.
//
// What is exercised:
//   * restore of `thinking_level_change` state from a saved session for both GPT-OSS entries,
//     including Pi's documented clamping (Off/Minimal -> Low, Xhigh/Max -> High),
//   * model switching and a mid-process `switch_session` restore,
//   * baseline metadata when `--cloud-reasoning` is absent (restored state must not enable
//     effort controls the generated metadata does not support),
//   * the materialized `compaction.modelOverrides` reserve of a budget profile against a
//     restored long session (Pi's pre-request threshold check),
//   * a restored non-GPT-OSS session behaving exactly like a fresh baseline session.
//
// The agent dir is materialized by materialize.py, which calls the launcher's own
// cloud.pi_config()/pi_settings()/launch_args(); the CLI child gets a temporary HOME, a stub
// credential, NODE_OPTIONS preloading rpc-offline.mjs (fake SSE, all sockets/DNS/TLS blocked)
// and local/cloud/fetch-guard.mjs, exactly like a launcher process minus the real key.
//
// Usage:
//   /opt/homebrew/bin/node test-replay.mjs [--keep] [--verbose]
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, copyFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';
import { createInterface } from 'node:readline';
import { BASELINE_MODEL, GPT_OSS, PROVIDER, SAVED_LEVELS, writeAll } from './fixtures.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(here, '../../..');
const PYTHON = '/opt/homebrew/bin/python3.12';
const NODE = '/opt/homebrew/bin/node';
const MATERIALIZE = join(here, 'materialize.py');
// packages/coding-agent/src/core/settings-defaults.ts (pinned 1.8.0)
const PI_DEFAULT_RESERVE = 16384;
const CLAMP = { off: 'low', minimal: 'low', low: 'low', medium: 'medium', high: 'high', xhigh: 'high', max: 'high' };
const keep = process.argv.includes('--keep');
const verbose = process.argv.includes('--verbose');

const checks = [];
const failures = [];

function fmt(value) {
  if (typeof value === 'string') return value;
  const text = value === undefined ? 'undefined' : JSON.stringify(value);
  return text.length > 160 ? text.slice(0, 157) + '...' : text;
}

function check(id, claim, observed, expected) {
  let pass;
  try {
    assert.deepEqual(observed, expected);
    pass = true;
  } catch {
    pass = false;
    failures.push({ id, claim, expected: fmt(expected), observed: fmt(observed) });
  }
  checks.push({ id, claim, expected: fmt(expected), observed: fmt(observed), pass });
  return pass;
}

function checkOk(id, claim, value, detail = value) {
  const pass = value === true;
  if (!pass) failures.push({ id, claim, expected: 'true', observed: fmt(detail) });
  checks.push({ id, claim, expected: 'true', observed: fmt(detail), pass });
  return pass;
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** Prove the preloads really forbid real network access before any scenario runs. */
function transportCanary() {
  const script = `
    import { createRequire } from 'node:module';
    const require = createRequire(import.meta.url);
    const net = require('node:net');
    const tls = require('node:tls');
    const dns = require('node:dns');
    const block = (fn) => { try { fn(); return null; } catch (error) { return error.message; } };
    const result = {
      fetch: await (async () => { try { await fetch('https://example.invalid/v1'); return null; }
        catch (error) { return error.message; } })(),
      socket: block(() => new net.Socket().connect(443, '127.0.0.1')),
      tls: block(() => tls.connect({ host: 'example.invalid', port: 443 })),
      dns: block(() => dns.lookup('example.invalid', () => {})),
    };
    console.log(JSON.stringify(result));
  `;
  const run = spawnSync(NODE, ['--import', join(here, 'rpc-offline.mjs'), '--input-type=module', '-e', script],
    { encoding: 'utf8', timeout: 30000, env: { PATH: '/usr/bin:/bin', HOME: tmpdir() } });
  assert.equal(run.status, 0, run.stderr);
  const result = JSON.parse(run.stdout.trim().split('\n').at(-1));
  check('A0a', 'fake transport rejects a non-inference fetch', /forbids network/.test(result.fetch ?? ''), true);
  check('A0b', 'socket connect throws in the replay preload', /forbids socket connections/.test(result.socket ?? ''), true);
  check('A0c', 'tls.connect throws in the replay preload', /forbids TLS connections/.test(result.tls ?? ''), true);
  check('A0d', 'dns.lookup throws in the replay preload', /forbids DNS lookup/.test(result.dns ?? ''), true);
}

/** Materialize one agent dir and spawn the bundled CLI in RPC mode against a copied session. */
async function openReplay(workspace, fixtures, fixtureName, launcherArgs) {
  const runDir = mkdtempSync(join(workspace, 'run-'));
  const home = join(runDir, 'home');
  const tmp = join(home, 'tmp');
  mkdirSync(tmp, { recursive: true });
  const agent = join(runDir, 'agent');
  const session = join(runDir, 'session.jsonl');
  copyFileSync(fixtures[fixtureName], session);
  const capture = join(runDir, 'requests.jsonl');
  writeFileSync(capture, '');

  // Scrub the harness environment: no T3 bridge, no inherited Pi vars, no credential path.
  const pythonEnv = {};
  for (const [name, value] of Object.entries(process.env)) {
    if (/^(T3_|PI_|OLLAMA_)/.test(name) || name === 'NODE_OPTIONS') continue;
    pythonEnv[name] = value;
  }
  Object.assign(pythonEnv, { HOME: home, TMPDIR: tmp, CI: '1', REPLAY_CAPTURE: capture });

  const materialized = spawnSync(PYTHON, [MATERIALIZE, agent, '--', ...launcherArgs,
    '--session', session, '--mode', 'rpc', '--no-context-files', '--offline'],
  { cwd: runDir, env: pythonEnv, encoding: 'utf8', timeout: 60000 });
  if (materialized.status !== 0) {
    throw new Error(`materialize.py failed (${materialized.status}): ${materialized.stderr || materialized.stdout}`);
  }
  const plan = JSON.parse(materialized.stdout);

  const child = spawn(NODE, [plan.provenance.cli, ...plan.arguments], {
    cwd: runDir,
    env: plan.env,
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  let stderr = '';
  child.stderr.on('data', (data) => {
    stderr += data;
  });
  const pending = new Map();
  const events = [];
  const reader = createInterface({ input: child.stdout });
  reader.on('line', (line) => {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    events.push(message);
    if (verbose) console.error('rpc>', line.length > 400 ? line.slice(0, 400) + '...' : line);
    if (message.type === 'response') pending.get(message.id)?.(message);
  });

  let serial = 0;
  const handle = {
    plan,
    runDir,
    session,
    capture,
    events,
    stderr: () => stderr,
    async rpc(command, { timeout = 30000 } = {}) {
      const id = String(++serial);
      return new Promise((resolveResponse, reject) => {
        const timer = setTimeout(() => reject(new Error(`RPC timed out: ${command.type}\n${stderr}`)), timeout);
        pending.set(id, (message) => {
          clearTimeout(timer);
          pending.delete(id);
          resolveResponse(message);
        });
        child.stdin.write(JSON.stringify({ id, ...command }) + '\n');
      });
    },
    async data(command) {
      const response = await handle.rpc(command);
      assert.equal(response.success, true, `${command.type}: ${JSON.stringify(response)}\n${stderr}`);
      return response.data;
    },
    async state() {
      return handle.data({ type: 'get_state' });
    },
    async levels() {
      return (await handle.data({ type: 'get_available_thinking_levels' })).levels;
    },
    async prompt(text) {
      const from = events.length;
      await handle.data({ type: 'prompt', message: text });
      const deadline = Date.now() + 30000;
      while (Date.now() < deadline) {
        if (events.slice(from).some((event) => event.type === 'agent_end')) return;
        await sleep(25);
      }
      throw new Error(`agent_end timed out\n${stderr}`);
    },
    requests() {
      return readFileSync(capture, 'utf8').trim().split('\n').filter(Boolean).map((line) => JSON.parse(line));
    },
    entries() {
      return readFileSync(handle.session, 'utf8').trim().split('\n').filter(Boolean).map((line) => JSON.parse(line));
    },
    async close() {
      const exited = new Promise((done) => child.once('exit', (code, signal) => done({ code, signal })));
      child.kill('SIGTERM');
      const result = await Promise.race([exited, sleep(15000).then(() => null)]);
      if (result === null) {
        child.kill('SIGKILL');
        await exited;
      }
      reader.close();
      child.stdin.destroy();
      child.stdout.destroy();
      child.stderr.destroy();
      return { stderr, ...(result ?? { code: 'forced' }) };
    },
  };
  return handle;
}

function assertCleanStderr(id, handle, stderr) {
  // Zero real network: any intercepted connect/URL must have failed the run, not been retried.
  const markers = ['forbids network', 'forbids socket connections', 'forbids TLS connections',
    'forbids DNS lookup', 'forbids DNS resolution', 'fetch failed', 'ENOTFOUND', 'ECONNREFUSED'];
  const network = markers.filter((marker) => stderr.includes(marker));
  checkOk(`${id}-network`, 'CLI stderr shows no network attempt', network.length === 0, { markers: network, stderr: stderr.slice(0, 300) });
  checkOk(`${id}-redact`, 'stub credential never printed to stderr', !stderr.includes('offline-stub'), stderr.slice(0, 200));
  if (stderr.trim() && verbose) console.error(`${id} stderr:\n${stderr}`);
}

/** A1: every saved level, both GPT-OSS IDs, restore at startup with documented clamping. */
async function restoreMatrix(workspace, fixtures) {
  for (const model of GPT_OSS) {
    for (const saved of SAVED_LEVELS) {
      const id = `A1-${model}-${saved}`;
      const handle = await openReplay(workspace, fixtures, `thinking-${model.replace(':', '_')}-${saved}`,
        ['--cloud-reasoning', 'medium', '--model', model]);
      try {
        // materialized metadata is the opted-in one (not a hand-built model)
        const metadata = handle.plan.models.find((entry) => entry.id === model);
        check(`${id}-meta`, 'materialized model enables effort controls', metadata.reasoning, true);
        check(`${id}-map`, 'materialized model exposes only Low/Medium/High',
          Object.keys(metadata.thinkingLevelMap).filter((level) => metadata.thinkingLevelMap[level] !== null),
          ['low', 'medium', 'high']);
        const state = await handle.state();
        check(`${id}-model`, 'restored session runs on the launcher-selected model', state.model.id, model);
        check(`${id}-level`, `saved "${saved}" reports the clamped effective level`, state.thinkingLevel, CLAMP[saved]);
        check(`${id}-levels`, 'available levels are the three exposed efforts',
          await handle.levels(), ['low', 'medium', 'high']);
      } finally {
        const { stderr } = await handle.close();
        assertCleanStderr(id, handle, stderr);
      }
    }
  }
}

/** A2: get_state reports the effective restored level, never the requested one. */
async function effectiveNotRequested(workspace, fixtures) {
  {
    const id = 'A2a';
    const handle = await openReplay(workspace, fixtures, 'thinking-gpt-oss_20b-off',
      ['--cloud-reasoning', 'high', '--model', 'gpt-oss:20b']);
    try {
      check(`${id}-plan`, 'launcher reported the requested level', handle.plan.requestedLevel, 'high');
      check(`${id}-fresh`, 'launcher reported the fresh expectation', handle.plan.reasoning.expectedFreshLevel, 'high');
      check(`${id}-settings`, 'materialized settings carry both per-model requested levels',
        handle.plan.settings.modelThinkingLevels,
        { [`${PROVIDER}/gpt-oss:20b`]: 'high', [`${PROVIDER}/gpt-oss:120b`]: 'high' });
      check(`${id}-files`, 'materialized agent dir has the launcher file set', handle.plan.files,
        ['auth.json', 'models.json', 'policy.json', 'reasoning-plan.json', 'settings.json']);
      check(`${id}-args`, 'launch_args() pins provider, model and scope first', handle.plan.arguments.slice(0, 6),
        ['--provider', PROVIDER, '--model', 'gpt-oss:20b', '--models', `${PROVIDER}/*`]);
      check(`${id}-state`, 'restored Off wins over requested High and clamps to Low',
        (await handle.state()).thinkingLevel, 'low');
      await handle.prompt('Answer briefly.');
      const [request] = handle.requests();
      check(`${id}-body`, 'the request carries the effective level, not the requested one',
        request.reasoning_effort, 'low');
      check(`${id}-history`, 'saved transcript still records the unsupported saved level',
        handle.entries().filter((entry) => entry.type === 'thinking_level_change').map((entry) => entry.thinkingLevel),
        ['off']);
    } finally {
      const { stderr } = await handle.close();
      assertCleanStderr(id, handle, stderr);
    }
  }
  {
    const id = 'A2b';
    const handle = await openReplay(workspace, fixtures, 'thinking-gpt-oss_120b-max',
      ['--cloud-reasoning', 'low', '--model', 'gpt-oss:120b']);
    try {
      check(`${id}-plan`, 'launcher reported the requested level', handle.plan.requestedLevel, 'low');
      check(`${id}-state`, 'restored Max wins over requested Low and clamps to High',
        (await handle.state()).thinkingLevel, 'high');
      await handle.prompt('Answer briefly.');
      check(`${id}-body`, 'the request carries the effective level, not the requested one',
        handle.requests()[0].reasoning_effort, 'high');
      check(`${id}-history`, 'saved transcript still records the unsupported saved level',
        handle.entries().filter((entry) => entry.type === 'thinking_level_change').map((entry) => entry.thinkingLevel),
        ['max']);
    } finally {
      const { stderr } = await handle.close();
      assertCleanStderr(id, handle, stderr);
    }
  }
}

/** A3: no --cloud-reasoning: restored GPT-OSS state must not enable unsupported controls. */
async function baselineMetadata(workspace, fixtures) {
  for (const model of GPT_OSS) {
    const id = `A3-${model}`;
    const handle = await openReplay(workspace, fixtures, `thinking-${model.replace(':', '_')}-high`, ['--model', model]);
    try {
      const metadata = handle.plan.models.find((entry) => entry.id === model);
      check(`${id}-meta`, 'baseline metadata keeps reasoning disabled', metadata.reasoning, false);
      check(`${id}-think`, 'baseline metadata keeps samplingParams.think', metadata.samplingParams, { think: false });
      const state = await handle.state();
      check(`${id}-restore`, 'restored High clamps to Off without effort metadata', state.thinkingLevel, 'off');
      check(`${id}-levels`, 'only Off is offered', await handle.levels(), ['off']);
      await handle.prompt('Answer briefly.');
      const [request] = handle.requests();
      check(`${id}-body-effort`, 'request carries no reasoning_effort', request.reasoning_effort, null);
      check(`${id}-body-think`, 'request keeps the baseline think:false', request.think, false);
    } finally {
      const { stderr } = await handle.close();
      assertCleanStderr(id, handle, stderr);
    }
  }
}

/** A4: materialized budget reserve is the operative compaction threshold after restore. */
async function budgetOnRestoredSession(workspace, fixtures) {
  const model = 'gpt-oss:20b';
  const modelKey = `${PROVIDER}/${model}`;
  const observations = {};
  for (const profile of ['legacy', 'coding', 'long']) {
    const id = `A4-${profile}`;
    const handle = await openReplay(workspace, fixtures, 'long-gpt-oss_20b',
      ['--cloud-profile', profile, '--model', model]);
    try {
      const materialized = handle.plan.models.find((entry) => entry.id === model);
      const override = handle.plan.settings.compaction?.modelOverrides?.[modelKey];
      const reserve = override?.reserveTokens ?? PI_DEFAULT_RESERVE;
      const expected = handle.plan.plans.find((entry) => entry.model === model);
      if (expected) {
        check(`${id}-files`, 'budget run also materializes budget-plan.json', handle.plan.files,
          ['auth.json', 'budget-plan.json', 'models.json', 'policy.json', 'settings.json']);
        check(`${id}-plan`, 'materialized override equals the budget plan reserve', override.reserveTokens,
          expected.reserveTokens);
        check(`${id}-keep`, 'materialized override carries keepRecentTokens', override.keepRecentTokens,
          expected.keepRecentTokens);
      } else {
        check(`${id}-no-plan`, 'legacy materializes no compaction override', override, undefined);
      }
      const before = await handle.state();
      check(`${id}-restored`, 'the long saved session is restored', before.messageCount, 12);
      const stats = await handle.data({ type: 'get_session_stats' });
      check(`${id}-context`, 'context accounting reads the saved conversation',
        stats.contextUsage.tokens > 0 && stats.contextUsage.tokens >= 60000, true, stats.contextUsage.tokens);

      await handle.prompt('Continue the saved work.');
      const entries = handle.entries();
      const compaction = entries.filter((entry) => entry.type === 'compaction');
      const requests = handle.requests();
      const threshold = materialized.contextWindow - reserve;
      const shouldCompact = stats.contextUsage.tokens > threshold;
      observations[profile] = { reserve, threshold, tokens: stats.contextUsage.tokens, shouldCompact,
        compacted: compaction.length === 1, requests: requests.length };
      check(`${id}-threshold`, `reserve ${reserve} predicts auto-compaction=${shouldCompact}`,
        compaction.length === 1, shouldCompact);
      if (shouldCompact) {
        check(`${id}-tokens`, 'compaction recorded the restored context size', compaction[0].tokensBefore,
          stats.contextUsage.tokens);
        checkOk(`${id}-kept`, 'compaction kept a real saved entry',
          entries.some((entry) => entry.id === compaction[0].firstKeptEntryId), compaction[0].firstKeptEntryId);
        check(`${id}-summary`, 'a summary request plus the ordinary request were sent', requests.length, 2);
        checkOk(`${id}-events`, 'compaction events were emitted',
          handle.events.some((event) => event.type === 'compaction_end'));
      } else {
        check(`${id}-requests`, 'only the ordinary request was sent', requests.length, 1);
        checkOk(`${id}-no-events`, 'no compaction event was emitted',
          !handle.events.some((event) => event.type === 'compaction_end'));
      }
      check(`${id}-level`, 'budget profile does not change the restored thinking level',
        before.thinkingLevel, 'off');
    } finally {
      const { stderr } = await handle.close();
      assertCleanStderr(id, handle, stderr);
    }
  }
  // Same restored context, three materialized reserves: only the threshold explains the split.
  check('A4-split', 'the same 60008-token session compacts only under the long profile',
    Object.fromEntries(Object.entries(observations).map(([profile, value]) => [profile, value.compacted])),
    { legacy: false, coding: false, long: true });
}

/** A5: a restored non-GPT-OSS session is identical to a fresh baseline session. */
async function nonGptOssBaseline(workspace, fixtures) {
  const collect = async (id, fixtureName, args) => {
    const handle = await openReplay(workspace, fixtures, fixtureName, args);
    try {
      const state = await handle.state();
      const levels = await handle.levels();
      await handle.prompt('Answer briefly.');
      const [request] = handle.requests();
      const snapshot = {
        model: state.model.id,
        reasoning: state.model.reasoning,
        map: state.model.thinkingLevelMap ?? null,
        samplingParams: state.model.samplingParams ?? null,
        thinkingLevel: state.thinkingLevel,
        levels,
        maxTokens: state.model.maxTokens,
        bodyReasoning: request.reasoning_effort,
        bodyThink: request.think,
        bodyMaxTokens: request.max_tokens,
      };
      for (const field of ['thinkingLevel']) check(`${id}-${field}`, `baseline ${field}`, snapshot[field], 'off');
      check(`${id}-reasoning`, 'baseline model has no effort controls', snapshot.reasoning, false);
      check(`${id}-map`, 'baseline model has no thinkingLevelMap', snapshot.map, null);
      check(`${id}-body`, 'baseline request has no effort and keeps think:false',
        { reasoning_effort: snapshot.bodyReasoning, think: snapshot.bodyThink },
        { reasoning_effort: null, think: false });
      return { snapshot, handle };
    } catch (error) {
      await handle?.close();
      throw error;
    }
  };

  const fresh = await collect('A5-fresh', `plain-${BASELINE_MODEL}`, ['--model', BASELINE_MODEL, '--no-session']);
  const freshClose = await fresh.handle.close();
  assertCleanStderr('A5-fresh', fresh.handle, freshClose.stderr);

  const plain = await collect('A5-plain', `plain-${BASELINE_MODEL}`, ['--model', BASELINE_MODEL]);
  const plainClose = await plain.handle.close();
  assertCleanStderr('A5-plain', plain.handle, plainClose.stderr);

  const saved = await collect('A5-saved', `thinking-${BASELINE_MODEL}-high`, ['--model', BASELINE_MODEL]);
  const savedClose = await saved.handle.close();
  assertCleanStderr('A5-saved', saved.handle, savedClose.stderr);

  check('A5-equal-plain', 'restored plain session equals the fresh baseline', plain.snapshot, fresh.snapshot);
  check('A5-equal-saved', 'restored saved-High session equals the fresh baseline', saved.snapshot, fresh.snapshot);
}

/** A6: switching models mid-session and restoring another saved session. */
async function switchingAndSwitchSession(workspace, fixtures) {
  const id = 'A6';
  const handle = await openReplay(workspace, fixtures, 'thinking-gpt-oss_20b-low',
    ['--cloud-reasoning', 'low', '--model', 'gpt-oss:20b']);
  try {
    check(`${id}-start`, 'startup restores the saved Low', (await handle.state()).thinkingLevel, 'low');
    await handle.data({ type: 'set_model', provider: PROVIDER, modelId: 'gpt-oss:120b' });
    let state = await handle.state();
    check(`${id}-switch`, 'switching to the other GPT-OSS model uses its per-model default', state.thinkingLevel, 'low');
    check(`${id}-switch-model`, 'the switch changed the model', state.model.id, 'gpt-oss:120b');
    await handle.data({ type: 'set_thinking_level', level: 'xhigh' });
    check(`${id}-clamp`, 'a hidden Xhigh clamps to High', (await handle.state()).thinkingLevel, 'high');
    await handle.data({ type: 'set_model', provider: PROVIDER, modelId: 'gpt-oss:20b' });
    check(`${id}-back`, 'switching back applies the first model default', (await handle.state()).thinkingLevel, 'low');

    const target = join(handle.runDir, 'restored-120b-max.jsonl');
    copyFileSync(fixtures['thinking-gpt-oss_120b-max'], target);
    const switched = await handle.rpc({ type: 'switch_session', sessionPath: target });
    check(`${id}-switch-ok`, 'switch_session succeeded', switched.success, true);
    state = await handle.state();
    check(`${id}-restore`, 'the second saved session restores its clamped level', state.thinkingLevel, 'high');
    check(`${id}-model-precedence`, 'CLI --model still wins over the saved model_change',
      state.model.id, 'gpt-oss:20b');
    check(`${id}-file`, 'the restored session file is the switched one', resolve(state.sessionFile ?? ''), resolve(target));
  } finally {
    const { stderr } = await handle.close();
    assertCleanStderr(id, handle, stderr);
  }
}

/** A7: a saved session with no thinking entry does not inherit modelThinkingLevels. */
async function missingThinkingEntry(workspace, fixtures) {
  for (const requested of ['low', 'high']) {
    const id = `A7-${requested}`;
    const handle = await openReplay(workspace, fixtures, 'plain-gpt-oss_20b',
      ['--cloud-reasoning', requested, '--model', 'gpt-oss:20b']);
    try {
      // sdk.ts: hasThinkingEntry=false -> getDefaultThinkingLevel() ?? DEFAULT_THINKING_LEVEL
      // ('medium'), then clamped; the per-model settings entry is NOT consulted on restore.
      check(`${id}-state`, 'no saved thinking entry falls back to Pi default Medium (clamped)',
        (await handle.state()).thinkingLevel, 'medium');
      await handle.prompt('Answer briefly.');
      check(`${id}-body`, 'the request carries the Medium fallback, not the requested level',
        handle.requests()[0].reasoning_effort, 'medium');
    } finally {
      const { stderr } = await handle.close();
      assertCleanStderr(id, handle, stderr);
    }
  }
}

function report() {
  const shorten = (value) => {
    const text = String(value);
    return text.length > 110 ? text.slice(0, 107) + '...' : text;
  };
  const rows = checks.map((row) => ({ ...row, cells: [row.id, row.claim, row.expected, row.observed].map(shorten) }));
  const columns = ['id', 'claim', 'expected', 'observed'];
  const widths = columns.map((_, index) => Math.max(...rows.map((row) => row.cells[index].length), columns[index].length));
  const line = (cells) => '| ' + cells.map((cell, index) => cell.padEnd(widths[index])).join(' | ') + ' |';
  console.log('\n=== REPLAY RESULTS ===');
  console.log(line(columns));
  console.log('|' + widths.map((width) => '-'.repeat(width + 2)).join('|') + '|');
  for (const row of rows) console.log(line(row.cells) + (row.pass ? '' : '  <-- FAIL'));
  const groups = new Map();
  for (const row of checks) {
    const group = row.id.match(/^A\d+/)?.[0] ?? row.id;
    const entry = groups.get(group) ?? { passed: 0, total: 0 };
    entry.total++;
    if (row.pass) entry.passed++;
    groups.set(group, entry);
  }
  console.log('\n=== GROUP SUMMARY ===');
  console.log('| group | assertion | passed/total |');
  console.log('|-------|-----------|--------------|');
  const names = {
    A0: 'transport blocks every socket/DNS/TLS/fetch path',
    A1: 'startup restore + documented clamp, both GPT-OSS IDs, seven saved levels',
    A2: 'get_state reports the effective restored level, not the requested one',
    A3: 'no --cloud-reasoning: restored state does not enable unsupported controls',
    A4: 'materialized budget reserve is the operative compaction threshold after restore',
    A5: 'restored non-GPT-OSS session equals the fresh baseline',
    A6: 'mid-session model switching and switch_session restore',
    A7: "a session without a saved thinking entry falls back to Pi's Medium default",
  };
  for (const [group, entry] of groups) {
    console.log(`| ${group} | ${names[group] ?? 'scenario'} | ${entry.passed}/${entry.total} |`);
  }
  const passed = checks.filter((row) => row.pass).length;
  console.log(`\n${passed}/${checks.length} checks passed; ${failures.length} failure(s)`);
  for (const failure of failures) console.error('FAIL', failure.id, failure.claim, '| expected', failure.expected, '| observed', failure.observed);
  return failures.length === 0;
}

async function main() {
  const workspace = mkdtempSync(join(tmpdir(), 'pi-replay-'));
  let ok = false;
  try {
    const fixtures = writeAll(join(workspace, 'fixtures'), { cwd: workspace });
    transportCanary();
    await restoreMatrix(workspace, fixtures);
    await effectiveNotRequested(workspace, fixtures);
    await baselineMetadata(workspace, fixtures);
    await budgetOnRestoredSession(workspace, fixtures);
    await nonGptOssBaseline(workspace, fixtures);
    await switchingAndSwitchSession(workspace, fixtures);
    await missingThinkingEntry(workspace, fixtures);
    ok = report();
  } catch (error) {
    failures.push({ id: 'SCENARIO', claim: 'scenario completed', expected: 'no exception', observed: String(error?.stack ?? error) });
    console.error(error);
    report();
  } finally {
    if (keep) console.error(`kept workspace ${workspace}`);
    else rmSync(workspace, { recursive: true, force: true });
  }
  const summary = {
    node: process.execPath,
    nodeVersion: process.version,
    cwd: ROOT,
    checks: checks.length,
    passed: checks.filter((row) => row.pass).length,
    failed: failures.length,
  };
  console.log(JSON.stringify(summary));
  process.exit(ok && failures.length === 0 ? 0 : 1);
}

await main();
