// Trusted launcher-only entry point; Pi's loader resolves these public exports to its own dist.
import { readFileSync } from 'node:fs';
import { compact, generateBranchSummary, type ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { installSummaryPolicy, parsePolicy, type SummaryPolicy } from './handler.ts';

export default function summaryPolicy(pi: ExtensionAPI): void {
  let policy: SummaryPolicy | undefined;
  try {
    const path = process.env.PI_CLOUD_SUMMARY_POLICY;
    if (path) policy = parsePolicy(JSON.parse(readFileSync(path, 'utf8')));
  } catch { /* Keep cancellation handlers installed when configuration is invalid. */ }
  installSummaryPolicy(pi, { compact, generateBranchSummary }, policy);
}
