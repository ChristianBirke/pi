"""Offline regression tests for the named activation variants and their T3 registration."""
import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import budget_policy
import cloud
import reasoning_policy

CLOUD = Path(__file__).resolve().parent


class VariantTableTests(unittest.TestCase):
    def setUp(self):
        self.policy = cloud.read_policy()

    def test_every_variant_has_an_executable_launcher_and_valid_plan(self):
        self.assertTrue(cloud.VARIANTS)
        for name, spec in cloud.VARIANTS.items():
            wrapper = CLOUD / spec['binary']
            self.assertTrue(wrapper.is_file(), name)
            self.assertTrue(os.access(wrapper, os.X_OK), name)
            self.assertIn(' '.join(spec['args']), wrapper.read_text(), name)
            activation = cloud.variant_plan(self.policy, name)
            self.assertEqual(activation['spec'], spec)
            self.assertEqual(activation['profile'],
                             budget_policy.extract_launch(list(spec['args']))[0])

    def test_each_variant_adds_exactly_one_opt_in(self):
        for name, spec in cloud.VARIANTS.items():
            args = list(spec['args'])
            self.assertNotIn('--thinking', args, name)
            if spec['kind'] == 'budget':
                self.assertEqual(len(args), 2)
                self.assertEqual(args[0], '--cloud-profile')
                self.assertIn(args[1], budget_policy.PROFILES)
            elif spec['kind'] == 'summary':
                self.assertEqual(args, ['--cloud-summary', 'on'])
            elif spec['kind'] == 'reasoning':
                self.assertEqual(len(args), 4)
                self.assertIn(args[1], reasoning_policy.ELIGIBLE)
                self.assertEqual(args[1:], ['gpt-oss:20b', '--cloud-reasoning', 'high'])
            else:
                self.fail('unknown variant kind: ' + spec['kind'])

    def test_reasoning_variant_pins_eligible_model_effort_and_picker(self):
        activation = cloud.variant_plan(self.policy, 'reasoning-high')
        self.assertEqual(activation['reasoning'], 'high')
        self.assertEqual({model['id'] for model in activation['models']},
                         set(reasoning_policy.ELIGIBLE))
        self.assertEqual(activation['spec']['args'][1], 'gpt-oss:20b')
        alias = CLOUD / 'pi-cloud-reasoning-high-gpt-oss:20b'
        self.assertTrue(alias.is_symlink())
        self.assertEqual(alias.resolve(), (CLOUD / 'pi-cloud-reasoning-high').resolve())

    def test_variant_plan_rejects_unknown_and_missing_launcher(self):
        with self.assertRaises(cloud.CloudError):
            cloud.variant_plan(self.policy, 'nope')
        ghost = {'binary': 'pi-cloud-ghost', 'display': 'Pi · ghost',
                 'args': ('--cloud-profile', 'coding'), 'kind': 'budget'}
        with patch.dict(cloud.VARIANTS, {'ghost': ghost}):
            with self.assertRaises(cloud.CloudError):
                cloud.variant_plan(self.policy, 'ghost')

    def test_wrapper_info_flags_stay_keyless(self):
        """T3 probes --version: the wrapper guard must not add pre-args or resolve a key."""
        environment = {name: os.environ[name] for name in
                       ('PATH', 'LANG', 'TMPDIR', 'SHELL', 'USER', 'LOGNAME') if name in os.environ}
        with tempfile.TemporaryDirectory() as directory:
            environment.update({'HOME': directory, 'CI': '1', 'PI_OFFLINE': '1'})
            for name in ('coding', 'reasoning-high'):
                wrapper = CLOUD / cloud.VARIANTS[name]['binary']
                result = subprocess.run([str(wrapper), '--version'], capture_output=True,
                                        text=True, env=environment, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.strip())


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.policy = cloud.read_policy()
        self.original = {'unrelated': True,
                         'providerInstances': {'pi': {'driver': 'pi', 'config': {'binaryPath': '/pi'}},
                                               cloud.INSTANCE: {'driver': 'pi', 'displayName': 'baseline',
                                                                'enabled': True,
                                                                'config': {'binaryPath': '/baseline'}}}}

    def settings(self, directory):
        path = Path(directory) / '.t3/userdata/settings.json'
        cloud.atomic_json(path, self.original)
        return path

    def backup(self, directory):
        return Path(directory) / '.t3/caches/145-pi-cloud/settings.before-cloud.json'

    def test_default_registration_structure_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(Path, 'home', return_value=Path(directory)):
            settings = self.settings(directory)
            cloud.register_t3(self.policy)
            data = json.loads(settings.read_text())
            instance = data['providerInstances'][cloud.INSTANCE]
            self.assertEqual(instance['driver'], 'pi')
            self.assertEqual(instance['displayName'], 'Pi · Ollama Cloud')
            self.assertEqual(instance['config']['binaryPath'], str(cloud.ROOT / 'local/pi-cloud'))
            self.assertEqual([model['slug'] for model in instance['config']['customModels']],
                             [cloud.PROVIDER + '/' + model['id'] for model in self.policy['models']])
            self.assertEqual(json.loads(self.backup(directory).read_text()), self.original)
            self.assertEqual(self.backup(directory).stat().st_mode & 0o777, 0o600)

    def test_variant_registration_adds_only_its_instance(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(Path, 'home', return_value=Path(directory)):
            settings = self.settings(directory)
            cloud.register_t3(self.policy, 'coding')
            data = json.loads(settings.read_text())
            self.assertEqual(data['unrelated'], True)
            self.assertEqual(data['providerInstances']['pi'], self.original['providerInstances']['pi'])
            self.assertEqual(data['providerInstances'][cloud.INSTANCE],
                             self.original['providerInstances'][cloud.INSTANCE])
            instance = data['providerInstances'][cloud.INSTANCE + '-coding']
            self.assertEqual(instance['displayName'], 'Pi · Ollama Cloud · coding')
            self.assertEqual(instance['config']['binaryPath'], str(CLOUD / 'pi-cloud-coding'))
            self.assertEqual([model['slug'] for model in instance['config']['customModels']],
                             [cloud.PROVIDER + '/' + model['id'] for model in self.policy['models']])
            # One original snapshot only; a second variant must not overwrite it.
            cloud.register_t3(self.policy, 'max')
            data = json.loads(settings.read_text())
            self.assertIn(cloud.INSTANCE + '-max', data['providerInstances'])
            self.assertIn(cloud.INSTANCE + '-coding', data['providerInstances'])
            self.assertEqual(data['providerInstances'][cloud.INSTANCE],
                             self.original['providerInstances'][cloud.INSTANCE])
            self.assertEqual(json.loads(self.backup(directory).read_text()), self.original)

    def test_reasoning_registration_limits_picker_to_eligible_models(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(Path, 'home', return_value=Path(directory)):
            settings = self.settings(directory)
            cloud.register_t3(self.policy, 'reasoning-high')
            instance = json.loads(settings.read_text())['providerInstances'][
                cloud.INSTANCE + '-reasoning-high']
            self.assertEqual([model['slug'] for model in instance['config']['customModels']],
                             [cloud.PROVIDER + '/' + model for model in reasoning_policy.ELIGIBLE])
            self.assertIn('reasoning high', instance['displayName'])

    def test_register_variant_argument_parsing_and_rejection(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(Path, 'home', return_value=Path(directory)):
            settings = self.settings(directory)
            before = settings.read_bytes()
            for argv in (['cloud.py', 'register-t3', '--variant', 'nope'],
                         ['cloud.py', 'register-t3', '--variant'],
                         ['cloud.py', 'register-t3', '--variant', 'coding', 'extra'],
                         ['cloud.py', 'register-t3', '--profile', 'coding']):
                with patch.object(sys, 'argv', argv), patch('sys.stdout'), patch('sys.stderr'):
                    self.assertEqual(cloud.main(), 1, argv)
                self.assertEqual(settings.read_bytes(), before)
            with patch.object(sys, 'argv', ['cloud.py', 'register-t3', '--variant=coding']):
                self.assertEqual(cloud.main(), 0)
            self.assertIn(cloud.INSTANCE + '-coding',
                          json.loads(settings.read_text())['providerInstances'])

    def test_variants_action_is_read_only_and_lists_each_variant(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(Path, 'home', return_value=Path(directory)):
            settings = self.settings(directory)
            before = settings.read_bytes()
            output = io.StringIO()
            with patch.object(sys, 'argv', ['cloud.py', 'variants']), \
                    patch('sys.stdout', output):
                self.assertEqual(cloud.main(), 0)
            text = output.getvalue()
            for name in cloud.VARIANTS:
                self.assertIn(name, text)
            self.assertEqual(settings.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
