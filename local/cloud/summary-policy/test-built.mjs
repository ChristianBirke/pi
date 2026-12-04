// Exercise installed dist exports used by Pi's extension-loader aliases.
import { compact, generateBranchSummary } from '../../../packages/coding-agent/dist/index.js';
import { streamSimple } from '../../../packages/ai/dist/api/openai-completions.js';
import { runSuite } from './test-suite.mjs';
await runSuite({ compact, generateBranchSummary }, streamSimple, 'built');
