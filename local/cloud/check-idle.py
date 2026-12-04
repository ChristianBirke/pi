#!/usr/bin/env python3
"""Read-only report of running local Pi / Ollama Cloud workers.

Uses /bin/ps only: no signals, no kills, no worker restarts and no opening of agent or session
directories. It prints IDLE, or every matching process with its PID, start time, role and the
agent directory that /bin/ps exposes in the process environment (macOS needs `ps -x -E`).

Matching is deliberately narrow: the cloud launcher (`cloud.py launch`), the variant wrappers
(`local/cloud/pi-cloud-*`), the baseline `local/pi-cloud`, and Pi processes whose environment
carries a launcher-owned `PI_CODING_AGENT_DIR` (`pi-ollama-cloud-*`) or
`PI_PROVIDER=ollama-cloud`. Pi renames its worker process to `pi`, and that title rewrite also
hides the worker environment from ps on macOS; a direct child of a matched launcher is therefore
reported as a worker as well. Generic `local/pi` workers without those markers are not reported.

Exit status: 0 = IDLE, 1 = active processes printed, 2 = ps unavailable/unreadable.
The exit status is a report, not an error: running this while a worker is active is expected.

Usage:
    python3 check-idle.py [--json]
"""
import argparse
import json
import os
import re
import subprocess
import sys

PS = '/bin/ps'
PROVIDER = 'ollama-cloud'
AGENT_PREFIX = 'pi-ollama-cloud-'
LAUNCHER_MARKERS = ('cloud.py launch', '/local/cloud/pi-cloud-', '/local/pi-cloud')
WORKER_MARKER = '/packages/coding-agent/dist/bundle/cli.js'
GENERIC_PI = re.compile(r'/local/pi(?:\s|$)')


class PsError(Exception):
    pass


def run_ps(arguments):
    result = subprocess.run([PS, *arguments], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PsError(result.stderr.strip() or 'ps failed')
    return result.stdout


def processes():
    table = run_ps(['-axo', 'pid=,ppid=,lstart=,command='])
    rows = []
    for line in table.splitlines():
        match = re.match(r'\s*(\d+)\s+(\d+)\s+'
                         r'(\w{3}\s+\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4})\s+(.*)$', line)
        if match:
            rows.append({'pid': int(match.group(1)), 'ppid': int(match.group(2)),
                         'started': re.sub(r'\s+', ' ', match.group(3)).strip(),
                         'command': match.group(4)})
    return rows


def process_environment(pid):
    """Extract only the few launcher markers; the raw environment is never printed or stored."""
    try:
        line = run_ps(['-x', '-E', '-ww', '-p', str(pid)])
    except PsError:
        return {}
    markers = {}
    for name in ('PI_CODING_AGENT_DIR', 'PI_PROVIDER', 'PI_SESSION_FILE', 'TMPDIR', 'PWD'):
        match = re.search(r'(?:^|\s)' + name + r'=(\S+)', line)
        if match:
            markers[name] = match.group(1)
    return markers


def is_launcher(row):
    return any(marker in row['command'] for marker in LAUNCHER_MARKERS)


def is_candidate(row):
    command = row['command']
    return (is_launcher(row) or WORKER_MARKER in command or bool(GENERIC_PI.search(command))
            or command.strip() == 'pi')


def classify(row, environment):
    if is_launcher(row):
        return 'launcher'
    agent = environment.get('PI_CODING_AGENT_DIR', '')
    if os.path.basename(agent).startswith(AGENT_PREFIX) or environment.get('PI_PROVIDER') == PROVIDER:
        return 'worker'
    return None


def redact(command):
    # Never echo credentials or bearer values copied into a command line.
    command = re.sub(r'(sk-|Bearer\s+)\S+', r'\1[REDACTED]', command)
    return command if len(command) <= 160 else command[:157] + '...'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--json', action='store_true', help='machine-readable output')
    options = parser.parse_args(argv)
    try:
        rows = processes()
    except (PsError, OSError) as error:
        print('UNKNOWN: could not read process table: ' + str(error), file=sys.stderr)
        return 2
    skip = {os.getpid(), os.getppid()}
    launchers = {row['pid']: row for row in rows if is_launcher(row)}
    active = []
    for row in rows:
        if row['pid'] in skip or not is_candidate(row):
            continue
        environment = process_environment(row['pid'])
        kind = classify(row, environment)
        if kind is None and row['ppid'] in launchers:
            # Pi sets its process title to `pi`, which also hides the environment that ps would
            # show; the launcher parent is the reliable marker for a cloud worker child.
            kind = 'worker'
        if kind is None:
            continue
        active.append({'pid': row['pid'], 'ppid': row['ppid'], 'started': row['started'],
                       'kind': kind,
                       'agentDir': environment.get('PI_CODING_AGENT_DIR'),
                       'sessionFile': environment.get('PI_SESSION_FILE'),
                       'command': redact(row['command'])})
    if options.json:
        print(json.dumps({'active': len(active), 'processes': active}, indent=2))
    elif not active:
        print('IDLE: no local Pi / Ollama Cloud worker process is running.')
    else:
        print(f'ACTIVE: {len(active)} local Pi / Ollama Cloud process(es)')
        print(f'{"PID":8} {"PPID":8} {"STARTED":26} {"KIND":9} AGENT DIR')
        for entry in active:
            agent = entry['agentDir'] or '(not exposed by ps; launcher-owned temp dir)'
            print(f'{entry["pid"]:<8} {entry["ppid"]:<8} {entry["started"]:26} '
                  f'{entry["kind"]:9} {agent}')
            if entry['sessionFile']:
                print(f'{"":18} session: {entry["sessionFile"]}')
        print('Read-only: nothing was signalled, restarted or opened.')
    return 0 if not active else 1


if __name__ == '__main__':
    sys.exit(main())
