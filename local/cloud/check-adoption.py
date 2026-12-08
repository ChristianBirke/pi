#!/usr/bin/env python3
"""Offline adoption check for the named T3 activation variants.

For every wrapper in cloud.VARIANTS this verifies two things without hosted inference:

  1. Materialization: `cloud.launch()` itself is executed with its credential lookup, child
     spawn and temporary-directory cleanup replaced by in-process fakes. The files, argv and
     environment it constructs are observed exactly as a fresh provider process would get them.
  2. Fresh-process observation (budget and reasoning variants): the real wrapper is started in
     RPC mode with a stub key, PI_OFFLINE=1, the launcher's fetch guard and a throwaway HOME.
     Only `get_available_models` and `get_state` are requested; no prompt, no compaction, no
     network. Summary variants are materialization-only by design (proving a summary would
     require a launched compaction, which this checker deliberately never does).

It never reads or writes ~/.t3/userdata/settings.json, never registers anything, and never
signals a running worker. It has no live-T3 target; `--t3`/`--live-t3` are refused.

Usage:
    python3 check-adoption.py [--variant NAME] [--no-rpc] [-v]
"""
import argparse
import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from contextlib import redirect_stderr

import budget_policy
import cloud
import reasoning_policy

STUB_KEY = 'offline-adoption-stub'
HERE = cloud.HERE
CHILD_PATH = '/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'


class Check:
    def __init__(self):
        self.rows = []

    def expect(self, name, actual, expected):
        self.rows.append((name, actual == expected, f'{actual!r} == {expected!r}'))
        return actual == expected

    def truth(self, name, actual, detail=''):
        self.rows.append((name, bool(actual), detail or repr(actual)))
        return bool(actual)

    @property
    def ok(self):
        return all(passed for _name, passed, _detail in self.rows)


def clean_child_environment(home):
    """No T3_*, no ambient PI_*, no NODE_OPTIONS: only what a fresh standalone launcher needs."""
    env = {name: os.environ[name] for name in ('LANG', 'LC_ALL', 'TERM', 'SHELL', 'USER', 'LOGNAME')
           if name in os.environ}
    env.update({'HOME': str(home), 'PATH': CHILD_PATH, 'CI': '1',
                'OLLAMA_API_KEY': STUB_KEY, 'PI_SKIP_VERSION_CHECK': '1'})
    return env


class KeepTemporaryDirectory:
    """Stand-in for tempfile.TemporaryDirectory that survives its context manager."""

    root = None

    def __init__(self, prefix=None, suffix=None, dir=None):
        self.path = tempfile.mkdtemp(prefix=prefix or 'tmp', suffix=suffix or '',
                                     dir=dir or self.root)

    def __enter__(self):
        return self.path

    def __exit__(self, *_exception):
        return False


def materialize(name, workspace):
    """Run cloud.launch(name) with no key lookup and no child process; return its real artifacts."""
    spec = cloud.VARIANTS[name]
    argv = [*spec['args'], '--mode', 'rpc', '--no-session', '--offline']
    calls = []
    stderr = io.StringIO()
    home = workspace / ('home-' + name)
    home.mkdir()

    def fake_call(command, env=None, **_kwargs):
        calls.append((command, env))
        return 0

    def refuse_popen(*_args, **_kwargs):
        raise AssertionError('materialization must not start a child process')

    KeepTemporaryDirectory.root = str(workspace)
    clean = {'PATH': CHILD_PATH, 'LANG': os.environ.get('LANG', 'C.UTF-8'),
             'HOME': str(home), 'TMPDIR': str(workspace)}
    with patch.object(cloud.Path, 'home', return_value=home), \
            patch.object(tempfile, 'TemporaryDirectory', KeepTemporaryDirectory), \
            patch.object(cloud, 'resolve_key', side_effect=AssertionError('RPC launch resolved the key')), \
            patch.object(cloud.subprocess, 'call', side_effect=fake_call), \
            patch.object(cloud.subprocess, 'Popen', side_effect=refuse_popen), \
            patch.object(cloud.sys.stdin, 'isatty', return_value=True), \
            patch.object(cloud.sys.stdout, 'isatty', return_value=True), \
            patch.dict(os.environ, clean, clear=True), \
            redirect_stderr(stderr):
        code = cloud.launch(argv)
    if code != 0 or len(calls) != 1:
        raise RuntimeError(f'materialization did not complete cleanly (code={code}, calls={len(calls)})')
    command, env = calls[0]
    agent = Path(env['PI_CODING_AGENT_DIR'])
    return {'agent': agent, 'args': command[1:], 'env': env, 'stderr': stderr.getvalue(),
            'home': home, 'files': sorted(entry.name for entry in agent.iterdir())}


def read_json(agent, name):
    return json.loads((agent / name).read_text())


def check_common(name, spec, made, check):
    agent, env, args = made['agent'], made['env'], made['args']
    check.truth('agent dir materialized', agent.is_dir(), str(agent))
    wrapper_text = (HERE / spec['binary']).read_text()
    check.truth('wrapper carries the declared opt-in',
                ' '.join(spec['args']) in wrapper_text, ' '.join(spec['args']))
    check.expect('materialized files', made['files'], sorted(
        ['auth.json', 'broker', 'models.json', 'policy.json', 'settings.json']
        + (['budget-plan.json'] if spec['kind'] == 'budget' else [])
        + (['reasoning-plan.json'] if spec['kind'] == 'reasoning' else [])
        + (['summary-policy.json'] if spec['kind'] == 'summary' else [])))
    check.expect('provider argument', args[:2], ['--provider', cloud.PROVIDER])
    check.expect('model scope argument', args[4:6], ['--models', cloud.PROVIDER + '/*'])
    check.expect('offline flag', env.get('PI_OFFLINE'), '1')
    check.expect('policy path', env.get('PI_CLOUD_POLICY'), str(agent / 'policy.json'))
    # B-34a: RPC launches never resolve the key up front; Pi asks the KeyBroker on first inference.
    check.truth('no key in child environment', 'PI_OLLAMA_CLOUD_KEY' not in env
                and STUB_KEY not in json.dumps(env))
    api_key = read_json(agent, 'models.json')['providers'][cloud.PROVIDER]['apiKey']
    check.truth('lazy key-broker apiKey command', api_key.startswith('!') and 'key-client.py' in api_key
                and STUB_KEY not in api_key, api_key[:40])
    check.truth('fetch guard preload', str(HERE / 'fetch-guard.mjs') in env.get('NODE_OPTIONS', ''))
    check.truth('no ambient summary policy', 'PI_CLOUD_SUMMARY_POLICY' not in env
                or spec['kind'] == 'summary')


def check_budget(name, spec, made, check):
    policy = cloud.read_policy()
    profile = budget_policy.extract_launch(list(spec['args']))[0]
    plans = budget_policy.launch_plans(policy, profile)
    models = read_json(made['agent'], 'models.json')['providers'][cloud.PROVIDER]['models']
    settings = read_json(made['agent'], 'settings.json')
    expected = {entry['model']: entry for entry in plans}
    catalog = {model['id']: model for model in policy['models']}
    check.expect('profile', profile, spec['args'][1])
    check.truth('plans cover catalog', len(plans) == len(policy['models']), f'{len(plans)} plans')
    check.expect('model ids', [model['id'] for model in models], list(catalog))
    check.expect('context windows', [model['contextWindow'] for model in models],
                 [catalog[model['id']]['contextWindow'] for model in models])
    check.expect('response allowances', [model['maxTokens'] for model in models],
                 [expected[model['id']]['responseAllowance'] for model in models])
    overrides = settings.get('compaction', {}).get('modelOverrides', {})
    check.expect('compaction keys', sorted(overrides),
                 sorted(cloud.PROVIDER + '/' + model['id'] for model in policy['models']))
    check.expect('compaction reserves',
                 {key: (value['reserveTokens'], value['keepRecentTokens'])
                  for key, value in overrides.items()},
                 {cloud.PROVIDER + '/' + entry['model']:
                  (entry['reserveTokens'], entry['keepRecentTokens']) for entry in plans})
    check.truth('budget notice', 'Cloud budget profile: ' + profile in made['stderr'])
    if profile == 'max':
        maxed = [entry for entry in plans if entry['responseAllowance'] == 393216]
        check.truth('MAX allowance applied to digest-bound DeepSeek only',
                    bool(maxed) and all(entry['model'] in budget_policy.DEEPSEEK_MAX for entry in maxed),
                    f'{len(maxed)} MAX models')


def check_summary(name, spec, made, check):
    policy = cloud.read_policy()
    expected = budget_policy.summary_policy([model['id'] for model in policy['models']], 8192)
    actual = read_json(made['agent'], 'summary-policy.json')
    args, env = made['args'], made['env']
    extension = HERE / 'summary-policy' / 'extension.ts'
    check.expect('summary policy', actual, expected)
    check.expect('model ids', actual['modelIds'], [model['id'] for model in policy['models']])
    check.expect('token ceiling', actual['maxTokens'], budget_policy.SUMMARY_CEILING)
    check.expect('policy env var', env.get('PI_CLOUD_SUMMARY_POLICY'),
                 str(made['agent'] / 'summary-policy.json'))
    check.truth('extension file', extension.is_file(), str(extension))
    at = args.index('--no-extensions') + 1 if '--no-extensions' in args else -1
    check.expect('extension registered after --no-extensions', args[at:at + 2],
                 ['--extension', str(extension)])
    baseline = read_json(made['agent'], 'models.json')['providers'][cloud.PROVIDER]['models']
    check.expect('ordinary allowances unchanged', [model['maxTokens'] for model in baseline],
                 [model['maxTokens'] for model in policy['models']])
    check.truth('no budget profile installed',
                'compaction' not in read_json(made['agent'], 'settings.json'))
    check.truth('summary notice', 'Cloud summary budget: 8192 tokens' in made['stderr'])


def check_reasoning(name, spec, made, check):
    policy = cloud.read_policy()
    startup = spec['args'][spec['args'].index('--model') + 1]
    level = spec['args'][spec['args'].index('--cloud-reasoning') + 1]
    models = {model['id']: model for model in
              read_json(made['agent'], 'models.json')['providers'][cloud.PROVIDER]['models']}
    settings = read_json(made['agent'], 'settings.json')
    report = read_json(made['agent'], 'reasoning-plan.json')
    check.expect('startup model', made['args'][3], startup)
    check.truth('startup model eligible', startup in reasoning_policy.ELIGIBLE, startup)
    for model_id in reasoning_policy.ELIGIBLE:
        entry = models[model_id]
        check.expect(model_id + ' reasoning flag', entry.get('reasoning'), True)
        check.expect(model_id + ' effort support', entry.get('compat'),
                     {'supportsReasoningEffort': True, 'thinkingFormat': 'openai'})
        check.expect(model_id + ' effort map', entry.get('thinkingLevelMap'),
                     reasoning_policy.LEVEL_MAP)
        check.truth(model_id + ' sampling override removed', 'samplingParams' not in entry)
    others = [entry for model_id, entry in models.items() if model_id not in reasoning_policy.ELIGIBLE]
    check.truth('non-eligible models keep baseline metadata',
                all(entry.get('reasoning') is False and 'thinkingLevelMap' not in entry
                    and 'compat' not in entry
                    and entry.get('samplingParams') == {'think': False} for entry in others),
                f'{len(others)} models')
    check.expect('per-model thinking defaults', settings.get('modelThinkingLevels'),
                 {cloud.PROVIDER + '/' + model_id: level for model_id in reasoning_policy.ELIGIBLE})
    check.expect('reasoning plan', (report.get('requestedLevel'), report.get('startupModel'),
                                   report.get('expectedFreshLevel')), (level, startup, level))
    check.truth('reasoning notice', 'Cloud reasoning requested: ' + level in made['stderr'])


class RpcSession:
    """Minimal RPC client for one disposable wrapper process; no inference, no sessions."""

    def __init__(self, wrapper, home):
        self.stderr = []
        self.output = queue.Queue()
        self.process = subprocess.Popen(
            [str(wrapper), '--mode', 'rpc', '--no-session', '--no-context-files', '--offline'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, cwd=str(cloud.ROOT), env=clean_child_environment(home))

        def collect_stdout():
            for line in self.process.stdout:
                try:
                    self.output.put(json.loads(line))
                except ValueError:
                    pass

        def collect_stderr():
            for line in self.process.stderr:
                self.stderr.append(line)

        threading.Thread(target=collect_stdout, daemon=True).start()
        threading.Thread(target=collect_stderr, daemon=True).start()

    def request(self, command, timeout=45):
        self.process.stdin.write(json.dumps({'id': 'adoption', **command}) + '\n')
        self.process.stdin.flush()
        while True:
            result = self.output.get(timeout=timeout)
            if result.get('type') == 'response' and result.get('id') == 'adoption':
                return result

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def check_rpc(name, spec, made, check, workspace):
    home = workspace / ('rpc-home-' + name)
    home.mkdir()
    session = RpcSession(HERE / spec['binary'], home)
    try:
        inventory = session.request({'type': 'get_available_models'})
        state = session.request({'type': 'get_state'})
        check.truth('RPC inventory', inventory.get('success'), str(inventory.get('error')))
        check.truth('RPC state', state.get('success'), str(state.get('error')))
        expected = {model['id']: model for model in
                    read_json(made['agent'], 'models.json')['providers'][cloud.PROVIDER]['models']}
        models = inventory['data']['models']
        check.expect('RPC model ids', sorted(model['id'] for model in models), sorted(expected))
        check.expect('RPC context/output limits',
                     sorted((model['id'], model['contextWindow'], model['maxTokens'])
                            for model in models),
                     sorted((model_id, entry['contextWindow'], entry['maxTokens'])
                            for model_id, entry in expected.items()))
        check.truth('RPC hosted-only provider',
                    all(model['provider'] == cloud.PROVIDER and model['baseUrl'] == cloud.ENDPOINT
                        for model in models))
        active = state['data']['model']
        check.expect('RPC active model id', active['id'], made['args'][3])
        check.expect('RPC active model allowance', active['maxTokens'],
                     expected[active['id']]['maxTokens'])
        if spec['kind'] == 'reasoning':
            level = spec['args'][spec['args'].index('--cloud-reasoning') + 1]
            check.expect('RPC reasoning flag', active.get('reasoning'), True)
            # get_state merges the provider-level compat flags into the model; assert the subset.
            check.expect('RPC effort support',
                         {key: active.get('compat', {}).get(key) for key in
                          ('supportsReasoningEffort', 'thinkingFormat')},
                         {'supportsReasoningEffort': True, 'thinkingFormat': 'openai'})
            check.expect('RPC effort map', active.get('thinkingLevelMap'), reasoning_policy.LEVEL_MAP)
            check.expect('RPC effective level', state['data']['thinkingLevel'], level)
    except (queue.Empty, BrokenPipeError, KeyError, OSError, ValueError) as error:
        check.truth('RPC session', False, f'{type(error).__name__}: {error}')
    finally:
        session.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--t3' in argv or '--live-t3' in argv:
        print('check-adoption is offline only: it never reads or writes live T3 settings, '
              'registers no instance and touches no worker', file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--variant', choices=list(cloud.VARIANTS), action='append')
    parser.add_argument('--no-rpc', action='store_true', help='materialization checks only')
    parser.add_argument('-v', '--verbose', action='store_true', help='print every check')
    options = parser.parse_args(argv)
    if os.environ.get('T3_PI_MCP_EXTENSION_PATH') or os.environ.get('T3_MCP_URL'):
        print('note: running inside a T3 worker shell. Only local wrappers are exercised; live '
              'settings are never read, and child environments are scrubbed of T3_* variables.',
              file=sys.stderr)

    selected = options.variant or list(cloud.VARIANTS)
    workspace = Path(tempfile.mkdtemp(prefix='pi-cloud-adoption-'))
    keep = os.environ.get('PI_CLOUD_ADOPTION_KEEP')
    rows = []
    try:
        for name in selected:
            spec = cloud.VARIANTS[name]
            check = Check()
            try:
                made = materialize(name, workspace)
                check_common(name, spec, made, check)
                {'budget': check_budget, 'summary': check_summary,
                 'reasoning': check_reasoning}[spec['kind']](name, spec, made, check)
                rpc_done = False
                if not options.no_rpc and spec['kind'] in ('budget', 'reasoning'):
                    check_rpc(name, spec, made, check, workspace)
                    rpc_done = True
            except Exception as error:  # a broken variant must report, not abort the table
                check.truth('variant check', False, f'{type(error).__name__}: {error}')
                made, rpc_done = None, False
            rows.append((name, spec['kind'], check, rpc_done, made))
    finally:
        if keep:
            print('kept workspace: ' + str(workspace), file=sys.stderr)
        else:
            shutil.rmtree(workspace, ignore_errors=True)

    print('=== ADOPTION RESULTS ===')
    print(f'{"VARIANT":16} {"KIND":10} {"MATERIALIZE":12} {"RPC":8} RESULT')
    for name, kind, check, rpc_done, _made in rows:
        materialized = len([row for row in check.rows if row[1]])
        print(f'{name:16} {kind:10} {materialized}/{len(check.rows):<10} '
              f'{"checked" if rpc_done else "skipped":8} {"PASS" if check.ok else "FAIL"}')
    failures = [(name, row) for name, _kind, check, _rpc, _made in rows
                for row in check.rows if not row[1]]
    if options.verbose:
        for name, _kind, check, _rpc, made in rows:
            print(f'--- {name} ---')
            for claim, passed, detail in check.rows:
                print(f'  [{"PASS" if passed else "FAIL"}] {claim}: {detail}')
    for name, (claim, _passed, detail) in failures:
        print(f'FAIL {name}: {claim} ({detail})', file=sys.stderr)
    passed = all(check.ok for _name, _kind, check, _rpc, _made in rows)
    print(f'{len(rows)} variants; ' + ('PASS' if passed else 'FAIL'))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
