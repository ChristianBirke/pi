"""Build research profiles from current catalog and captured evidence; never alter integration."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
catalog = json.loads((HERE.parents[1] / 'catalog.json').read_text())
public = json.loads((HERE / 'public-evidence.json').read_text())
offline = json.loads((HERE / 'offline-results.json').read_text())
hosted = json.loads((HERE / 'hosted-results.json').read_text())
pages = {m['id']: m for m in public['models']}
simulations = {m['id']: m for m in offline['results']}
publisher = {
 'glm-5.2': ('128K', 131072, 'https://docs.z.ai/guides/llm/glm-5.2'),
 'glm-5.3': ('128K', 131072, 'https://docs.z.ai/guides/llm/glm-5.3'),
 'glm-5.3-flash': ('128K', 131072, 'https://docs.z.ai/guides/llm/glm-5.3-flash'),
 'glm-5.4': ('128K', 131072, 'https://docs.z.ai/guides/llm/glm-5.4'),
 'ergo': ('128K', 131072, 'https://ollama.com/library/ergo'),
 'gpt-oss:20b': ('131072', 131072, 'https://developers.openai.com/api/docs/models/gpt-oss-20b'),
 'gpt-oss:120b': ('131072', 131072, 'https://developers.openai.com/api/docs/models/gpt-oss-120b'),
}
for model in catalog['models']:
    if model['id'].startswith('deepseek-'):
        publisher[model['id']] = ('384K', 393216, 'https://api-docs.deepseek.com/quick_start/pricing/')

def clamp(context, input_tokens, budget):
    room = context - input_tokens - max(4096, (input_tokens * 15 + 99) // 100)
    if room < 32768:
        room = min(32768, context - input_tokens - 4096)
    return min(budget, max(1, room))

models = []
table = ['| Model | Context C | API ceiling S | Current B | DEFAULT B | MAX B | 75% input: current / MAX | 90% input: current / MAX | Published output |',
         '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |']
for model in sorted(catalog['models'], key=lambda m: m['id']):
    name = model['id']
    evidence = pages[name]
    config = evidence['registry']['data']
    assert config['context_length'] == model['contextWindow']
    assert evidence['registry']['sha256'] == model['contextSource'].split('sha256:')[1]
    assert evidence['manifest']['data']['config']['digest'] == 'sha256:' + evidence['registry']['sha256']
    published = publisher.get(name)
    ceiling = model['servedMaxTokens']
    maximum = min(ceiling, published[1]) if published else ceiling
    c = model['contextWindow']
    documented = {'label': published[0], 'source': published[2], 'checkedDate': '2026-12-04',
                  'profileInterpretationTokens': published[1],
                  'rounding': 'K kept as publisher label; binary interpretation for profile is a policy choice, not publisher exact integer'} if published else None
    thinking = {'advertised': 'thinking' in model['capabilities'],
                'configuredPiReasoning': False, 'configuredThink': False,
                'hostedNamedLevelsVerified': None,
                'documentedControl': 'reasoning_effort / reasoning.effort; exact hosted model levels not retrieved',
                'source': 'https://docs.ollama.com/api/openai-compatibility'}
    if name.startswith('gpt-oss:'):
        thinking['documentedControl'] = 'low/medium/high; none maps to low, cannot disable (Ollama compatibility docs)'
    elif name in ('glm-5.3', 'glm-5.3-flash', 'glm-5.4'):
        thinking['publisherControl'] = 'always reasoning; low/high/max; hosted mapping not verified'
    elif name.startswith('deepseek-'):
        thinking['publisherControl'] = 'non-thinking and thinking supported; hosted effort ladder unverified'
    occupancy = []
    for fraction in (0.25, 0.5, 0.75, 0.9, 0.98):
        n = int(c * fraction)
        current = clamp(c, n, model['maxTokens'])
        actual = next(row for row in simulations[name]['occupancies'] if row['fraction'] == fraction)
        assert actual['actualMaxTokens'] == current
        occupancy.append({'fraction': fraction, 'estimatedInputTokens': n,
                          'currentBudget': current, 'defaultBudget': clamp(c,n,65536),
                          'maxProfileBudget': clamp(c,n,maximum),
                          'experimentalApiEnvelopeBudget': clamp(c,n,ceiling)})
    notes = []
    if name in ('glm-5.3','glm-5.3-flash','glm-5.4'):
        notes.append('API ceiling exceeds documented output; MAX keeps documented 128K policy; larger ceiling experimental only')
    if c == 131072:
        notes.append('Shared context plus safety margin prevents full 131072 output even at minimal input')
    if name.startswith('nemotron'):
        notes.append('Model page advertises 1M architecture; served registry remains 262144')
    if name == 'minimax-m3':
        notes.append('Model page says up to 1M with 512K minimum; served exact context is 512000')
    if not published:
        notes.append('MAX is a bounded request-envelope proposal, not a proven generation maximum; acceptance at raised budget pending')
    result = {'id': name, 'registryContextTokens': c, 'contextSource': model['contextSource'],
              'contextManifest': model['contextManifest'], 'registryVerifiedAt': evidence['checkedAt'],
              'registryRemoteModel': config.get('remote_model'), 'registryDigestVerified': True,
              'apiReportedOutputCeilingTokens': ceiling, 'apiCeilingCheckedAt': model['outputCheckedAt'],
              'apiCeilingMethod': 'prior numeric HTTP400 validation; not repeated here',
              'apiCeilingSource': model['outputSource'], 'configuredMaxTokens': model['maxTokens'],
              'configuredAcceptanceStatus': 200, 'configuredAcceptanceProvenance': '../../output-limits.json',
              'publishedOutputMaximum': documented, 'architectureContextMaximumTokens': None,
              'architectureContextEvidence': 'Exact theoretical maximum not established; rounded model-page claims and contradictions are documented in report. Served registry value is authoritative for this profile.',
              'measuredMaximumGeneratedLengthTokens': None,
              'actualShortProbeObservations': [r for r in hosted['results'] if r['model'] == name],
              'usefulContextQualityMeasured': False, 'independentReasoningMaximumTokens': None,
              'sharedInputOutputPolicy': 'Pi uses one context window for estimated input plus output and margin; hosted accounting not benchmarked per model',
              'thinking': thinking, 'rateTokensPerMinute': None, 'rateRequestsPerMinute': None,
              'serviceTimeoutSeconds': None, 'streamDurationLimitSeconds': None,
              'clientTimeoutPolicy': 'Pi SDK request timeout and HTTP idle default 300000ms; T3 worker duration limit unknown',
              'defaultProfile': {'maxTokens': 65536, 'contextWindow': c, 'thinking': 'existing lowest/off behavior until verified control mapping'},
              'maxCapabilityProfile': {'maxTokens': maximum, 'contextWindow': c,
                    'status': 'proposal', 'basis': 'published output and API envelope' if published else 'API envelope only; experimental generation capability',
                    'thinking': 'highest verified hosted effort for complex tasks after model-level mapping validation; not currently configurable'},
              'experimentalApiEnvelope': {'maxTokens': ceiling, 'fullGenerationValidated': False},
              'occupancyExamples': occupancy, 'bottleneck': 'context clamp near fullness; startup snapshots; reasoning controls hidden' + ('; chosen 128K cap below API ceiling' if ceiling > model['maxTokens'] else ''),
              'modelPage': evidence['page']['url'], 'modelPageText': evidence['page']['localText'], 'notes': notes}
    models.append(result)
    p75, p90 = occupancy[2:4]
    label = published[0] if published else 'unknown'
    table.append(f"| {name} | {c:,} | {ceiling:,} | {model['maxTokens']:,} | 65,536 | {maximum:,} | {p75['currentBudget']:,} / {p75['maxProfileBudget']:,} | {p90['currentBudget']:,} / {p90['maxProfileBudget']:,} | {label} |")

sources = ['local/cloud/cloud.py', 'local/cloud/fetch-guard.mjs', 'local/cloud/check-rpc.py',
           'packages/ai/src/api/simple-options.ts', 'packages/ai/src/utils/estimate.ts',
           'packages/ai/src/api/openai-completions.ts', 'packages/ai/src/utils/overflow.ts',
           'packages/coding-agent/src/core/settings-defaults.ts', 'packages/coding-agent/src/core/settings-schema.ts',
           'packages/coding-agent/src/core/settings-manager.ts', 'packages/coding-agent/src/core/sdk.ts',
           'packages/coding-agent/src/core/agent-session.ts', 'packages/coding-agent/src/core/tools/truncate.ts',
           'packages/coding-agent/src/core/compaction/compaction.ts']
output = {'schemaVersion': 1, 'checkedAt': datetime.now(timezone.utc).isoformat(),
          'catalogSha256': sha256((HERE.parents[1] / 'catalog.json').read_bytes()).hexdigest(),
          'piCommit': '867444aa64f64a5dd69efe74a620530fa5fd37ea', 'piVersion': '1.8.0',
          't3Version': '0.1.13', 't3Commit': 'bc0f04da94f6', 'modelCount': len(models),
          'unknownMeaning': 'null means unknown or not measured, never zero or unsupported',
          'liveConfigChangesApplied': False, 'models': models,
          'sourceHashes': {path: sha256((ROOT / path).read_bytes()).hexdigest() for path in sources}}
(HERE / 'matrix.json').write_text(json.dumps(output, indent=2)+'\n')
(HERE / 'matrix.md').write_text('\n'.join(table)+'\n')
# A concrete reviewable plan, not an accepted launcher input or a replacement catalog.
plan = {'status': 'PROPOSED ONLY; do not use as live catalog',
        'catalogChangesMaxProfile': [{'id': m['id'], 'oldMaxTokens': m['configuredMaxTokens'],
         'proposedMaxTokens': m['maxCapabilityProfile']['maxTokens'], 'basis': m['maxCapabilityProfile']['basis']}
         for m in models if m['maxCapabilityProfile']['maxTokens'] != m['configuredMaxTokens']],
        'defaultProfileMaxTokens': 65536,
        'launcherSettingsExample': {'compaction': {'enabled': True, 'keepRecentTokens': 32768,
          'modelOverrides': {'ollama-cloud/' + m['id']: {'reserveTokens': m['registryContextTokens'] -
             ((m['registryContextTokens'] - 32768) * 100 // 115) + 16384} for m in models}}},
        'defaultResponseTargetTokens': 32768,
        'note': 'Reserve example targets 32K ordinary responses beneath a 64K allowed ceiling, plus 16K tool growth, using the existing 15% estimator margin. Dynamic MAX reserve needs request policy code, especially when output approaches C.'}
(HERE / 'proposed-settings.json').write_text(json.dumps(plan, indent=2)+'\n')
print(f'PASS matrix: {len(models)} models, live registry digests and offline clamp examples verified')
