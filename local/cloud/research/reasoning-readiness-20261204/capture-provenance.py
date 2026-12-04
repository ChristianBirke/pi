"""Summarize transferred evidence and hash only the source files used in this assessment."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = HERE.parent / 'maximal-limits-20261204'
sources = [
    'packages/ai/src/api/openai-completions.ts',
    'packages/ai/src/api/simple-options.ts',
    'packages/ai/src/models.ts',
    'packages/ai/src/providers/model-schema.ts',
    'packages/ai/catalog/reasoning.ts',
    'packages/coding-agent/src/core/model-config.ts',
    'packages/coding-agent/src/core/sdk.ts',
    'packages/coding-agent/src/core/defaults.ts',
    'packages/coding-agent/src/core/agent-session.ts',
    'packages/coding-agent/src/modes/rpc/rpc-mode.ts',
]
commit = '867444aa64f64a5dd69efe74a620530fa5fd37ea'
hashes = []
for path in sources:
    pinned = subprocess.check_output(['git', 'show', f'{commit}:{path}'], cwd=ROOT)
    current = (ROOT / path).read_bytes()
    assert pinned == current, f'Source drift: {path}'
    hashes.append({'path': path, 'sha256': sha256(pinned).hexdigest(), 'matchesPinnedCommit': True})
matrix = json.loads((BASE / 'matrix.json').read_text())
public = json.loads((BASE / 'public-evidence.json').read_text())
hosted = json.loads((BASE / 'hosted-results.json').read_text())
selected = ['gpt-oss:20b', 'gpt-oss:120b', 'deepseek-v4-pro:0813', 'deepseek-v4.1-flash', 'deepseek-v4.1-flash:1017']
rows = []
for name in selected:
    model = next(m for m in matrix['models'] if m['id'] == name)
    evidence = next(m for m in public['models'] if m['id'] == name)
    rows.append({'id': name, 'registryContextTokens': model['registryContextTokens'],
        'contextSource': model['contextSource'], 'registryDigest': evidence['registry']['sha256'],
        'apiReportedOutputCeilingTokens': model['apiReportedOutputCeilingTokens'],
        'transferredConfiguredMaxTokens': model['configuredMaxTokens'], 'thinking': model['thinking'],
        'hostedObservations': [r for r in hosted['results'] if r['model'] == name]})
inputs = [{'path': str(path.relative_to(ROOT)), 'sha256': sha256(path.read_bytes()).hexdigest()}
          for path in [BASE / n for n in ['report.md', 'matrix.json', 'hosted-results.json', 'public-evidence.json']]]
result = {'checkedAt': datetime.now(timezone.utc).isoformat(), 'piCommit': commit,
          'inferenceRequestsThisAssessment': 0, 'authReadsThisAssessment': 0,
          'sources': hashes, 'transferredInputs': inputs, 'selectedEvidence': rows,
          'currentCatalogOrProfilesUsedAsBaseline': False}
(HERE / 'provenance.json').write_text(json.dumps(result, indent=2) + '\n')
print('PASS pinned source matches; transferred evidence parsed; provenance.json written')
