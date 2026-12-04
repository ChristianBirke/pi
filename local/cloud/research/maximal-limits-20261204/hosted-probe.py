"""Three bounded direct hosted probes. Uses existing credential resolution; stores no content/key."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import cloud

def probe(key, model, field, budget, acceptance_only):
    body = {'model': model, 'messages': [{'role': 'user', 'content':
            'Print the integers 1 through 100, each on a separate line. No introduction.'}],
            'stream': True, 'stream_options': {'include_usage': True}, 'think': False, field: budget}
    request = urllib.request.Request(cloud.ENDPOINT + '/chat/completions',
              headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
              data=json.dumps(body).encode())
    result = {'model': model, 'field': field, 'budget': budget, 'acceptanceOnly': acceptance_only,
              'endpoint': cloud.ENDPOINT + '/chat/completions', 'checkedAt': datetime.now(timezone.utc).isoformat()}
    start = time.monotonic()
    chars = 0
    opener = urllib.request.build_opener(cloud.NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=20) as response:
            result['status'] = response.status
            result['finishReasons'] = []
            result['clientStop'] = 'stream_eof'
            if acceptance_only:
                result['clientStop'] = 'closed_after_headers'
            else:
                for line in response:
                    if time.monotonic() - start > 20 or chars > 1024:
                        result['clientStop'] = 'client_time_or_character_bound'
                        break
                    if not line.startswith(b'data:'):
                        continue
                    data = line[5:].strip()
                    if data == b'[DONE]':
                        result['clientStop'] = 'done'
                        break
                    event = json.loads(data)
                    if event.get('usage'):
                        result['usage'] = event['usage']
                    for choice in event.get('choices', []):
                        delta = choice.get('delta', {})
                        chars += len(delta.get('content') or '') + len(delta.get('reasoning') or '') + len(delta.get('reasoning_content') or '')
                        if choice.get('finish_reason'):
                            result['finishReasons'].append(choice['finish_reason'])
    except urllib.error.HTTPError as error:
        result['status'] = error.code
    except Exception as error:
        result['errorType'] = type(error).__name__
    result['receivedTextCharacters'] = chars
    result['elapsedSeconds'] = round(time.monotonic() - start, 3)
    return result

def main():
    key, _ = cloud.resolve_key()
    policy = cloud.read_policy()
    default = next(m for m in policy['models'] if m['id'] == policy['default'])
    short = next(m for m in policy['models'] if m['id'] == 'ergo')
    results = [probe(key, default['id'], 'max_tokens', default['servedMaxTokens'], True),
               probe(key, short['id'], 'max_tokens', 8, False),
               probe(key, short['id'], 'max_completion_tokens', 8, False)]
    output = {'checkedAt': datetime.now(timezone.utc).isoformat(), 'inferenceRequests': len(results),
              'credential': 'existing shared resolver; secret only in memory', 'results': results,
              'billing': 'Account inference performed; actual charge unknown. Closing a stream is not proof of server-side cancellation.'}
    (HERE / 'hosted-results.json').write_text(json.dumps(output, indent=2) + '\n')
    print(json.dumps(output, indent=2))

if __name__ == '__main__':
    main()
