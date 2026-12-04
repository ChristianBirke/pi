// Saved-session fixtures in the pinned Pi 1.8.0 session format (version 3).
//
// Format, verified against the pinned source:
//   * packages/coding-agent/src/core/session-manager.ts — SessionHeader {type:'session',
//     version:3, id, timestamp, cwd}, SessionEntryBase {type, id, parentId, timestamp},
//     ModelChangeEntry {type:'model_change', provider, modelId},
//     ThinkingLevelChangeEntry {type:'thinking_level_change', thinkingLevel},
//     SessionMessageEntry {type:'message', message: AgentMessage}.
//   * Thinking state persists ONLY as `thinking_level_change` entries. Restore walks the
//     branch path and starts at "off" when no such entry exists
//     (getSessionContextSettings), and sdk.ts restores that raw level only when the session
//     has messages (hasExistingSession) and the CLI did not pass --thinking/--model:<level>.
//   * The restored model comes from the last assistant message or model_change entry, but
//     ONLY when the CLI passes no --model. The launcher always passes --model, so a replayed
//     session runs on the launcher-selected model (see VALIDATION.md).
//
// The long variant carries ~60000 text tokens and a recorded assistant usage of 60000 input
// tokens, so Pi's compaction accounting can be exercised against a saved conversation. Keep
// the usage value and the text estimate consistent: estimateContextTokens prefers the last
// assistant message's usage, while the cut-point search walks per-message text estimates.

import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

export const PROVIDER = 'ollama-cloud';
export const GPT_OSS = ['gpt-oss:20b', 'gpt-oss:120b'];
export const BASELINE_MODEL = 'deepseek-v4.1-flash';
export const SAVED_LEVELS = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];

const EPOCH = new Date(0).toISOString();
const LONG_TURNS = 6;
const LONG_CHARS = 20000; // ~5000 tokens per message; 12 messages -> ~60000 tokens
export const LONG_RECORDED_INPUT = 60000; // must exceed contextWindow - profileReserve
export const LONG_WORDS = 'saved session replay context '; // 29 chars per repetition

function filler(chars) {
  return LONG_WORDS.repeat(Math.ceil(chars / LONG_WORDS.length)).slice(0, chars);
}

function usage(input, output = 8) {
  return {
    input, output, cacheRead: 0, cacheWrite: 0, totalTokens: input + output,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
  };
}

/** Build one session header plus a model_change entry; returns {entries, parent}. */
function start({ id, cwd, model, extra }) {
  const entries = [
    { type: 'session', version: 3, id, timestamp: EPOCH, cwd },
    { type: 'model_change', id: 'model-0', parentId: null, timestamp: EPOCH, provider: PROVIDER, modelId: model },
  ];
  return { entries, parent: 'model-0' };
}

function user(entries, parent, index, text) {
  const id = `user-${index}`;
  entries.push({
    type: 'message', id, parentId: parent, timestamp: EPOCH,
    message: { role: 'user', content: text, timestamp: index * 2 },
  });
  return id;
}

function assistant(entries, parent, index, { model, text, input }) {
  const id = `assistant-${index}`;
  entries.push({
    type: 'message', id, parentId: parent, timestamp: EPOCH,
    message: {
      role: 'assistant', content: [{ type: 'text', text }], timestamp: index * 2 + 1,
      api: 'openai-completions', provider: PROVIDER, model, stopReason: 'stop', usage: usage(input),
    },
  });
  return id;
}

function thinking(entries, parent, level) {
  const id = `thinking-${entries.length}`;
  entries.push({ type: 'thinking_level_change', id, parentId: parent, timestamp: EPOCH, thinkingLevel: level });
  return id;
}

/**
 * Session with a saved thinking level for `model`.
 * `level === null` produces the plain variant with no thinking_level_change entry.
 */
export function thinkingSession({ id, cwd, model, level }) {
  const { entries } = start({ id: `${id}-${model}-${level ?? 'none'}`, cwd, model });
  const u = user(entries, 'model-0', 0, 'Earlier saved question about the repository.');
  const a = assistant(entries, u, 0, { model, text: 'Earlier saved answer.', input: 120 });
  if (level !== null) thinking(entries, a, level);
  return entries;
}

/** Long saved session; the final assistant message records a large context. */
export function longSession({ id, cwd, model }) {
  const { entries } = start({ id: `${id}-${model}`, cwd, model });
  let parent = 'model-0';
  for (let turn = 0; turn < LONG_TURNS; turn++) {
    const last = turn === LONG_TURNS - 1;
    parent = user(entries, parent, turn, filler(LONG_CHARS));
    parent = assistant(entries, parent, turn, {
      model,
      text: filler(LONG_CHARS),
      input: last ? LONG_RECORDED_INPUT : 4000,
    });
  }
  return entries;
}

export function serialize(entries) {
  return entries.map((entry) => JSON.stringify(entry)).join('\n') + '\n';
}

export function writeSession(path, entries) {
  writeFileSync(path, serialize(entries));
  return path;
}

/** Write every fixture variant under `dir`; returns a map of name -> path. */
export function writeAll(dir, { cwd = dir } = {}) {
  mkdirSync(dir, { recursive: true });
  const fixtures = {};
  for (const model of GPT_OSS) {
    for (const level of SAVED_LEVELS) {
      const name = `thinking-${model.replace(':', '_')}-${level}`;
      fixtures[name] = writeSession(join(dir, `${name}.jsonl`),
        thinkingSession({ id: `7f368fe5-${model}-${level}`, cwd, model, level }));
    }
    fixtures[`plain-${model.replace(':', '_')}`] = writeSession(
      join(dir, `plain-${model.replace(':', '_')}.jsonl`),
      thinkingSession({ id: `7f368fe5-plain-${model}`, cwd, model, level: null }),
    );
    fixtures[`long-${model.replace(':', '_')}`] = writeSession(
      join(dir, `long-${model.replace(':', '_')}.jsonl`),
      longSession({ id: `7f368fe5-long-${model}`, cwd, model }),
    );
  }
  fixtures[`thinking-${BASELINE_MODEL}-high`] = writeSession(
    join(dir, `thinking-${BASELINE_MODEL}-high.jsonl`),
    thinkingSession({ id: `7f368fe5-${BASELINE_MODEL}-high`, cwd, model: BASELINE_MODEL, level: 'high' }),
  );
  fixtures[`plain-${BASELINE_MODEL}`] = writeSession(
    join(dir, `plain-${BASELINE_MODEL}.jsonl`),
    thinkingSession({ id: `7f368fe5-plain-${BASELINE_MODEL}`, cwd, model: BASELINE_MODEL, level: null }),
  );
  fixtures[`long-${BASELINE_MODEL}`] = writeSession(
    join(dir, `long-${BASELINE_MODEL}.jsonl`),
    longSession({ id: `7f368fe5-long-${BASELINE_MODEL}`, cwd, model: BASELINE_MODEL }),
  );
  return fixtures;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const out = process.argv[2];
  if (!out) {
    console.error('usage: node fixtures.mjs <output-dir>');
    process.exit(2);
  }
  const fixtures = writeAll(out);
  for (const [name, path] of Object.entries(fixtures)) console.log(`${name}\t${path}`);
}
