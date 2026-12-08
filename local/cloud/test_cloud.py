"""Offline regression tests for cloud-only selection and credential handling."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

import budget_policy as budget
import cloud


class CloudPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = cloud.read_policy()

    def test_rejects_all_alternate_endpoints(self):
        for endpoint in ['http://localhost:11434/v1', 'https://other.example/v1',
                         'https://ollama.com.evil/v1', 'https://ollama.com/v1/']:
            policy = copy.deepcopy(self.policy)
            policy['endpoint'] = endpoint
            with self.assertRaises(cloud.CloudError):
                cloud.validate(policy)
            with self.assertRaises(cloud.CloudError):
                cloud.request_json(endpoint + '/chat/completions', 'fake-key', {})

    def test_rejects_gateway_alias_and_missing_tool_support(self):
        for model in [{'id': 'deepseek-v4.1-flash:cloud', 'capabilities': ['tools', 'completion']},
                      {'id': 'qwen-local', 'capabilities': ['completion']}]:
            policy = copy.deepcopy(self.policy)
            policy['models'].append(model)
            with self.assertRaises(cloud.CloudError):
                cloud.validate(policy)

    def test_cli_rejects_model_provider_and_config_overrides(self):
        for args in [['--model', 'qwen-local'], ['--provider', 'openai'],
                     ['--model', 'deepseek-v4.1-flash:cloud'], ['--agent-dir', '/tmp/other'],
                     ['--api-key', 'secret'], ['--extension', '/tmp/other.ts'],
                     ['--models', '*'], ['--approve'], ['auth', 'login']]:
            with self.assertRaises(cloud.CloudError):
                cloud.launch_args(args, self.policy, {})

    def test_hosted_cli_and_rpc_switches(self):
        for model in self.policy['models']:
            args = cloud.launch_args(['--model', cloud.PROVIDER + '/' + model['id']], self.policy, {})
            self.assertEqual(args[3], model['id'])
            cloud.check_rpc({'type': 'set_model', 'provider': cloud.PROVIDER, 'modelId': model['id']}, self.policy)
        for provider, model in [('openai', 'gpt-4o'), (cloud.PROVIDER, 'qwen-local')]:
            with self.assertRaises(cloud.CloudError):
                cloud.check_rpc({'type': 'set_model', 'provider': provider, 'modelId': model}, self.policy)

    def test_config_has_only_cloud_and_no_literal_key(self):
        config = cloud.pi_config(self.policy)
        self.assertEqual(list(config['providers']), [cloud.PROVIDER])
        provider = config['providers'][cloud.PROVIDER]
        self.assertEqual(provider['baseUrl'], cloud.ENDPOINT)
        self.assertEqual(provider['apiKey'], '${PI_OLLAMA_CLOUD_KEY}')
        clean = cloud.clean_environment({'OPENAI_API_KEY': 'secret', 'OLLAMA_HOST': 'localhost',
                    'NODE_OPTIONS': '--require=evil', 'PI_CODING_AGENT_DIR': '/tmp/other',
                    'T3_MCP_URL': 'http://bridge', 'PATH': '/bin'})
        self.assertEqual(clean, {'T3_MCP_URL': 'http://bridge', 'PATH': '/bin'})

    def test_summary_opt_in_materializes_launcher_policy_only(self):
        # A summary env var already present in the environment is never trusted.
        clean = cloud.clean_environment({'PI_CLOUD_SUMMARY_POLICY': '/tmp/ambient-policy.json', 'PATH': '/bin'})
        self.assertEqual(clean, {'PATH': '/bin'})
        policy_json, extension = cloud.summary_launch(self.policy, 8192)
        self.assertEqual(policy_json, budget.summary_policy([m['id'] for m in self.policy['models']], 8192))
        self.assertTrue(extension.is_file())
        for requested in (0, 8193, -2):
            with self.assertRaises(budget.BudgetError):
                cloud.summary_launch(self.policy, requested)

    def test_summary_opt_in_rejects_unfit_branch_reserve_before_credentials(self):
        # Review F5: a small served window would otherwise materialize a policy whose hook
        # cancels every summary. Materialization must fail closed first.
        import copy
        small = copy.deepcopy(self.policy)
        for model in small['models']:
            model['contextWindow'] = 16384
            model['maxTokens'] = 8192
        with self.assertRaises(cloud.CloudError):
            cloud.summary_launch(small, 8192)

    def test_exact_context_limits_reach_pi_config(self):
        policy = copy.deepcopy(self.policy)
        policy['models'][0]['contextWindow'] = 131072
        policy['models'][1]['contextWindow'] = 1000000
        models = cloud.pi_config(policy)['providers'][cloud.PROVIDER]['models']
        self.assertEqual([m['contextWindow'] for m in models],
                         [m['contextWindow'] for m in policy['models']])
        self.assertEqual([m['maxTokens'] for m in models], [m['maxTokens'] for m in policy['models']])
        for value in [None, 0, True, 8192, '1048576']:
            policy['models'][0]['contextWindow'] = value
            with self.assertRaises(cloud.CloudError):
                cloud.validate(policy)

    def test_output_budget_requires_verified_limits(self):
        for value in [None, 0, True, '131072', 2147483647]:
            policy = copy.deepcopy(self.policy)
            policy['models'][0]['maxTokens'] = value
            with self.assertRaises(cloud.CloudError):
                cloud.validate(policy)
        for field in ['servedMaxTokens', 'outputSource', 'outputCheckedAt']:
            policy = copy.deepcopy(self.policy)
            del policy['models'][0][field]
            with self.assertRaises(cloud.CloudError):
                cloud.validate(policy)
        policy = copy.deepcopy(self.policy)
        policy['models'][0]['servedMaxTokens'] = 8192
        with self.assertRaises(cloud.CloudError):
            cloud.validate(policy)

    def test_refresh_preserves_verified_output_only_for_same_registry_config(self):
        model = self.policy['models'][0]
        tags = {'models': [{'name': m['id'], 'capabilities': m['capabilities']} for m in self.policy['models']]}
        limits = {m['id']: {field: m[field] for field in ['contextWindow', 'contextSource', 'contextManifest']}
                  for m in self.policy['models']}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'catalog.json'
            cloud.atomic_json(path, self.policy)
            with patch.object(cloud, 'POLICY', path), patch.object(cloud, 'request_json', return_value=tags), \
                    patch.object(cloud, 'model_limits', side_effect=lambda name: limits[name]):
                cloud.refresh()
                self.assertEqual(cloud.read_policy()['models'], self.policy['models'])
                limits[model['id']]['contextSource'] = cloud.REGISTRY + 'example/blobs/sha256:' + 'b' * 64
                cloud.refresh()
                updated = cloud.read_policy()['models'][0]
            self.assertEqual(updated['maxTokens'], 8192)
            self.assertNotIn('servedMaxTokens', updated)

    def test_refresh_resolves_versioned_cloud_metadata_and_is_atomic_on_failure(self):
        digest = 'sha256:' + 'a' * 64
        config = {'remote_host': 'https://ollama.com', 'remote_model': 'example:0813',
                  'context_length': 512000}
        with patch.object(cloud, 'request_json', side_effect=[{'config': {'digest': digest}}, config]) as request:
            limits = cloud.model_limits('example:0813')
        self.assertEqual(limits['contextWindow'], 512000)
        self.assertEqual(request.call_args_list[0].args[0], cloud.REGISTRY + 'example/manifests/0813-cloud')
        self.assertEqual(limits['contextSource'], cloud.REGISTRY + 'example/blobs/' + digest)
        for invalid in [{**config, 'context_length': None}, {**config, 'remote_model': 'other'},
                        {**config, 'remote_host': 'http://localhost:11434'}]:
            with patch.object(cloud, 'request_json', side_effect=[{'config': {'digest': digest}}, invalid]):
                with self.assertRaises(cloud.CloudError):
                    cloud.model_limits('example:0813')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'catalog.json'
            cloud.atomic_json(path, self.policy)
            before = path.read_bytes()
            tags = {'models': [{'name': 'example', 'capabilities': ['tools', 'completion']}]}
            with patch.object(cloud, 'POLICY', path), patch.object(cloud, 'request_json', return_value=tags), \
                    patch.object(cloud, 'model_limits', side_effect=cloud.CloudError('metadata unavailable')):
                with self.assertRaises(cloud.CloudError):
                    cloud.refresh()
            self.assertEqual(path.read_bytes(), before)

    def test_registry_metadata_never_receives_credentials_or_inference(self):
        url = cloud.REGISTRY + 'example/manifests/cloud'
        for key, body in [('secret', None), (None, {'model': 'example'})]:
            with self.assertRaises(cloud.CloudError):
                cloud.request_json(url, key, body)

    def test_1password_single_exact_reference_one_bounded_call(self):
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            self.assertTrue(kwargs['capture_output'])
            self.assertLessEqual(kwargs['timeout'], 12)
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            return subprocess.CompletedProcess(args, 0, 'fake-key\n', '')
        self.assertEqual(cloud.resolve_key({}, run), ('fake-key', '1Password'))
        self.assertEqual(calls, [['op', 'read', cloud.DEFAULT_OP_REF]])
        self.assertEqual(cloud.DEFAULT_OP_REF, 'op://Private/Ollama API Key/credential')
        calls.clear()
        self.assertEqual(cloud.resolve_key({'OLLAMA_OP_REF': 'op://Vault/Item/field'}, run)[0], 'fake-key')
        self.assertEqual(calls, [['op', 'read', 'op://Vault/Item/field']])
        with self.assertRaises(cloud.CloudError):
            cloud.resolve_key({'OLLAMA_OP_REF': 'plain-secret'}, run)

    def test_failed_reference_has_no_second_field_and_explains_locked_1password(self):
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, 1, '', 'secret-error')
        with patch('sys.stdin.isatty', return_value=False):
            self.assertEqual(cloud.resolve_key({'OLLAMA_API_KEY': 'fallback'}, run), ('fallback', 'environment fallback'))
            self.assertEqual(len(calls), 1)
            with self.assertRaises(cloud.CloudError) as error:
                cloud.resolve_key({}, run)
        self.assertEqual(len(calls), 2)
        message = str(error.exception)
        self.assertIn(cloud.DEFAULT_OP_REF, message)
        self.assertIn('Unlock 1Password', message)
        self.assertNotIn('secret-error', message)

    def test_timeout_env_fallback_and_safe_missing_error(self):
        def run(*args, **kwargs):
            raise subprocess.TimeoutExpired('op', 12, output='secret-error')
        with patch('sys.stdin.isatty', return_value=False):
            self.assertEqual(cloud.resolve_key({'OLLAMA_API_KEY': 'fallback'}, run),
                             ('fallback', 'environment fallback'))
            with self.assertRaises(cloud.CloudError) as error:
                cloud.resolve_key({}, run)
        self.assertNotIn('secret-error', str(error.exception))
        self.assertIn('timed out after 12 s', str(error.exception))

    def test_network_failure_has_no_fallback_and_hides_provider_body(self):
        opener = Mock()
        opener.open.side_effect = urllib.error.HTTPError(cloud.ENDPOINT, 401, 'secret-body', {}, None)
        with patch('urllib.request.build_opener', return_value=opener):
            with self.assertRaises(cloud.CloudError) as error:
                cloud.request_json(cloud.ENDPOINT + '/chat/completions', 'fake-key', {'model': 'x'})
        self.assertEqual(opener.open.call_count, 1)
        self.assertIn('HTTP 401', str(error.exception))
        self.assertNotIn('secret-body', str(error.exception))
        self.assertNotIn('fake-key', str(error.exception))

    def test_default_change_validates_before_atomic_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'catalog.json'
            cloud.atomic_json(path, self.policy)
            alternate = next(m['id'] for m in self.policy['models'] if m['id'] != self.policy['default'])
            with patch.object(cloud, 'POLICY', path), patch('sys.argv', ['cloud.py', 'set-default', alternate]):
                self.assertEqual(cloud.main(), 0)
            self.assertEqual(json.loads(path.read_text())['default'], alternate)
            before = path.read_bytes()
            with patch.object(cloud, 'POLICY', path), patch('sys.argv', ['cloud.py', 'set-default', 'local-qwen']):
                self.assertEqual(cloud.main(), 1)
            self.assertEqual(path.read_bytes(), before)

    def test_t3_registration_preserves_existing_providers_and_private_backup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(Path, 'home', return_value=Path(directory)):
            settings = Path(directory) / '.t3/userdata/settings.json'
            original = {'unrelated': True, 'providerInstances': {'pi': {'driver': 'pi'}, 'other': {'driver': 'codex'}}}
            cloud.atomic_json(settings, original)
            cloud.register_t3(self.policy)
            actual = json.loads(settings.read_text())
            self.assertTrue(actual['unrelated'])
            for name in ['pi', 'other']:
                self.assertEqual(actual['providerInstances'][name], original['providerInstances'][name])
            self.assertEqual(actual['providerInstances'][cloud.INSTANCE]['config']['binaryPath'], str(cloud.ROOT / 'local/pi-cloud'))
            backup = Path(directory) / '.t3/caches/145-pi-cloud/settings.before-cloud.json'
            self.assertEqual(json.loads(backup.read_text()), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_ci_never_invokes_op(self):
        self.assertEqual(cloud.resolve_key({'CI': 'true', 'OLLAMA_API_KEY': 'ci-key'},
                         lambda *args, **kwargs: self.fail('op called in CI')), ('ci-key', 'environment fallback'))

    def test_fetch_guard_blocks_other_hosts_and_unknown_models_without_network(self):
        node = '/opt/homebrew/bin/node'
        script = """
globalThis.fetch = async () => ({ok:true});
await import(process.env.GUARD);
for (const [url, model, expected] of [
 ['http://localhost:11434/v1/chat/completions','deepseek-v4.1-flash',false],
 ['https://other.example/v1/chat/completions','deepseek-v4.1-flash',false],
 ['https://ollama.com/v1/chat/completions','local-model',false],
 ['https://ollama.com/v1/chat/completions','deepseek-v4.1-flash:cloud',false],
 ['https://ollama.com/v1/chat/completions','deepseek-v4.1-flash',true],
]) {
 let accepted = false;
 try { accepted = (await fetch(url,{body:JSON.stringify({model})})).ok; } catch {}
 if (accepted !== expected) throw Error('guard failure');
}
"""
        # Inherit no NODE_OPTIONS: a preloaded guard is already in the module map when the
        # script imports it again, so the guard never (re)installs over the test's stub and
        # every reject case silently passes through. The launcher's --import preload is
        # verified separately and offline-safely below.
        environment = {key: value for key, value in os.environ.items() if key != 'NODE_OPTIONS'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.mjs'
            path.write_text(script)
            result = subprocess.run([node, str(path)], env={**environment,
                       'GUARD': str(cloud.HERE / 'fetch-guard.mjs'), 'PI_CLOUD_POLICY': str(cloud.POLICY)},
                       capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            # The launcher-style preload (NODE_OPTIONS=--import=fetch-guard.mjs) must guard a
            # child process at startup with no script-side import. Check reject semantics only:
            # an accepted request would reach real networking, so it is never executed here.
            preloaded_script = """
for (const url of ['http://localhost:11434/v1/chat/completions',
                   'https://other.example/v1/chat/completions']) {
  let threw = false;
  try { await fetch(url, {body: JSON.stringify({model: 'deepseek-v4.1-flash'})}); } catch { threw = true; }
  if (!threw) throw Error('preload guard failure');
}
console.log('preload-guard-ok');
"""
            preloaded_path = Path(directory) / 'preloaded.mjs'
            preloaded_path.write_text(preloaded_script)
            result = subprocess.run([node, str(preloaded_path)], env={**environment,
                       'NODE_OPTIONS': '--import=' + str(cloud.HERE / 'fetch-guard.mjs'),
                       'PI_CLOUD_POLICY': str(cloud.POLICY)},
                       capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('preload-guard-ok', result.stdout)


if __name__ == '__main__':
    unittest.main()
