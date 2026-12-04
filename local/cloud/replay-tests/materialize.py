#!/usr/bin/env python3
"""Materialize one launcher-equivalent private agent dir for the saved-session replay tests.

This helper imports the real launcher modules and calls the same functions `cloud.launch()`
calls for its private agent directory. It never resolves a credential, never starts a worker
and never performs inference.

Usage:
    python3 materialize.py <agent-dir> -- <cloud launcher arguments...>

Everything after `--` is exactly what the user would type for `./local/pi-cloud`; the helper
splits it with budget_policy.extract_launch() and reasoning_policy.extract(), builds the CLI
argument vector with cloud.launch_args(), and writes the same private files with
cloud.pi_config()/cloud.pi_settings().

It prints one JSON document on stdout containing the files it wrote, the CLI arguments, the
environment the child must run with, the reasoning/budget plans, and a provenance block.
The caller (test-replay.mjs) uses that output verbatim; nothing here is inferred by hand.

Documented divergences from cloud.launch() (see VALIDATION.md):
  * no credential lookup: PI_OLLAMA_CLOUD_KEY is the literal offline stub,
  * NODE_OPTIONS preloads rpc-offline.mjs BEFORE local/cloud/fetch-guard.mjs, because the
    fake transport must be the innermost layer; the launcher preloads only the guard,
  * REPLAY_CAPTURE is forwarded so the fake transport can record request bodies,
  * no --cloud-summary handling (staged summary extension is out of scope for replay tests),
  * `local/pi` is not executed; the caller runs the same bundle entry point directly.
"""
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLOUD = HERE.parent
sys.path.insert(0, str(CLOUD))

import budget_policy  # noqa: E402
import cloud  # noqa: E402
import reasoning_policy  # noqa: E402

FAKE_TRANSPORT = HERE / 'rpc-offline.mjs'
FETCH_GUARD = CLOUD / 'fetch-guard.mjs'
STUB_KEY = 'offline-stub'


def main(argv):
    if len(argv) < 3 or argv[1] != '--':
        print('usage: materialize.py <agent-dir> -- <launcher arguments>', file=sys.stderr)
        return 2
    agent = Path(argv[0]).resolve()
    launcher_args = argv[2:]
    agent.mkdir(parents=True, exist_ok=True)

    policy = cloud.read_policy()
    profile, summary_request, rest = budget_policy.extract_launch(launcher_args)
    reasoning, rest = reasoning_policy.extract(rest)
    if summary_request is not None:
        # Refuse silently diverging behavior instead of pretending the summary path is covered.
        raise SystemExit('replay tests do not materialize --cloud-summary')
    arguments = cloud.launch_args(rest, policy, os.environ)
    # cloud.launch() reports against arguments[3], the value the launcher chose for --model.
    report = reasoning_policy.report(policy, reasoning, arguments[3])
    plans = budget_policy.launch_plans(policy, profile)

    models = cloud.pi_config(policy, plans, reasoning)
    settings = cloud.pi_settings(policy, plans, reasoning)
    cloud.atomic_json(agent / 'models.json', models)
    cloud.atomic_json(agent / 'auth.json', {})
    cloud.atomic_json(agent / 'settings.json', settings)
    cloud.atomic_json(agent / 'policy.json', policy)
    if reasoning is not None:
        cloud.atomic_json(agent / 'reasoning-plan.json', report)
    if plans:
        cloud.atomic_json(agent / 'budget-plan.json', plans)

    sessions = agent / 'sessions'
    sessions.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(sessions, stat.S_IRWXU)

    # Mirror cloud.launch(): scrub ambient credentials, then add the launcher-owned variables.
    env = cloud.clean_environment(os.environ)
    env.update({
        'PI_CODING_AGENT_DIR': str(agent),
        'PI_OLLAMA_CLOUD_KEY': STUB_KEY,
        'PI_CODING_AGENT_SESSION_DIR': str(sessions),
        'PI_CLOUD_POLICY': str(agent / 'policy.json'),
        'PI_OFFLINE': '1',
        # Launcher sets exactly one guard preload. The fake transport is prepended so the guard
        # wraps it (the guard captures globalThis.fetch at load time).
        'NODE_OPTIONS': '--import=' + str(FAKE_TRANSPORT) + ' --import=' + str(FETCH_GUARD),
    })
    if os.environ.get('REPLAY_CAPTURE'):
        env['REPLAY_CAPTURE'] = os.environ['REPLAY_CAPTURE']

    print(json.dumps({
        'agentDir': str(agent),
        'arguments': arguments,
        'env': env,
        'profile': profile,
        'reasoning': report,
        'requestedLevel': reasoning,
        'plans': plans,
        'settings': settings,
        'models': models['providers'][cloud.PROVIDER]['models'],
        'files': sorted(p.name for p in agent.iterdir() if p.is_file()),
        'provenance': {
            'catalog': str(cloud.POLICY),
            'catalogSha256': hashlib.sha256(cloud.POLICY.read_bytes()).hexdigest(),
            'python': sys.version.split()[0],
            'cloud.py': str(cloud.__file__),
            'budget_policy.py': str(budget_policy.__file__),
            'reasoning_policy.py': str(reasoning_policy.__file__),
            'cli': str(cloud.ROOT / 'packages/coding-agent/dist/bundle/cli.js'),
            'fetchGuard': str(FETCH_GUARD),
            'fakeTransport': str(FAKE_TRANSPORT),
            'keySource': 'offline stub (resolve_key() intentionally not called)',
        },
    }, indent=None))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
