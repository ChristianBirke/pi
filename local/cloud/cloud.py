#!/usr/bin/env python3
"""Manage and launch an isolated Pi worker using only Ollama's hosted API."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

import budget_policy
import reasoning_policy

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
POLICY = HERE / 'catalog.json'
ENDPOINT = 'https://ollama.com/v1'
CATALOG = 'https://ollama.com/api/tags'
REGISTRY = 'https://registry.ollama.ai/v2/library/'
PROVIDER = 'ollama-cloud'
INSTANCE = 'pi-ollama-cloud'
# One explicit opt-in per named T3 provider instance. Each wrapper is a thin pi-cloud-* launcher
# next to this file; registration only adds an instance and never edits INSTANCE or other providers.
VARIANTS = {
    'coding': {'binary': 'pi-cloud-coding', 'display': 'Pi · Ollama Cloud · coding',
               'args': ('--cloud-profile', 'coding'), 'kind': 'budget'},
    'long': {'binary': 'pi-cloud-long', 'display': 'Pi · Ollama Cloud · long',
             'args': ('--cloud-profile', 'long'), 'kind': 'budget'},
    'max': {'binary': 'pi-cloud-max', 'display': 'Pi · Ollama Cloud · MAX',
            'args': ('--cloud-profile', 'max'), 'kind': 'budget'},
    'summary': {'binary': 'pi-cloud-summary', 'display': 'Pi · Ollama Cloud · summary',
                'args': ('--cloud-summary', 'on'), 'kind': 'summary'},
    # Effort is rejected unless the startup model is eligible (reasoning_policy.report), so the
    # wrapper pins one. The explicit pi-cloud-reasoning-high-gpt-oss:20b name is a symlink alias.
    'reasoning-high': {'binary': 'pi-cloud-reasoning-high',
                       'display': 'Pi · Ollama Cloud · reasoning high (gpt-oss:20b)',
                       'args': ('--model', 'gpt-oss:20b', '--cloud-reasoning', 'high'),
                       'kind': 'reasoning'},
}


class CloudError(Exception):
    """An error safe to display without leaking credentials or provider bodies."""


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, indent=2)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate(policy):
    if policy.get('endpoint') != ENDPOINT or policy.get('source') != CATALOG:
        raise CloudError('Cloud-only policy: endpoint must be https://ollama.com/v1')
    models = policy.get('models', [])
    ids = set()
    for model in models:
        name = model.get('id', '')
        if not re.fullmatch(r'[a-z0-9][a-z0-9._:-]*', name) or ':cloud' in name or name.endswith('-cloud'):
            raise CloudError('Cloud-only policy: invalid hosted model ID')
        if name in ids or not {'completion', 'tools'} <= set(model.get('capabilities', [])):
            raise CloudError('Cloud-only policy: model must be unique and support tools')
        # Catalog files are a trust boundary; never invent limits for missing metadata.
        if type(model.get('contextWindow')) is not int or model['contextWindow'] <= 8192:
            raise CloudError('Cloud context limit missing or invalid; run cloud.py refresh')
        if not re.fullmatch(r'https://registry\.ollama\.ai/v2/library/[a-z0-9._-]+/blobs/sha256:[a-f0-9]{64}',
                            model.get('contextSource', '')):
            raise CloudError('Cloud context source missing or invalid; run cloud.py refresh')
        output = model.get('maxTokens')
        if type(output) is not int or not 1 <= output <= model['contextWindow']:
            raise CloudError('Cloud output budget missing or invalid')
        if output > 8192:
            served = model.get('servedMaxTokens')
            if (type(served) is not int or served < output
                    or model.get('outputSource') != ENDPOINT + '/chat/completions'
                    or not model.get('outputCheckedAt')):
                raise CloudError('Cloud output budget requires verified served limit and source')
        ids.add(name)
    if not ids or policy.get('default') not in ids:
        raise CloudError('Cloud-only policy: default must be in hosted model catalog')
    return policy


def read_policy():
    try:
        return validate(json.loads(POLICY.read_text()))
    except (OSError, ValueError, TypeError, AttributeError):
        raise CloudError('Cloud catalog missing or invalid; run cloud.py refresh') from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise CloudError('Cloud request redirect rejected')


def request_json(url, key=None, body=None):
    metadata = url == CATALOG or re.fullmatch(
        re.escape(REGISTRY) + r'[a-z0-9._-]+/(?:manifests/[a-z0-9._-]+|blobs/sha256:[a-f0-9]{64})', url)
    if (url != ENDPOINT + '/chat/completions' and not metadata) or (metadata and (key or body is not None)):
        raise CloudError('Cloud-only policy: request endpoint rejected')
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = urllib.request.Request(url, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
    try:
        opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=45) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise CloudError(f'Ollama Cloud HTTP {error.code}; no fallback attempted') from None
    except (OSError, ValueError, urllib.error.URLError):
        raise CloudError('Ollama Cloud request failed or timed out; no fallback attempted') from None


def model_limits(model_id):
    """Read exact hosted context metadata from Ollama's cloud registry config."""
    name, _, tag = model_id.partition(':')
    cloud_tag = tag + '-cloud' if tag else 'cloud'
    manifest_url = REGISTRY + name + '/manifests/' + cloud_tag
    manifest = request_json(manifest_url)
    digest = manifest['config']['digest']
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
        raise CloudError('Invalid Ollama registry config digest')
    source = REGISTRY + name + '/blobs/' + digest
    config = request_json(source)
    # Registry responses are wire input. Aliases may resolve to a versioned hosted ID.
    remote = config.get('remote_model', '')
    if config.get('remote_host') != 'https://ollama.com' or not (
            remote == model_id or (not tag and remote.startswith(model_id + ':'))):
        raise CloudError('Ollama registry config does not match hosted model')
    context = config.get('context_length')
    if type(context) is not int or context <= 8192:
        raise CloudError('Ollama registry context limit missing or invalid')
    return {'contextWindow': context, 'contextSource': source, 'contextManifest': manifest_url}


def refresh():
    result = request_json(CATALOG)
    old = json.loads(POLICY.read_text()) if POLICY.exists() else None
    previous = {model['id']: model for model in old['models']} if old else {}
    models = [{'id': entry['name'], 'capabilities': entry.get('capabilities', []), **model_limits(entry['name'])}
              for entry in result['models']
              if {'tools', 'completion'} <= set(entry.get('capabilities', []))]
    for model in models:
        saved = previous.get(model['id'], {})
        # A new registry config needs a fresh output verification; never copy a different model's budget.
        if saved.get('contextSource') == model['contextSource'] and 'maxTokens' in saved:
            for field in ('maxTokens', 'servedMaxTokens', 'outputSource', 'outputCheckedAt'):
                if field in saved:
                    model[field] = saved[field]
        else:
            model['maxTokens'] = 8192
    policy = validate({'endpoint': ENDPOINT, 'source': CATALOG,
                       'checkedAt': datetime.now(timezone.utc).isoformat(),
                       'default': old['default'] if old else 'deepseek-v4.1-flash', 'models': models})
    # A retired default requires an explicit choice; never silently change inference model.
    atomic_json(POLICY, policy)
    print(f'Refreshed {len(models)} hosted tool-capable models; default {policy["default"]}')


# One exact 1Password reference (B-34a), confirmed by the user on 2026-12-08: the "api key" field.
# The former extra read of the "credential" field doubled every Touch ID prompt. Override with OLLAMA_OP_REF.
DEFAULT_OP_REF = 'op://Private/Ollama API Key/api key'
OP_TIMEOUT = 12
# RPC commands that start inference; the launcher resolves the key before forwarding them so a
# Touch ID confirmation never races Pi's 10-second key-command timeout.
INFERENCE_RPC = {'prompt', 'steer', 'follow_up', 'compact'}


def op_reference(environ=None):
    env = os.environ if environ is None else environ
    reference = env.get('OLLAMA_OP_REF', '').strip() or DEFAULT_OP_REF
    if not reference.startswith('op://'):
        raise CloudError('OLLAMA_OP_REF must be a 1Password secret reference (op://vault/item/field)')
    return reference


def resolve_key(environ=None, run=None):
    """Read the key from exactly one reference; one bounded `op read` per call (no field fallback)."""
    env = os.environ if environ is None else environ
    run = run or subprocess.run
    reference = op_reference(env)
    problem = 'skipped in CI'
    if not env.get('CI'):
        command = ['op', 'read', reference]
        try:
            result = run(command, capture_output=True, text=True, timeout=OP_TIMEOUT,
                         stdin=subprocess.DEVNULL)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip(), '1Password'
            # op's stderr is never echoed: it can contain item details.
            problem = 'op read failed (1Password locked, CLI integration off, or field not found)'
        except subprocess.TimeoutExpired:
            problem = f'op read timed out after {OP_TIMEOUT} s (1Password locked or Touch ID not confirmed)'
        except OSError:
            problem = '1Password CLI (op) could not be started'
        if sys.stdin.isatty() and sys.stdout.isatty():
            # Only a human terminal can handle manual sign-in; RPC must remain noninteractive.
            try:
                if run(['op', 'signin'], stdout=subprocess.DEVNULL, timeout=60).returncode == 0:
                    result = run(command, capture_output=True, text=True, timeout=OP_TIMEOUT,
                                 stdin=subprocess.DEVNULL)
                    if result.returncode == 0 and result.stdout.strip():
                        return result.stdout.strip(), '1Password'
            except (OSError, subprocess.TimeoutExpired):
                pass
    if env.get('OLLAMA_API_KEY', '').strip():
        return env['OLLAMA_API_KEY'].strip(), 'environment fallback'
    raise CloudError(f'Ollama Cloud key unavailable from {reference}: {problem}. Unlock 1Password and retry, '
                     'or configure OLLAMA_OP_REF / OLLAMA_API_KEY.')


class KeyBroker:
    """Hand the key to Pi on demand through a private FIFO; resolve it at most once per process.

    Pi's `!command` API key runs only when a request needs authentication (never for model listing,
    state or health probes), so T3's status checks never reach 1Password. The key stays in this
    process's memory and the pipe; it is never written to disk or to the child's environment.
    """

    def __init__(self, directory, resolver=None):
        self.resolver = resolver or resolve_key
        self.key = None
        self.source = None
        self._lock = threading.Lock()
        self._closed = False
        directory = Path(directory)
        directory.mkdir(mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        self.path = directory / 'key.fifo'
        self.lock_path = directory / 'key.lock'
        os.mkfifo(self.path, 0o600)
        self.lock_path.touch(mode=0o600)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def command(self):
        """The apiKey value for models.json: a command, never the key itself."""
        return '!' + ' '.join(shlex.quote(str(part)) for part in
                              (sys.executable, '-I', '-S', HERE / 'key-client.py', self.path, self.lock_path))

    def get(self):
        with self._lock:
            if self.key is None:
                self.key, self.source = self.resolver()
            return self.key

    def _serve(self):
        # Readers serialize on key.lock (key-client.py) and each takes one line per open.
        while not self._closed:
            try:
                descriptor = os.open(self.path, os.O_WRONLY)  # blocks until a reader opens
            except OSError:
                return
            try:
                if self._closed:
                    return
                # One line per answer, far below PIPE_BUF, so writes are atomic. A reader takes
                # exactly one line; surplus identical lines from a reopened pipe are harmless.
                try:
                    data = self.get().encode() + b'\n'
                except CloudError as error:
                    print(str(error), file=sys.stderr, flush=True)
                    data = b'\n'
                while data:
                    data = data[os.write(descriptor, data):]
            except OSError:
                pass
            finally:
                os.close(descriptor)

    def redact(self, text):
        return text.replace(self.key, '[REDACTED]') if self.key else text

    def close(self):
        self._closed = True
        try:
            # Wake a writer blocked in open(); it sees _closed and exits without writing.
            os.close(os.open(self.path, os.O_RDONLY | os.O_NONBLOCK))
        except OSError:
            pass
        self._thread.join(timeout=2)
        for path in (self.path, self.lock_path):
            try:
                os.unlink(path)
            except OSError:
                pass


def pi_config(policy, plans=(), reasoning=None, api_key='${PI_OLLAMA_CLOUD_KEY}'):
    validate(policy)
    allowances = {entry['model']: entry['responseAllowance'] for entry in plans}
    config = {'providers': {PROVIDER: {
        'name': 'Ollama Cloud', 'baseUrl': ENDPOINT, 'api': 'openai-completions',
        'apiKey': api_key, 'authHeader': True,
        'compat': {'supportsStore': False, 'supportsDeveloperRole': False,
                   'supportsReasoningEffort': False, 'maxTokensField': 'max_tokens'},
        'models': [{'id': model['id'], 'name': 'Ollama Cloud · ' + model['id'],
                    'reasoning': False, 'input': ['text'], 'contextWindow': model['contextWindow'],
                    'maxTokens': allowances.get(model['id'], model['maxTokens']), 'samplingParams': {'think': False}}
                   for model in policy['models']]}}}
    return reasoning_policy.apply_models(config, policy, reasoning)


def pi_settings(policy, plans=(), reasoning=None):
    settings = {'defaultProvider': PROVIDER, 'defaultModel': policy['default'],
                'enabledModels': [PROVIDER + '/*'], 'packages': [], 'extensions': []}
    if plans:
        settings['compaction'] = {'enabled': True, 'modelOverrides': {
            PROVIDER + '/' + entry['model']: {
                'reserveTokens': entry['reserveTokens'], 'keepRecentTokens': entry['keepRecentTokens']}
            for entry in plans}}
    return reasoning_policy.apply_settings(settings, policy, reasoning)


def plan_budget(args, policy):
    parser = argparse.ArgumentParser(description='Offline estimate-based budget planner; no credentials or inference')
    parser.add_argument('--profile', choices=budget_policy.PROFILES, default='legacy')
    parser.add_argument('--model', default=policy['default'])
    parser.add_argument('--response-target', type=int)
    parser.add_argument('--tool-growth', type=int, default=16384)
    parser.add_argument('--keep-recent', type=int, default=20000)
    parser.add_argument('--overhead', type=int, default=16384)
    parser.add_argument('--runway', type=int, default=16384)
    parser.add_argument('--input-tokens', type=int)
    options = parser.parse_args(args)
    model = next((m for m in policy['models'] if m['id'] == options.model.removeprefix(PROVIDER + '/')), None)
    if model is None:
        raise CloudError('Cloud-only policy: planner model is not in hosted catalog')
    print(json.dumps(budget_policy.plan(model, options.profile,
        response_target=options.response_target, tool_growth=options.tool_growth,
        keep_recent=options.keep_recent, overhead=options.overhead, runway=options.runway,
        input_tokens=options.input_tokens), indent=2))


def clean_environment(env):
    # Allow OS/terminal variables and T3's own per-session bridge, never ambient AI credentials.
    names = {'HOME', 'USER', 'LOGNAME', 'SHELL', 'PATH', 'TMPDIR', 'LANG', 'LC_ALL',
             'TERM', 'COLORTERM', 'SSH_AUTH_SOCK', 'PI_NODE'}
    return {name: value for name, value in env.items() if name in names or name.startswith('T3_')}


def launch_args(args, policy, env):
    ids = {model['id'] for model in policy['models']}
    chosen = policy['default']
    safe = []
    # Explicit extension is limited to the bridge materialized by T3 for this session.
    bridge = env.get('T3_PI_MCP_EXTENSION_PATH')
    value_flags = {'--mode', '--session', '--session-id', '--session-dir', '--name', '-n',
                   '--tools', '-t', '--exclude-tools', '-xt', '--system-prompt',
                   '--append-system-prompt', '--thinking', '--tui-mode'}
    plain_flags = {'--no-session', '--print', '-p', '--offline', '--no-tools', '-nt',
                   '--no-builtin-tools', '-nbt', '--no-extensions', '--no-skills',
                   '--no-prompt-templates', '--no-themes', '--no-context-files',
                   '--no-approve', '-na', '--verbose', '--list-models', '--no-mcp'}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--':
            safe += args[index:]
            break
        if arg in {'--model', '--provider', '--models', '--extension', '-e'} | value_flags:
            index += 1
            if index >= len(args):
                raise CloudError('Missing CLI option value')
            value = args[index]
            if arg == '--model':
                chosen = value.removeprefix(PROVIDER + '/')
                if chosen not in ids:
                    raise CloudError('Cloud-only policy: model is not in hosted catalog')
            elif arg == '--provider':
                if value != PROVIDER:
                    raise CloudError('Cloud-only policy: provider rejected')
            elif arg == '--models':
                if value != PROVIDER + '/*':
                    raise CloudError('Cloud-only policy: model scope rejected')
            elif arg in {'--extension', '-e'}:
                if not bridge or Path(value).resolve() != Path(bridge).resolve():
                    raise CloudError('Cloud-only policy: only the T3 session bridge extension is allowed')
                safe += [arg, value]
            else:
                safe += [arg, value]
        elif arg in plain_flags:
            safe.append(arg)
        elif arg.startswith('-'):
            raise CloudError('Cloud-only policy: unsupported CLI option')
        else:
            if not safe or safe[-1] != '--':
                # Positional messages work; commands that change auth/config are intentionally excluded.
                if arg in {'auth', 'config', 'install', 'remove', 'uninstall', 'update', 'list', 'mcp'}:
                    raise CloudError('Cloud-only policy: management command rejected')
            safe.append(arg)
        index += 1
    return ['--provider', PROVIDER, '--model', chosen, '--models', PROVIDER + '/*',
            '--no-approve', '--no-extensions', '--no-skills', '--no-prompt-templates', '--no-themes'] + safe


def check_rpc(command, policy):
    if not isinstance(command, dict):
        raise CloudError('Invalid RPC command')
    if command.get('type') == 'set_model':
        if command.get('provider') != PROVIDER or command.get('modelId') not in {m['id'] for m in policy['models']}:
            raise CloudError('Cloud-only policy: RPC model rejected')


def summary_launch(policy, summary_request):
    """Launcher-owned summary policy contents and pinned extension path for one explicit opt-in."""
    policy_json = budget_policy.summary_policy([model['id'] for model in validate(policy)['models']],
                                               summary_request)
    windows = {model['id']: model['contextWindow'] for model in policy['models']}
    # Review F5: branchReserveTokens must fit every served window; otherwise the runtime hook
    # would cancel every summary for small-window models. Fail closed before credential access.
    if min((windows[key] for key in policy_json['modelIds'] if key in windows), default=0) \
            <= policy_json['branchReserveTokens']:
        raise CloudError('Summary branch reserve must stay below the smallest served context window')
    extension = HERE / 'summary-policy' / 'extension.ts'
    if not extension.is_file():
        raise CloudError('Staged summary extension missing; bounded summaries will not be enabled')
    return policy_json, extension


def launch(args):
    if args in (['--version'], ['-v'], ['--help'], ['-h']):
        with tempfile.TemporaryDirectory(prefix='pi-cloud-info-') as temporary:
            env = clean_environment(os.environ)
            env.update({'PI_CODING_AGENT_DIR': temporary, 'PI_OFFLINE': '1'})
            return subprocess.call([str(ROOT / 'local/pi'), '--no-approve', '--no-extensions', *args], env=env)
    policy = read_policy()
    profile, summary_request, args = budget_policy.extract_launch(args)
    reasoning, args = reasoning_policy.extract(args)
    arguments = launch_args(args, policy, os.environ)
    reasoning_report = reasoning_policy.report(policy, reasoning, arguments[3])
    plans = budget_policy.launch_plans(policy, profile)
    # Explicit opt-in only: without --cloud-summary no environment variable is set and no
    # summary extension is registered, so launcher behavior is exactly the pre-summary baseline.
    summary = None
    if summary_request is not None:
        summary = summary_launch(policy, summary_request)
    rpc = '--mode' in arguments and arguments[arguments.index('--mode') + 1] == 'rpc'
    env = clean_environment(os.environ)
    with tempfile.TemporaryDirectory(prefix='pi-ollama-cloud-') as temporary:
        broker = KeyBroker(Path(temporary) / 'broker')
        try:
            return run_pi(arguments, env, temporary, broker, rpc, policy, plans, reasoning, reasoning_report,
                          profile, summary)
        finally:
            broker.close()


def run_pi(arguments, env, temporary, broker, rpc, policy, plans, reasoning, reasoning_report, profile, summary):
    # B-34a: RPC sessions (T3 sessions and T3's 5-minute provider status probes) resolve the key
    # lazily, at the first request that needs it; other modes always infer, so resolve up front.
    if not rpc:
        broker.get()
    agent = Path(temporary)
    atomic_json(agent / 'models.json', pi_config(policy, plans, reasoning, broker.command()))
    atomic_json(agent / 'auth.json', {})
    atomic_json(agent / 'settings.json', pi_settings(policy, plans, reasoning))
    if reasoning is not None:
        atomic_json(agent / 'reasoning-plan.json', reasoning_report)
        print('Cloud reasoning requested: ' + reasoning + '; fresh GPT-OSS default: ' + reasoning +
              '; effective restored/current level: inspect get_state (see REASONING-POLICY.md)', file=sys.stderr)
    if plans:
        atomic_json(agent / 'budget-plan.json', plans)
        print('Cloud budget profile: ' + profile + '; built-in summaries share its allowance; '
              'reserve planning uses estimates (see BUDGET-POLICY.md)', file=sys.stderr)
    atomic_json(agent / 'policy.json', policy)
    if summary is not None:
        summary_policy, summary_extension = summary
        atomic_json(agent / 'summary-policy.json', summary_policy)
        # Registration mirrors the bundled-CLI proof in summary-policy/test-rpc.mjs:
        # the explicit trusted --extension after --no-extensions, plus the policy env var.
        insert_at = arguments.index('--no-extensions') + 1
        arguments[insert_at:insert_at] = ['--extension', str(summary_extension)]
        env.update({'PI_CLOUD_SUMMARY_POLICY': str(agent / 'summary-policy.json')})
        print('Cloud summary budget: ' + str(summary_policy['maxTokens'])
              + ' tokens per summary request, split-turn operations may use two capped requests, '
                'timeout ' + str(summary_policy['timeoutMs']) + ' ms, fail-closed (see BUDGET-POLICY.md); '
                'ordinary turns unchanged', file=sys.stderr)
    sessions = Path.home() / '.local/state/pi-ollama-cloud/sessions'
    sessions.mkdir(parents=True, exist_ok=True, mode=0o700)
    env.update({'PI_CODING_AGENT_DIR': temporary,
                'PI_CODING_AGENT_SESSION_DIR': str(sessions),
                'PI_CLOUD_POLICY': str(agent / 'policy.json'), 'PI_OFFLINE': '1',
                'NODE_OPTIONS': '--import=' + str(HERE / 'fetch-guard.mjs')})
    if sys.stdin.isatty() and sys.stdout.isatty():
        return subprocess.call([str(ROOT / 'local/pi'), *arguments], env=env)
    # Pi's print mode reads piped stdin until EOF. A terminal stdin forwarded through a pipe never
    # reaches EOF, so non-RPC launches from a terminal give Pi no stdin (like Pi on a TTY).
    forward = rpc or not sys.stdin.isatty()
    child = subprocess.Popen([str(ROOT / 'local/pi'), *arguments], env=env,
                             stdin=subprocess.PIPE if forward else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    output_lock = threading.Lock()
    def copy_output(source, target):
        for line in source:
            with output_lock:
                target.write(broker.redact(line))
                target.flush()
    output_threads = []
    for source, target in ((child.stdout, sys.stdout), (child.stderr, sys.stderr)):
        thread = threading.Thread(target=copy_output, args=(source, target), daemon=True)
        thread.start()
        output_threads.append(thread)
    def forward_input():
        for line in sys.stdin:
            if rpc:
                command = {}
                try:
                    command = json.loads(line)
                    check_rpc(command, policy)
                    if isinstance(command, dict) and command.get('type') in INFERENCE_RPC:
                        broker.get()
                except (ValueError, CloudError) as error:
                    with output_lock:
                        print(json.dumps({'type': 'response', 'id': command.get('id') if isinstance(command, dict) else None,
                                          'command': command.get('type') if isinstance(command, dict) else None,
                                          'success': False, 'error': str(error) if isinstance(error, CloudError) else 'Invalid RPC JSON'}), flush=True)
                    continue
            try:
                child.stdin.write(line)
                child.stdin.flush()
            except (BrokenPipeError, OSError):
                return
        child.stdin.close()
    if forward:
        threading.Thread(target=forward_input, daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda number, _frame: child.send_signal(number))
    code = child.wait()
    for thread in output_threads:
        thread.join(timeout=2)
    return code


def variant_plan(policy, variant):
    """Validate one named opt-in variant offline; never resolves a key or starts a process."""
    spec = VARIANTS.get(variant)
    if spec is None:
        raise CloudError('Unknown cloud variant; choose ' + ', '.join(VARIANTS))
    wrapper = HERE / spec['binary']
    if not wrapper.is_file():
        raise CloudError('Variant launcher missing: ' + spec['binary'])
    try:
        profile, summary_request, rest = budget_policy.extract_launch(list(spec['args']))
        reasoning, rest = reasoning_policy.extract(rest)
        plans = budget_policy.launch_plans(policy, profile)
        arguments = launch_args(rest, policy, {})
        report = reasoning_policy.report(policy, reasoning, arguments[3])
        summary = summary_launch(policy, summary_request) if summary_request is not None else None
    except (budget_policy.BudgetError, reasoning_policy.ReasoningError) as error:
        raise CloudError('Variant ' + variant + ': ' + str(error)) from None
    models = policy['models']
    if report['requestedLevel'] is not None:
        # A reasoning instance is only meaningful for eligible models; keep the picker narrow.
        models = [model for model in policy['models'] if model['id'] in reasoning_policy.ELIGIBLE]
    return {'spec': spec, 'wrapper': wrapper, 'profile': profile, 'plans': plans,
            'summary': summary, 'reasoning': report['requestedLevel'], 'models': models}


def variant_argument(args):
    """Parse the optional --variant of register-t3; no other register arguments are accepted."""
    if not args:
        return None
    if len(args) == 2 and args[0] == '--variant':
        value = args[1]
    elif len(args) == 1 and args[0].startswith('--variant='):
        value = args[0].split('=', 1)[1]
    else:
        raise CloudError('register-t3 accepts only --variant <name>; run cloud.py variants')
    if not value:
        raise CloudError('register-t3 --variant requires a variant name')
    return value


def register_t3(policy, variant=None):
    """Add (never replace) the baseline or one variant instance; other providers are preserved."""
    validate(policy)
    instance = INSTANCE
    display = 'Pi · Ollama Cloud'
    binary = ROOT / 'local/pi-cloud'
    models = policy['models']
    if variant is not None:
        activation = variant_plan(policy, variant)
        instance = INSTANCE + '-' + variant
        display = activation['spec']['display']
        binary = activation['wrapper']
        models = activation['models']
    settings = Path.home() / '.t3/userdata/settings.json'
    data = json.loads(settings.read_text())
    backup = Path.home() / '.t3/caches/145-pi-cloud/settings.before-cloud.json'
    if not backup.exists():
        atomic_json(backup, data)
    data.setdefault('providerInstances', {})[instance] = {
        'driver': 'pi', 'displayName': display, 'enabled': True,
        'config': {'binaryPath': str(binary),
                   'customModels': [{'slug': PROVIDER + '/' + m['id'], 'name': 'Ollama Cloud · ' + m['id']}
                                    for m in models]}}
    atomic_json(settings, data)
    print(f'Registered {instance}; existing providers preserved')


def smoke(policy):
    key, source = resolve_key()
    model = policy['default']
    messages = [{'role': 'user', 'content': 'Call echo with value PI_CLOUD_OK, then repeat its result. Do not explain.'}]
    tool = {'type': 'function', 'function': {'name': 'echo', 'description': 'Return value unchanged',
            'parameters': {'type': 'object', 'properties': {'value': {'type': 'string'}}, 'required': ['value']}}}
    body = {'model': model, 'messages': messages, 'tools': [tool], 'stream': False,
            'max_tokens': 128, 'temperature': 0, 'think': False}
    result = request_json(ENDPOINT + '/chat/completions', key, body)
    message = result['choices'][0]['message']
    calls = message.get('tool_calls', [])
    if len(calls) != 1 or calls[0]['function']['name'] != 'echo' or json.loads(calls[0]['function']['arguments']) != {'value': 'PI_CLOUD_OK'}:
        raise CloudError('Authenticated inference returned, but expected tool call was not verified')
    messages += [message, {'role': 'tool', 'tool_call_id': calls[0]['id'], 'content': 'PI_CLOUD_OK'}]
    result = request_json(ENDPOINT + '/chat/completions', key, body)
    if 'PI_CLOUD_OK' not in (result['choices'][0]['message'].get('content') or ''):
        raise CloudError('Tool result replay failed verification')
    print(f'PASS authenticated cloud inference + echo tool + result replay: {model}; key from {source}')


def smoke_reason(stdout, stderr):
    """Last safe diagnostic line: launcher stderr (CloudError text) or a Pi event's errorMessage."""
    def text(value):
        return value.decode(errors='replace') if isinstance(value, bytes) else (value or '')
    for line in reversed(text(stdout).splitlines()):
        try:
            message = json.loads(line).get('message') if line.startswith('{') else None
        except ValueError:
            continue
        if isinstance(message, dict) and message.get('errorMessage'):
            return ': ' + str(message['errorMessage'])[:300]
    reason = next((line for line in reversed(text(stderr).splitlines()) if line.strip()), '')
    return ': ' + reason[:300] if reason else ''


def smoke_pi(policy):
    with tempfile.TemporaryDirectory(prefix='pi-cloud-tool-check-') as temporary:
        marker = Path(temporary) / 'marker.txt'
        marker.write_text('PI_CLOUD_READ_OK\n')
        try:
            result = subprocess.run([str(ROOT / 'local/pi-cloud'), '--mode', 'json', '--no-session',
                '--no-context-files', '--tools', 'read', '-p',
                f'Use the read tool on {marker}. Reply with only the marker found in the file.'],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as error:
            raise CloudError('Pi cloud tool smoke timed out after 120 s' + smoke_reason(error.stdout, error.stderr)) \
                from None
        events = []
        for line in result.stdout.splitlines():
            try:
                events.append(json.loads(line)) if line.startswith('{') else None
            except ValueError:
                continue
        # Only shown when the smoke fails anyway; a retried transient error is not a failure.
        hint = smoke_reason(result.stdout, result.stderr)
        if result.returncode:
            raise CloudError('Pi cloud tool smoke failed' + (hint or '; see configuration and credential checks'))
        final = next((event for event in events if event.get('type') == 'agent_end'), None)
        messages = final.get('messages', []) if final else []
        results = [message for message in messages if message.get('role') == 'toolResult']
        assistants = [message for message in messages if message.get('role') == 'assistant']
        if not results or not any(message.get('toolName') == 'read' and not message.get('isError') for message in results):
            raise CloudError('Pi cloud read tool not verified' + hint)
        if not assistants or 'PI_CLOUD_READ_OK' not in json.dumps(assistants[-1].get('content')):
            raise CloudError('Pi cloud final marker not verified' + hint)
        if any(message.get('provider') != PROVIDER or message.get('model') != policy['default'] for message in assistants):
            raise CloudError('Pi cloud model identity mismatch' + hint)
        print(f'PASS Pi inference + read tool + final marker: {policy["default"]}; {len(assistants)} inference turns')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['launch', 'refresh', 'list', 'set-default', 'register-t3', 'variants',
                                           'key-check', 'smoke', 'smoke-pi', 'plan-budget'])
    args, remainder = parser.parse_known_args()
    try:
        if args.action == 'launch':
            return launch(remainder)
        if args.action == 'refresh':
            refresh()
        elif args.action == 'key-check':
            _key, source = resolve_key()
            print('Credential available from ' + source + '; entitlement not yet tested')
        else:
            policy = read_policy()
            if args.action == 'plan-budget':
                plan_budget(remainder, policy)
            elif args.action == 'list':
                for model in policy['models']:
                    print(('* ' if model['id'] == policy['default'] else '  ') + model['id'])
            elif args.action == 'set-default':
                if len(remainder) != 1:
                    raise CloudError('Pass exactly one hosted model ID')
                policy['default'] = remainder[0]
                atomic_json(POLICY, validate(policy))
                print('Default for new cloud workers: ' + policy['default'])
            elif args.action == 'variants':
                for name, spec in VARIANTS.items():
                    activation = variant_plan(policy, name)
                    print(f'{name}\t{INSTANCE}-{name}\t{spec["kind"]}\t{activation["wrapper"]}\t'
                          + ' '.join(spec['args']))
            elif args.action == 'register-t3':
                register_t3(policy, variant_argument(remainder))
            elif args.action == 'smoke':
                smoke(policy)
            elif args.action == 'smoke-pi':
                smoke_pi(policy)
        return 0
    except (CloudError, budget_policy.BudgetError, reasoning_policy.ReasoningError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        # Only the exception type is shown: messages could echo configuration or response content.
        print('Cloud configuration or response invalid (' + type(error).__name__ + '); no fallback attempted',
              file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
