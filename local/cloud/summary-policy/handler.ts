// Classify and bound only explicit Pi summary hook operations.
import type { compact, generateBranchSummary, ExtensionAPI, ExtensionContext, SessionEntry } from '@earendil-works/pi-coding-agent';

export interface SummaryPolicy {
  version: 1;
  modelIds: string[];
  maxTokens: number;
  timeoutMs: number;
  branchReserveTokens: number;
}

type Algorithms = { compact: typeof compact; generateBranchSummary: typeof generateBranchSummary };

/** Validate launcher-owned JSON before it can authorize summary requests. */
export function parsePolicy(value: unknown): SummaryPolicy {
  if (!value || typeof value !== 'object') throw new Error('Invalid summary policy');
  const p = value as Record<string, unknown>;
  if (p.version !== 1 || !Array.isArray(p.modelIds) || p.modelIds.length === 0 ||
      !p.modelIds.every(id => typeof id === 'string' && /^[a-z0-9][a-z0-9._:-]*$/.test(id) && !id.endsWith(':cloud')) ||
      !Number.isInteger(p.maxTokens) || Number(p.maxTokens) < 1 || Number(p.maxTokens) > 8192 ||
      !Number.isInteger(p.timeoutMs) || Number(p.timeoutMs) < 1 || Number(p.timeoutMs) > 120000 ||
      !Number.isInteger(p.branchReserveTokens) || Number(p.branchReserveTokens) < Number(p.maxTokens)) {
    throw new Error('Invalid summary policy');
  }
  return p as unknown as SummaryPolicy;
}

/** Install fail-closed summary hooks without changing ordinary turns or tools. */
export function installSummaryPolicy(pi: ExtensionAPI, algorithms: Algorithms, policy: SummaryPolicy | undefined): void {
  const reportFailure = (ctx: ExtensionContext) => {
    // Error text from transports can contain credentials. Emit a fixed diagnostic only.
    try { ctx.ui.notify('Bounded summary cancelled; history retained. Check summary policy, abort, timeout or provider failure.', 'warning'); } catch { /* Cancellation must still reach Pi. */ }
  };

  async function run<T>(ctx: ExtensionContext, signal: AbortSignal,
      operation: (model: NonNullable<ExtensionContext['model']>, stream: Parameters<typeof compact>[7], signal: AbortSignal) => Promise<T>): Promise<T> {
    if (!policy) throw new Error('Summary policy unavailable');
    const model = ctx.model;
    if (!model || model.provider !== 'ollama-cloud' || model.api !== 'openai-completions' ||
        model.baseUrl !== 'https://ollama.com/v1' || !policy.modelIds.includes(model.id) ||
        policy.branchReserveTokens >= model.contextWindow) throw new Error('Summary model rejected');
    const boundedModel = { ...model, maxTokens: Math.min(model.maxTokens, policy.maxTokens) };
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort();
    const timer = setTimeout(abort, policy.timeoutMs);
    let calls = 0;
    try {
      controller.signal.throwIfAborted();
      const stream: NonNullable<Parameters<typeof compact>[7]> = async (requestModel, context, options) => {
        controller.signal.throwIfAborted();
        if (++calls > 2 || requestModel !== boundedModel) throw new Error('Summary request budget exhausted');
        // Registry resolves existing runtime auth only now. No provider registration or key discovery here.
        const upstream = ctx.modelRegistry.streamSimple(requestModel, context, {
          ...options, maxTokens: boundedModel.maxTokens, maxRetries: 0,
          timeoutMs: policy.timeoutMs, signal: controller.signal,
          fetch: async (input, init) => {
            const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
            if (url.href !== 'https://ollama.com/v1/chat/completions') throw new Error('Summary endpoint rejected');
            // HTTP body is a wire boundary; enforce the exact selected, allowlisted model again.
            const body = JSON.parse(String(init?.body)) as { model?: unknown };
            if (body.model !== model.id) throw new Error('Summary wire model rejected');
            return globalThis.fetch(input, { ...init, redirect: 'error' });
          },
        });
        const response = await Promise.race([
          upstream.result(),
          new Promise<never>((_, reject) => {
            if (controller.signal.aborted) reject(new Error('Summary aborted'));
            else controller.signal.addEventListener('abort', () => reject(new Error('Summary aborted')), { once: true });
          }),
        ]);
        controller.signal.throwIfAborted();
        if (response.stopReason !== 'stop' || response.content.some(block => block.type === 'toolCall') ||
            !response.content.some(block => block.type === 'text' && block.text.trim())) {
          throw new Error('Summary incomplete');
        }
        // Upstream compact consumes result() only; retain the actual stream and response/usage.
        return upstream;
      };
      const result = await operation(boundedModel, stream, controller.signal);
      controller.signal.throwIfAborted();
      return result;
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', abort);
    }
  }

  pi.on('session_before_compact', async (event, ctx) => {
    try {
      const compaction = await run(ctx, event.signal, (model, stream, signal) => {
        const preparation = event.preparation;
        const previous = [...event.branchEntries].reverse().find(entry => entry.type === 'compaction');
        const tracked = previous && ownFiles(previous);
        const fileOps = tracked ? {
          ...preparation.fileOps,
          read: new Set([...preparation.fileOps.read, ...tracked.readFiles]),
          edited: new Set([...preparation.fileOps.edited, ...tracked.modifiedFiles]),
        } : preparation.fileOps;
        return algorithms.compact({ ...preparation, fileOps }, model, undefined, undefined,
          event.customInstructions, signal, ctx.thinkingLevel, stream, undefined, { enabled: false, maxRetries: 0, baseDelayMs: 0 });
      });
      return { compaction: { ...compaction, details: { ...(compaction.details as { readFiles: string[]; modifiedFiles: string[] }), summaryPolicy: 1 } } };
    } catch {
      reportFailure(ctx);
      return { cancel: true };
    }
  });

  pi.on('session_before_tree', async (event, ctx) => {
    if (!event.preparation.userWantsSummary || event.preparation.entriesToSummarize.length === 0) return;
    try {
      const result = await run(ctx, event.signal, (model, stream, signal) => algorithms.generateBranchSummary(
        event.preparation.entriesToSummarize.map(entry => ownFiles(entry) ? { ...entry, fromHook: false } as SessionEntry : entry), {
          model, signal, thinkingLevel: ctx.thinkingLevel, streamFn: stream,
          reserveTokens: policy!.branchReserveTokens,
          customInstructions: event.preparation.customInstructions,
          replaceInstructions: event.preparation.replaceInstructions,
          retry: { enabled: false, maxRetries: 0, baseDelayMs: 0 },
        }));
      if (result.aborted || result.error || !result.summary) throw new Error('Branch summary failed');
      return { summary: { summary: result.summary, usage: result.usage,
        details: { readFiles: result.readFiles ?? [], modifiedFiles: result.modifiedFiles ?? [], summaryPolicy: 1 } } };
    } catch {
      reportFailure(ctx);
      return { cancel: true };
    }
  });
}

// Persisted session entries are a trust boundary. Recognize only our versioned file-list schema.
function ownFiles(entry: SessionEntry): { readFiles: string[]; modifiedFiles: string[] } | undefined {
  if (entry.type !== 'compaction' && entry.type !== 'branch_summary') return;
  const details = entry.details as Record<string, unknown> | undefined;
  if (details?.summaryPolicy !== 1 || !Array.isArray(details.readFiles) || !Array.isArray(details.modifiedFiles) ||
      !details.readFiles.every(path => typeof path === 'string') || !details.modifiedFiles.every(path => typeof path === 'string')) return;
  return { readFiles: details.readFiles, modifiedFiles: details.modifiedFiles };
}
