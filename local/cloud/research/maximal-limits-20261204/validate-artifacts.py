"""Validate research consistency without network, credentials, inference or external writes."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
matrix = json.loads((HERE / 'matrix.json').read_text())
policy = json.loads((HERE.parents[1] / 'catalog.json').read_text())
offline = json.loads((HERE / 'offline-results.json').read_text())
plan = json.loads((HERE / 'proposed-settings.json').read_text())
assert len(matrix['models']) == len(policy['models']) == matrix['modelCount']
assert {m['id'] for m in matrix['models']} == {m['id'] for m in policy['models']}
assert matrix['catalogSha256'] == sha256((HERE.parents[1] / 'catalog.json').read_bytes()).hexdigest()
assert offline['transportCalls'] == matrix['modelCount'] * 5 + 3
assert len(plan['catalogChangesMaxProfile']) == 11
for model in matrix['models']:
    assert model['defaultProfile']['maxTokens'] <= model['apiReportedOutputCeilingTokens']
    assert model['maxCapabilityProfile']['maxTokens'] <= min(model['registryContextTokens'], model['apiReportedOutputCeilingTokens'])
    assert model['measuredMaximumGeneratedLengthTokens'] is None
    assert len(model['occupancyExamples']) == 5
    assert (HERE / model['modelPageText']).is_file()
for path, digest in matrix['sourceHashes'].items():
    assert sha256((ROOT / path).read_bytes()).hexdigest() == digest, path
for path in HERE.glob('*.json'):
    json.loads(path.read_text())
for path in HERE.glob('*.py'):
    ast.parse(path.read_text(), filename=str(path))
for path in HERE.rglob('*'):
    if path.is_file():
        text = path.read_text()
        assert not re.search(r'Bearer [a-zA-Z0-9_-]{20,}|PI_OLLAMA_CLOUD_KEY["\s]*[:=]["\s]*[a-zA-Z0-9_-]{20,}', text), path
print(f'PASS artifact consistency: {matrix["modelCount"]} models, 11 proposed MAX increases; JSON/Python syntax, source hashes and secret-pattern scan')
