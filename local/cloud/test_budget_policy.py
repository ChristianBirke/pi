"""Offline policy invariants, generated configs and launch rejection before credential lookup."""
import copy
import json
import os
import sys
import subprocess
from pathlib import Path
import tempfile
import math
import unittest
from unittest.mock import patch

import budget_policy as budget
import cloud


class BudgetPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = cloud.read_policy()
        self.flash = next(m for m in self.policy['models'] if m['id'] == self.policy['default'])

    def test_default_parity_and_no_capacity_mutation(self):
        before = copy.deepcopy(self.policy)
        self.assertEqual(budget.extract_profile([]), ('legacy', []))
        self.assertEqual(budget.launch_plans(self.policy, 'legacy'), [])
        self.assertEqual(cloud.pi_config(self.policy, []), cloud.pi_config(self.policy))
        self.assertNotIn('compaction', cloud.pi_settings(self.policy))
        self.assertEqual(cloud.pi_settings(self.policy)['defaultModel'], 'deepseek-v4.1-flash')
        for profile in ('coding', 'long', 'max'):
            plans = budget.launch_plans(self.policy, profile)
            config = cloud.pi_config(self.policy, plans)
            settings = cloud.pi_settings(self.policy, plans)
            for entry, model in zip(plans, config['providers'][cloud.PROVIDER]['models']):
                self.assertEqual(model['maxTokens'], entry['responseAllowance'])
                self.assertFalse(model['reasoning'])
                self.assertEqual(model['samplingParams'], {'think': False})
                self.assertEqual(settings['compaction']['modelOverrides'][cloud.PROVIDER + '/' + model['id']],
                                 {'reserveTokens': entry['reserveTokens'], 'keepRecentTokens': 20000})
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'settings.json'
                cloud.atomic_json(path, settings)
                self.assertEqual(json.loads(path.read_text()), settings)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.policy, before)

    def test_max_is_documented_deepseek_only_and_digest_bound(self):
        for model in self.policy['models']:
            allowance, evidence = budget.allowance_for(model, 'max')
            expected = 393216 if model['id'] in budget.DEEPSEEK_MAX else model['maxTokens']
            self.assertEqual(allowance, expected)
            self.assertNotIn('measured maximum', evidence)
        for change in ({'contextSource': cloud.REGISTRY + 'other/blobs/sha256:' + 'b' * 64},
                       {'servedMaxTokens': 8192}):
            with self.assertRaises(budget.BudgetError):
                budget.plan({**self.flash, **change}, 'max')
        # A newly served ID must never inherit an alias's raised budget.
        self.assertEqual(budget.allowance_for({**self.flash, 'id': 'new-flash'}, 'max')[0], 131072)

    def test_profiles_do_not_turn_experimental_envelopes_into_generation_limits(self):
        for model in self.policy['models']:
            coding = budget.plan(model, 'coding')
            self.assertEqual(coding['responseAllowance'], min(65536, model['maxTokens']))
            long = budget.plan(model, 'long')
            self.assertEqual(long['responseAllowance'], model['maxTokens'])
            self.assertIsNone(long['measuredGenerationMaximum'])
            self.assertEqual(long['capacity']['servedMaxTokens'], model['servedMaxTokens'])
        small = next(m for m in self.policy['models'] if m['id'] == 'gpt-oss:20b')
        self.assertLess(budget.plan(small, 'long')['responseTarget'], small['maxTokens'])

    def test_fallback_is_nonmonotonic_and_keeps_fixed_margin(self):
        self.assertEqual(budget.request_budget(1048576, 524288, 393216), 393216)
        self.assertEqual(budget.request_budget(1048576, 786432, 393216), 144179)
        self.assertEqual(budget.request_budget(1048576, 943718, 393216), 32768)
        self.assertEqual(budget.request_budget(131072, 117964, 131072), 9012)
        self.assertEqual(budget.request_budget(1048576, 1048576, 131072), 1)
        # The exact branch jump matters when deriving a target above 32K.
        boundary = budget.input_limit(1048576, 32769)
        self.assertGreaterEqual(budget.request_budget(1048576, boundary, 131072), 32769)
        self.assertLess(budget.request_budget(1048576, boundary + 1, 131072), 32769)
        self.assertEqual(budget.input_limit(1048576, 32768), 1011712)

    def test_reserve_supports_target_after_tool_growth_and_leaves_runway(self):
        for profile in ('coding', 'long', 'max'):
            for model in self.policy['models']:
                plan = budget.plan(model, profile)
                threshold = plan['compactAboveInputTokens']
                installed = plan['installedCompactAboveInputTokens']
                # F1: the installed threshold lives in Pi's compaction units (chars/4); the
                # clamp reads the same text history larger by COMPACT_ESTIMATE_RATIO.
                self.assertEqual(installed, max(0, math.floor(threshold / budget.COMPACT_ESTIMATE_RATIO)))
                self.assertLessEqual(installed * budget.COMPACT_ESTIMATE_RATIO, threshold)
                self.assertEqual(plan['reserveTokens'], model['contextWindow'] - installed)
                self.assertGreaterEqual(threshold, plan['keepRecentTokens'] +
                                        plan['postCompactOverheadTokens'] + plan['compactionRunwayTokens'])
                after = threshold + plan['toolGrowth']
                self.assertGreaterEqual(budget.request_budget(model['contextWindow'], after,
                                        plan['responseAllowance']), plan['responseTarget'])
                # Text-domain F1 guarantee: history whose compaction estimate equals the installed
                # threshold still clamps to at least the planned target in the clamp's own units.
                self.assertGreaterEqual(
                    budget.request_budget(model['contextWindow'],
                                          int(installed * budget.COMPACT_ESTIMATE_RATIO),
                                          plan['responseAllowance']),
                    plan['responseTarget'])
                budget.plan(model, profile, input_tokens=threshold)
                with self.assertRaises(budget.BudgetError):
                    budget.plan(model, profile, input_tokens=threshold + 1)

    def test_invalid_or_impossible_targets_fail_clearly(self):
        for options in ({'response_target': 393217}, {'response_target': 1048576},
                        {'keep_recent': 1048576}, {'tool_growth': 1048576},
                        {'overhead': 1048576}, {'input_tokens': 1048576},
                        {'response_target': 0}, {'tool_growth': -1}, {'keep_recent': True}):
            with self.subTest(options=options), self.assertRaises(budget.BudgetError):
                budget.plan(self.flash, 'max', **options)
        # In a too-small window even a one-token target cannot justify a compaction loop.
        with self.assertRaises(budget.BudgetError):
            budget.plan({**self.flash, 'contextWindow': 40000}, 'coding')

    def test_profile_parsing_is_explicit_and_preserves_option_values(self):
        for args in (['--cloud-profile', 'coding'], ['--cloud-profile=coding']):
            self.assertEqual(budget.extract_profile(args), ('coding', []))
        for args in (['--system-prompt', '--cloud-profile=max'],
                     ['--', '--cloud-profile', 'summary'], ['Please summarize the task']):
            self.assertEqual(budget.extract_profile(args), ('legacy', args))
        for args in (['--cloud-profile'], ['--cloud-profile', 'unknown'],
                     ['--cloud-profile=max', '--cloud-profile', 'coding']):
            with self.assertRaises(budget.BudgetError):
                budget.extract_profile(args)

    def test_generated_policies_through_pinned_source_with_fake_transport(self):
        fixtures = []
        for profile in ('legacy', 'coding', 'long', 'max'):
            plans = budget.launch_plans(self.policy, profile)
            samples = {}
            for model in self.policy['models']:
                allowance = budget.allowance_for(model, profile)[0]
                inputs = [int(model['contextWindow'] * fraction) for fraction in (0.25, 0.5, 0.75, 0.9, 0.98)]
                boundary = budget.input_limit(model['contextWindow'], 32769)
                inputs.extend([boundary, boundary + 1, model['contextWindow']])
                entry = next((p for p in plans if p['model'] == model['id']), None)
                if entry:
                    inputs.append(entry['compactAboveInputTokens'] + entry['toolGrowth'])
                    # F1 regression guard: installed threshold is the clamp trigger divided by the
                    # estimator ratio, floored; plan reports both domains.
                    self.assertEqual(entry['installedCompactAboveInputTokens'],
                                     max(0, math.floor(entry['compactAboveInputTokens']
                                                       / budget.COMPACT_ESTIMATE_RATIO)))
                    self.assertLess(entry['installedCompactAboveInputTokens'],
                                    entry['compactAboveInputTokens'])
                    self.assertEqual(entry['reserveTokens'],
                                     model['contextWindow'] - entry['installedCompactAboveInputTokens'])
                samples[model['id']] = [
                    {'input': occupancy, 'expected': budget.request_budget(model['contextWindow'], occupancy, allowance),
                     'summary': index == 0}
                    for index, occupancy in enumerate(inputs)]
            fixtures.append({'models': cloud.pi_config(self.policy, plans),
                             'settings': cloud.pi_settings(self.policy, plans),
                             'plans': plans, 'samples': samples})
        result = subprocess.run(['/opt/homebrew/bin/node', str(cloud.HERE / 'test-budget-source.mjs')],
                                input=json.dumps(fixtures), capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        print(result.stdout.strip())

    def test_disposable_rpc_profiles_with_stub_key_and_private_home(self):
        for profile in ('legacy', 'coding', 'long', 'max'):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as directory:
                # A scrubbed environment and CI stub avoid 1Password and all real credentials.
                environment = {'HOME': directory, 'PATH': os.defpath, 'CI': '1',
                               'OLLAMA_API_KEY': 'offline-rpc-stub', 'PI_NODE': '/opt/homebrew/bin/node'}
                result = subprocess.run([sys.executable, str(cloud.HERE / 'check-rpc.py'),
                                         '--cloud-profile', profile], cwd=directory, env=environment,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('output profile: ' + profile, result.stdout)
                self.assertNotIn('offline-rpc-stub', result.stdout + result.stderr)

    def test_summary_is_planner_only_and_never_caps_regular_turns(self):
        summary = budget.plan(self.flash, 'summary')
        self.assertEqual(summary['responseAllowance'], 8192)
        self.assertEqual(summary['activation'], 'planner only')
        with patch.object(cloud, 'resolve_key', side_effect=AssertionError('credential access')):
            for args in (['--cloud-profile', 'summary'], ['--cloud-profile', 'unknown'],
                         ['--cloud-profile', 'coding', '--provider', 'openai'],
                         ['--cloud-profile', 'max', '--api-key', 'bad']):
                with self.subTest(args=args), self.assertRaises((cloud.CloudError, budget.BudgetError)):
                    cloud.launch(args)
        self.assertEqual(cloud.pi_config(self.policy)['providers'][cloud.PROVIDER]['models'][0]['maxTokens'],
                         self.policy['models'][0]['maxTokens'])

    def test_summary_option_is_explicit_value_safe_and_single(self):
        self.assertEqual(budget.extract_launch(['hello', 'world']), ('legacy', None, ['hello', 'world']))
        self.assertEqual(budget.extract_launch(['--cloud-summary', 'on']), ('legacy', 8192, []))
        self.assertEqual(budget.extract_launch(['--cloud-summary=4096', 'msg']), ('legacy', 4096, ['msg']))
        self.assertEqual(budget.extract_launch(['--cloud-summary', 'off', '--model', 'm']),
                         ('legacy', None, ['--model', 'm']))
        self.assertEqual(budget.extract_launch(['--model', 'm', 'hello', '--cloud-summary', '1024'])[1], 1024)
        self.assertEqual(budget.extract_launch(['--cloud-profile', 'long', '--cloud-summary', 'on', 'go'])[0], 'long')
        # Option values are never treated as messages and vice versa.
        profile, summary, safe = budget.extract_launch(['--cloud-summary', 'off', '--', '--cloud-summary', 'on'])
        self.assertEqual((profile, summary), ('legacy', None))
        self.assertEqual(safe, ['--', '--cloud-summary', 'on'])
        for bad in (['--cloud-summary'], ['--cloud-summary', '0'], ['--cloud-summary', '8193'],
                    ['--cloud-summary', 'yes'], ['--cloud-summary=1', '--cloud-summary', 'on'],
                    ['--cloud-summary=1', '--cloud-summary=2']):
            with self.assertRaises(budget.BudgetError):
                budget.extract_launch(bad)
        self.assertEqual(budget.extract_profile(['--cloud-profile', 'long', 'msg']), ('long', ['msg']))

    def test_summary_policy_mirrors_the_staged_extension(self):
        ids = ['deepseek-v4.1-flash', 'qwen-coder-next:7b']
        policy = budget.summary_policy(ids, 8192)
        self.assertEqual(policy, {'version': 1, 'modelIds': ids, 'maxTokens': 8192,
                                  'timeoutMs': 120000, 'branchReserveTokens': 16384})
        tiny = budget.summary_policy(ids, 2)
        self.assertEqual((tiny['maxTokens'], tiny['branchReserveTokens']), (2, 16384))
        for requested in (0, 8193, -1, True, '8192', 8192.0):
            with self.assertRaises(budget.BudgetError):
                budget.summary_policy(ids, requested)
        with self.assertRaises(budget.BudgetError):
            budget.summary_policy([], 8192)
        with self.assertRaises(budget.BudgetError):
            budget.summary_policy(['deepseek-v4.1-flash:cloud'], 8192)
        with self.assertRaises(budget.BudgetError):
            budget.summary_policy(['Model-UPPER'], 8192)


if __name__ == '__main__':
    unittest.main()
