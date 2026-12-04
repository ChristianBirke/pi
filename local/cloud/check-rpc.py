#!/usr/bin/env python3
"""Check real cloud launcher inventory and model switching without inference."""
import argparse
import json
import queue
import subprocess
import sys
import threading

import budget_policy
import cloud


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cloud-profile', choices=('legacy', 'coding', 'long', 'max'), default='legacy')
    profile = parser.parse_args().cloud_profile
    policy = cloud.read_policy()
    plans = budget_policy.launch_plans(policy, profile)
    allowances = {entry['model']: entry['responseAllowance'] for entry in plans}
    profile_args = [] if profile == 'legacy' else ['--cloud-profile', profile]
    process = subprocess.Popen([str(cloud.ROOT / 'local/pi-cloud'), *profile_args, '--mode', 'rpc', '--no-session',
                                '--no-context-files', '--offline'], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    output = queue.Queue()
    def collect():
        for line in process.stdout:
            try:
                output.put(json.loads(line))
            except ValueError:
                pass
    threading.Thread(target=collect, daemon=True).start()
    def request(command):
        process.stdin.write(json.dumps({'id': 'check', **command}) + '\n')
        process.stdin.flush()
        while True:
            result = output.get(timeout=40)
            if result.get('type') == 'response' and result.get('id') == 'check':
                return result
    try:
        result = request({'type': 'get_available_models'})
        assert result['success'], 'model inventory failed'
        models = result['data']['models']
        assert {m['id'] for m in models} == {m['id'] for m in policy['models']}, 'wrong inventory'
        assert all(m['provider'] == cloud.PROVIDER and m['baseUrl'] == cloud.ENDPOINT for m in models)
        expected = {m['id']: m for m in policy['models']}
        assert all(m['contextWindow'] == expected[m['id']]['contextWindow']
                   and m['maxTokens'] == allowances.get(m['id'], expected[m['id']]['maxTokens']) for m in models), 'wrong limits'
        print(f'PASS RPC inventory: {len(models)} hosted models, only {cloud.ENDPOINT}')
        print('PASS RPC exact per-model context limits and output profile: ' + profile)
        result = request({'type': 'get_state'})
        assert result['data']['model']['id'] == policy['default'], 'wrong default'
        alternate = next(m['id'] for m in policy['models'] if m['id'] != policy['default'])
        result = request({'type': 'set_model', 'provider': cloud.PROVIDER, 'modelId': alternate})
        assert result['success'], 'hosted model switch failed'
        print('PASS RPC hosted model switch: ' + alternate)
        for provider, model in [('openai', 'gpt-4o'), (cloud.PROVIDER, 'local-qwen'),
                                (cloud.PROVIDER, 'deepseek-v4.1-flash:cloud')]:
            result = request({'type': 'set_model', 'provider': provider, 'modelId': model})
            assert not result['success'] and 'Cloud-only policy' in result['error'], 'forbidden model accepted'
        result = request({'type': 'get_state'})
        assert result['data']['model']['id'] == alternate, 'rejection changed model'
        print('PASS RPC local/other-provider/gateway-alias rejection; active model preserved')
        return 0
    except (AssertionError, KeyError, queue.Empty, BrokenPipeError):
        print('FAIL cloud RPC verification', file=sys.stderr)
        return 1
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == '__main__':
    sys.exit(main())
