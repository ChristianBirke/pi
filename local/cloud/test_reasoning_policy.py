"""No-inference reasoning regressions: generated policy, source payloads and built RPC."""
import copy
import json
import os
import queue
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import budget_policy
import cloud
import reasoning_policy as reasoning


class ReasoningPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = cloud.read_policy()

    def test_exact_allowlist_defaults_and_profiles(self):
        before = copy.deepcopy(self.policy)
        for profile in ('legacy', 'coding', 'long', 'max'):
            plans = budget_policy.launch_plans(self.policy, profile)
            baseline = cloud.pi_config(self.policy, plans)
            self.assertEqual(baseline, cloud.pi_config(self.policy, plans, None))
            self.assertNotIn('modelThinkingLevels', cloud.pi_settings(self.policy, plans))
            for level in reasoning.LEVELS:
                config = cloud.pi_config(self.policy, plans, level)
                settings = cloud.pi_settings(self.policy, plans, level)
                self.assertEqual(settings.pop('modelThinkingLevels'),
                                 {cloud.PROVIDER + '/' + m: level for m in reasoning.ELIGIBLE})
                self.assertEqual(settings, cloud.pi_settings(self.policy, plans))
                for old, new in zip(baseline['providers'][cloud.PROVIDER]['models'],
                                    config['providers'][cloud.PROVIDER]['models']):
                    if new['id'] not in reasoning.ELIGIBLE:
                        self.assertEqual(old, new)
                    else:
                        self.assertTrue(new['reasoning'])
                        self.assertEqual(new['thinkingLevelMap'], reasoning.LEVEL_MAP)
                        self.assertNotIn('samplingParams', new)
                        self.assertEqual(new['maxTokens'], old['maxTokens'])
        self.assertEqual(before, self.policy)

    def test_parser_preserves_values_and_existing_thinking_without_opt_in(self):
        for level in reasoning.LEVELS:
            self.assertEqual(reasoning.extract(['--cloud-reasoning=' + level]), (level, []))
            self.assertEqual(reasoning.extract(['--cloud-reasoning', level]), (level, []))
        for args in (['--system-prompt', '--cloud-reasoning=high'],
                     ['--', '--cloud-reasoning', 'high'], ['--thinking', 'max']):
            self.assertEqual(reasoning.extract(args), (None, args))
        with self.assertRaises(reasoning.ReasoningError):
            profile, rest = budget_policy.extract_profile(['--cloud-reasoning', '--cloud-profile=max'])
            reasoning.extract(rest)
        for args in (['--cloud-profile', 'coding', '--cloud-reasoning', 'low'],
                     ['--cloud-reasoning=low', '--cloud-profile=coding']):
            profile, rest = budget_policy.extract_profile(args)
            self.assertEqual(profile, 'coding')
            self.assertEqual(reasoning.extract(rest), ('low', []))

    def test_invalid_choices_fail_before_credentials(self):
        invalid = [[], [''], ['off'], ['minimal'], ['max'], ['xhigh'], ['HIGH'], ['true'],
                   ['low,high'], ['low', '--cloud-reasoning=low'], ['high', '--thinking', 'low']]
        with patch.object(cloud, 'resolve_key', side_effect=AssertionError('key access')):
            for values in invalid:
                with self.subTest(values=values), self.assertRaises(reasoning.ReasoningError):
                    cloud.launch(['--model', 'gpt-oss:20b', '--cloud-reasoning', *values])
            for model in (None, 'glm-5.4', 'gpt-oss:20b:cloud', 'gpt-oss:20b-variant'):
                args = [] if model is None else ['--model', model]
                with self.subTest(model=model), self.assertRaises((cloud.CloudError, reasoning.ReasoningError)):
                    cloud.launch([*args, '--cloud-reasoning', 'low'])
            unavailable = copy.deepcopy(self.policy)
            unavailable['models'] = [m for m in unavailable['models'] if m['id'] != 'gpt-oss:120b']
            with patch.object(cloud, 'read_policy', return_value=unavailable):
                with self.assertRaises(reasoning.ReasoningError):
                    cloud.launch(['--model', 'gpt-oss:20b', '--cloud-reasoning', 'low'])

    def test_generated_source_schema_payloads_and_shipped_descriptors(self):
        fixtures = []
        for profile in ('legacy', 'coding', 'long', 'max'):
            plans = budget_policy.launch_plans(self.policy, profile)
            for level in (None, *reasoning.LEVELS):
                fixtures.append({'models': cloud.pi_config(self.policy, plans, level),
                                 'settings': cloud.pi_settings(self.policy, plans, level), 'level': level})
        result = subprocess.run(['/opt/homebrew/bin/node', str(cloud.HERE / 'test-reasoning-source.mjs')],
                                input=json.dumps(fixtures), text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        print(result.stdout.strip())

    def test_fresh_built_rpc_requested_effective_and_model_switches(self):
        for profile in ('legacy', 'coding', 'long', 'max'):
            for level in reasoning.LEVELS:
                with self.subTest(profile=profile, level=level), tempfile.TemporaryDirectory() as directory:
                    env = {'HOME': directory, 'PATH': os.defpath, 'CI': '1',
                           'OLLAMA_API_KEY': 'offline-reasoning-stub', 'PI_NODE': '/opt/homebrew/bin/node'}
                    startup = reasoning.ELIGIBLE[profile in ('long', 'max')]
                    process = subprocess.Popen([str(cloud.ROOT / 'local/pi-cloud'), '--cloud-profile', profile,
                        '--cloud-reasoning', level, '--model', startup, '--mode', 'rpc', '--no-session',
                        '--no-context-files', '--offline'], cwd=directory, env=env, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
                    output = queue.Queue()
                    def collect():
                        for line in process.stdout:
                            output.put(json.loads(line))
                    reader = threading.Thread(target=collect, daemon=True)
                    reader.start()
                    def request(kind, **fields):
                        process.stdin.write(json.dumps({'id': 'reasoning-test', 'type': kind, **fields}) + '\n')
                        process.stdin.flush()
                        while True:
                            response = output.get(timeout=20)
                            if response.get('id') == 'reasoning-test':
                                self.assertTrue(response['success'], response)
                                return response.get('data')
                    def state(model, effective):
                        data = request('get_state')
                        self.assertEqual(data['model']['id'], model)
                        self.assertEqual(data['thinkingLevel'], effective)
                    try:
                        models = request('get_available_models')['models']
                        self.assertEqual({m['id'] for m in models}, {m['id'] for m in self.policy['models']})
                        for m in models:
                            self.assertEqual(m['baseUrl'], cloud.ENDPOINT)
                            self.assertEqual(m['reasoning'], m['id'] in reasoning.ELIGIBLE)
                            if m['reasoning']:
                                self.assertEqual(m['thinkingLevelMap'], reasoning.LEVEL_MAP)
                        state(startup, level)
                        for model in reasoning.ELIGIBLE:
                            request('set_model', provider=cloud.PROVIDER, modelId=model)
                            state(model, level)
                            for requested, effective in [('off', 'low'), ('minimal', 'low'),
                                    ('low', 'low'), ('medium', 'medium'), ('high', 'high'),
                                    ('xhigh', 'high'), ('max', 'high'), (level, level)]:
                                request('set_thinking_level', level=requested)
                                state(model, effective)
                        request('set_model', provider=cloud.PROVIDER, modelId='glm-5.4')
                        state('glm-5.4', 'off')
                        request('set_model', provider=cloud.PROVIDER, modelId=startup)
                        state(startup, level)
                        print(f'PASS built RPC profile={profile} requested={level} effective={level}; '
                              'both GPT-OSS IDs, seven-level clamp, ineligible=off, switch-back')
                    finally:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        reader.join(timeout=2)
                        stderr = process.stderr.read()
                        self.assertNotIn('offline-reasoning-stub', stderr)
                        process.stdin.close()
                        process.stdout.close()
                        process.stderr.close()


if __name__ == '__main__':
    unittest.main()
