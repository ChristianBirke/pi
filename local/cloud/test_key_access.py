"""B-34a: health checks, version probes and model discovery never call `op`; inference reads once."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import cloud

NODE = '/opt/homebrew/bin/node'
FAKE_KEY = 'fake-op-key-b34a'


def fake_op_dir(directory):
    """A stand-in `op` on PATH that logs every invocation (arguments only) and returns a fake key."""
    log = Path(directory) / 'op-calls.log'
    script = Path(directory) / 'op'
    script.write_text('#!/bin/sh\necho "$*" >> "%s"\necho %s\n' % (log, FAKE_KEY))
    script.chmod(0o755)
    return log


def op_calls(log):
    return log.read_text().splitlines() if log.exists() else []


class OpCounter:
    """Mock for subprocess.run that counts `op` calls; optionally fails like a locked 1Password."""

    def __init__(self, locked=False):
        self.calls = []
        self.locked = locked

    def __call__(self, args, **kwargs):
        assert args[0] == 'op', args
        self.calls.append(list(args))
        if self.locked:
            return subprocess.CompletedProcess(args, 1, '', '[ERROR] app locked')
        return subprocess.CompletedProcess(args, 0, FAKE_KEY + '\n', '')


class FakeStdin:
    def __init__(self):
        self.lines = []
        self.done = threading.Event()

    def write(self, line):
        self.lines.append(line)

    def flush(self):
        pass

    def close(self):
        self.done.set()


class FakeChild:
    instances = []

    def __init__(self, command, env=None, **kwargs):
        self.command, self.env, self.kwargs = command, env, kwargs
        self.stdin = FakeStdin()
        self.stdout = io.StringIO('')
        self.stderr = io.StringIO('')
        FakeChild.instances.append(self)

    def wait(self):
        if self.kwargs.get('stdin') == subprocess.PIPE:
            self.stdin.done.wait(5)
        return 0

    def send_signal(self, _number):
        pass


def run_launch(args, stdin_lines, counter):
    """Run cloud.launch with a fake Pi child and mocked `op`; return (code, child, stdout)."""
    FakeChild.instances = []
    stdout = io.StringIO()
    environment = {'PATH': os.environ.get('PATH', ''), 'HOME': os.environ.get('HOME', ''),
                   'TMPDIR': tempfile.gettempdir()}
    with patch.dict(os.environ, environment, clear=True), \
            patch.object(cloud.subprocess, 'run', counter), \
            patch.object(cloud.subprocess, 'Popen', FakeChild), \
            patch.object(cloud.signal, 'signal'), \
            patch.object(cloud.sys, 'stdin', io.StringIO(''.join(stdin_lines))), \
            patch.object(cloud.sys, 'stdout', stdout), \
            patch.object(cloud.sys, 'stderr', io.StringIO()):
        code = cloud.launch(args)
    return code, FakeChild.instances[0], stdout.getvalue()


def rpc(command_type, **fields):
    return json.dumps({'id': command_type, 'type': command_type, **fields}) + '\n'


class KeylessProbeTests(unittest.TestCase):
    def test_version_and_help_never_call_op(self):
        counter = OpCounter()
        for flag in ('--version', '-v', '--help', '-h'):
            with self.subTest(flag=flag), patch.object(cloud.subprocess, 'run', counter), \
                    patch.object(cloud.subprocess, 'call', return_value=0) as call:
                self.assertEqual(cloud.launch([flag]), 0)
                self.assertNotIn('PI_OLLAMA_CLOUD_KEY', call.call_args.kwargs['env'])
        self.assertEqual(counter.calls, [])

    def test_rpc_status_and_discovery_commands_never_call_op(self):
        counter = OpCounter()
        model = next(m['id'] for m in cloud.read_policy()['models'])
        lines = [rpc('get_state'), rpc('get_available_models'), rpc('get_commands'),
                 rpc('set_model', provider=cloud.PROVIDER, modelId=model), rpc('get_session_stats')]
        code, child, _stdout = run_launch(['--mode', 'rpc', '--no-session'], lines, counter)
        self.assertEqual(code, 0)
        self.assertEqual(counter.calls, [])
        self.assertEqual(child.stdin.lines, lines)
        self.assertNotIn('PI_OLLAMA_CLOUD_KEY', child.env)
        self.assertNotIn(FAKE_KEY, json.dumps(child.env))

    def test_offline_cli_actions_never_call_op(self):
        for action in (['list'], ['variants'], ['plan-budget', '--profile', 'coding']):
            counter = OpCounter()
            with self.subTest(action=action), patch.object(cloud.subprocess, 'run', counter), \
                    patch('sys.argv', ['cloud.py', *action]), patch('sys.stdout', io.StringIO()):
                self.assertEqual(cloud.main(), 0)
            self.assertEqual(counter.calls, [])


class InferenceKeyTests(unittest.TestCase):
    def test_rpc_inference_reads_key_exactly_once_per_process(self):
        counter = OpCounter()
        lines = [rpc('get_state'), rpc('prompt', message='hi'), rpc('prompt', message='again'),
                 rpc('steer', message='more'), rpc('compact')]
        code, child, _stdout = run_launch(['--mode', 'rpc', '--no-session'], lines, counter)
        self.assertEqual(code, 0)
        self.assertEqual(counter.calls, [['op', 'read', cloud.DEFAULT_OP_REF]])
        self.assertEqual(child.stdin.lines, lines)
        self.assertNotIn(FAKE_KEY, json.dumps(child.env))

    def test_print_mode_reads_key_exactly_once(self):
        counter = OpCounter()
        code, child, _stdout = run_launch(['-p', 'hello'], [], counter)
        self.assertEqual(code, 0)
        self.assertEqual(counter.calls, [['op', 'read', cloud.DEFAULT_OP_REF]])
        self.assertNotIn(FAKE_KEY, json.dumps(child.env))
        self.assertFalse(Path(child.env['PI_CODING_AGENT_DIR']).exists())  # private dir removed after exit

    def test_print_mode_from_a_terminal_gives_pi_no_stdin(self):
        # Pi's print mode waits for piped stdin EOF; a forwarded terminal never sends one (smoke-pi hang).
        class TerminalStdin(io.StringIO):
            def isatty(self):
                return True
        FakeChild.instances = []
        with patch.dict(os.environ, {'PATH': os.environ.get('PATH', ''), 'HOME': os.environ.get('HOME', ''),
                                     'TMPDIR': tempfile.gettempdir()}, clear=True), \
                patch.object(cloud.subprocess, 'run', OpCounter()), \
                patch.object(cloud.subprocess, 'Popen', FakeChild), \
                patch.object(cloud.signal, 'signal'), \
                patch.object(cloud.sys, 'stdin', TerminalStdin('')), \
                patch.object(cloud.sys, 'stdout', io.StringIO()), \
                patch.object(cloud.sys, 'stderr', io.StringIO()):
            self.assertEqual(cloud.launch(['-p', 'hello']), 0)
        self.assertEqual(FakeChild.instances[0].kwargs['stdin'], subprocess.DEVNULL)

    def test_smoke_pi_never_forwards_a_terminal(self):
        with patch.object(cloud.subprocess, 'run', side_effect=subprocess.TimeoutExpired('pi', 120)) as run:
            with self.assertRaises(cloud.CloudError):
                cloud.smoke_pi(cloud.read_policy())
        self.assertEqual(run.call_args.kwargs['stdin'], subprocess.DEVNULL)

    def test_locked_1password_answers_prompt_with_clear_error_and_keeps_session(self):
        counter = OpCounter(locked=True)
        lines = [rpc('prompt', message='hi'), rpc('get_state')]
        code, child, stdout = run_launch(['--mode', 'rpc', '--no-session'], lines, counter)
        self.assertEqual(code, 0)
        self.assertEqual(counter.calls, [['op', 'read', cloud.DEFAULT_OP_REF]])  # bounded: one try per prompt
        self.assertEqual(child.stdin.lines, [lines[1]])  # prompt rejected, session still usable
        response = json.loads(stdout.splitlines()[0])
        self.assertEqual((response['id'], response['command'], response['success']), ('prompt', 'prompt', False))
        self.assertIn('Unlock 1Password', response['error'])
        self.assertNotIn('app locked', response['error'])

    def test_key_broker_serves_concurrent_pi_requests_from_one_op_read(self):
        counter = OpCounter()
        with tempfile.TemporaryDirectory() as directory:
            broker = cloud.KeyBroker(Path(directory) / 'broker', lambda: cloud.resolve_key({}, counter))
            try:
                command = broker.command()
                self.assertTrue(command.startswith('!'))
                self.assertNotIn(FAKE_KEY, command)
                self.assertEqual(counter.calls, [])  # creating the broker reads nothing
                results = []
                def read():
                    results.append(subprocess.run(command[1:], shell=True, capture_output=True,
                                                  text=True, timeout=10).stdout)
                threads = [threading.Thread(target=read) for _ in range(4)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                self.assertEqual(results, [FAKE_KEY] * 4)
                self.assertEqual(len(counter.calls), 1)
                self.assertEqual(broker.redact('x ' + FAKE_KEY), 'x [REDACTED]')
            finally:
                broker.close()
            self.assertFalse(broker.path.exists())

    def test_key_broker_failure_gives_pi_empty_output(self):
        counter = OpCounter(locked=True)
        with tempfile.TemporaryDirectory() as directory, patch('sys.stderr', io.StringIO()) as stderr:
            broker = cloud.KeyBroker(Path(directory) / 'broker', lambda: cloud.resolve_key({}, counter))
            try:
                result = subprocess.run(broker.command()[1:], shell=True, capture_output=True, text=True, timeout=10)
            finally:
                broker.close()
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn('Unlock 1Password', stderr.getvalue())


@unittest.skipUnless(Path(NODE).exists() and (cloud.ROOT / 'packages/coding-agent/dist/bundle/cli.js').exists(),
                     'needs the built Pi bundle')
class RealPiHealthProbeTests(unittest.TestCase):
    """Fresh Pi processes like T3's 5-minute status probes, with a logging fake `op` on PATH."""

    def environment(self, directory):
        home = Path(directory) / 'home'
        home.mkdir()
        # No CI flag and no OLLAMA_API_KEY: any key lookup would reach the fake `op` and be logged.
        return {'HOME': str(home), 'PATH': directory + ':/usr/bin:/bin', 'PI_NODE': NODE,
                'TMPDIR': directory}

    def test_check_rpc_and_every_variant_probe_make_zero_op_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            log = fake_op_dir(directory)
            env = self.environment(directory)
            result = subprocess.run([sys.executable, str(cloud.HERE / 'check-rpc.py')], cwd=directory, env=env,
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name, spec in cloud.VARIANTS.items():
                with self.subTest(variant=name):
                    probe = subprocess.run([str(cloud.HERE / spec['binary']), '--mode', 'rpc', '--no-session',
                                            '--offline'], input=rpc('get_available_models') + rpc('get_state'),
                                           cwd=directory, env=env, capture_output=True, text=True, timeout=60)
                    responses = [json.loads(line) for line in probe.stdout.splitlines() if line.startswith('{')]
                    self.assertTrue(any(r.get('command') == 'get_state' and r.get('success') for r in responses),
                                    probe.stderr[-500:])
                    version = subprocess.run([str(cloud.HERE / spec['binary']), '--version'], cwd=directory,
                                             env=env, capture_output=True, text=True, timeout=60)
                    self.assertEqual(version.returncode, 0, version.stderr)
            self.assertEqual(op_calls(log), [])


if __name__ == '__main__':
    unittest.main()
