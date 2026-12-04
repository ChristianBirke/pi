// Exercise pinned source algorithms through a fake hosted SSE transport.
import { compact } from '../../../packages/coding-agent/src/core/compaction/compaction.ts';
import { generateBranchSummary } from '../../../packages/coding-agent/src/core/compaction/branch-summarization.ts';
import { streamSimple } from '../../../packages/ai/src/api/openai-completions.ts';
import { runSuite } from './test-suite.mjs';
await runSuite({ compact, generateBranchSummary }, streamSimple, 'source');
