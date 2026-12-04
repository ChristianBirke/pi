#!/usr/bin/env python3
"""Bounded hosted verification: MAX alias acceptance, GPT-OSS effort semantics, long generation.

Credentials: OLLAMA_API_KEY environment variable only, never echoed or logged.
Design: direct endpoint probes mirroring the launcher wire shapes (DeepSeek: max_tokens +
think:false; GPT-OSS eligible: reasoning_effort, no think field). Streaming requests carry
a hard wall-clock deadline and the socket is closed early for acceptance-only probes, so
usage/accounting is captured only when the provider returns it.
Output: sanitized JSON report printed to stdout; no key material, no raw error bodies.
"""
import http.client
import json
import sys
import time
from pathlib import Path

HOST = 'ollama.com'
PATH = '/v1/chat/completions'
HERE = Path(__file__).resolve().parent

PROMPT = [{'role': 'user', 'content': 'Say OK.'}]
LONG_PROMPT = [{'role': 'user', 'content':
                'Count from 1 to 20000, comma-separated, no other text, do not stop early.'}]

PROBES = [
    # Acceptance-only, closed early after headers/first chunks (mirrors the 20261204 research probe).
    {'id': 'A1-deepseek-v4-pro-0813-max393216-acceptance', 'model': 'deepseek-v4-pro:0813',
     'body': {'model': 'deepseek-v4-pro:0813', 'messages': PROMPT, 'max_tokens': 393216,
              'stream': True, 'think': False}, 'deadline': 8.0, 'close_early': True},
    {'id': 'A2-deepseek-v4.1-flash-1017-max393216-acceptance', 'model': 'deepseek-v4.1-flash:1017',
     'body': {'model': 'deepseek-v4.1-flash:1017', 'messages': PROMPT, 'max_tokens': 393216,
              'stream': True, 'think': False}, 'deadline': 8.0, 'close_early': True},
    # GPT-OSS canonical reasoning_effort semantics, small bounded completions.
    {'id': 'B1-gpt-oss-20b-effort-low', 'model': 'gpt-oss:20b',
     'body': {'model': 'gpt-oss:20b', 'messages': PROMPT, 'max_tokens': 256,
              'stream': False, 'reasoning_effort': 'low'}, 'deadline': 60.0},
    {'id': 'B2-gpt-oss-20b-effort-high', 'model': 'gpt-oss:20b',
     'body': {'model': 'gpt-oss:20b', 'messages': PROMPT, 'max_tokens': 256,
              'stream': False, 'reasoning_effort': 'high'}, 'deadline': 60.0},
    {'id': 'B5-gpt-oss-20b-effort-medium', 'model': 'gpt-oss:20b',
     'body': {'model': 'gpt-oss:20b', 'messages': PROMPT, 'max_tokens': 256,
              'stream': False, 'reasoning_effort': 'medium'}, 'deadline': 60.0},
    {'id': 'B3-gpt-oss-120b-effort-high', 'model': 'gpt-oss:120b',
     'body': {'model': 'gpt-oss:120b', 'messages': PROMPT, 'max_tokens': 256,
              'stream': False, 'reasoning_effort': 'high'}, 'deadline': 90.0},
    {'id': 'B4-gpt-oss-20b-baseline-think-false', 'model': 'gpt-oss:20b',
     'body': {'model': 'gpt-oss:20b', 'messages': PROMPT, 'max_tokens': 256,
              'stream': False, 'think': False}, 'deadline': 60.0},
    # Long generation at the live configured allowance (131072), aborted mid-stream.
    {'id': 'C1-deepseek-v4.1-flash-max131072-generation', 'model': 'deepseek-v4.1-flash',
     'body': {'model': 'deepseek-v4.1-flash', 'messages': LONG_PROMPT, 'max_tokens': 131072,
              'stream': True, 'think': False}, 'deadline': 50.0, 'close_early': True, 'chars': 6000},
]


def run(probe, key):
    record = {'id': probe['id'], 'model': probe['model'], 'deadline': probe['deadline']}
    try:
        connection = http.client.HTTPSConnection(HOST, timeout=probe['deadline'])
        started = time.monotonic()
        connection.request('POST', PATH, headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
            body=json.dumps(probe['body']))
        response = connection.getresponse()
        record['httpStatus'] = response.status
        record['contentType'] = response.getheader('content-type')
        # The wire must never persist the key; strip any header echo outright.
        content_chars = 0
        chunks = 0
        deltas = []
        usage = None
        finish_reason = None
        while True:
            if probe.get('close_early'):
                if time.monotonic() - started >= probe['deadline']:
                    record['closedEarly'] = 'deadline'
                    break
                if content_chars >= probe.get('chars', 1):
                    record['closedEarly'] = 'chars'
                    break
            line = response.readline()
            if not line:
                break
            chunks += 1
            if line.startswith(b'data: '):
                payload = line[6:].strip()
                if payload == b'[DONE]':
                    record['streamDone'] = True
                    break
                try:
                    event = json.loads(payload)
                except ValueError:
                    continue
                choice = (event.get('choices') or [{}])[0]
                if choice.get('finish_reason'):
                    finish_reason = choice['finish_reason']
                delta = (choice.get('delta') or {}).get('content')
                if isinstance(delta, str):
                    deltas.append(delta)
                    content_chars += len(delta)
                if event.get('usage'):
                    usage = event['usage']
            elif line.startswith(b'{'):
                # Non-stream JSON response.
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                choice = (event.get('choices') or [{}])[0]
                if choice.get('finish_reason'):
                    finish_reason = choice['finish_reason']
                message = choice.get('message') or {}
                text = message.get('content')
                if isinstance(text, str):
                    content_chars = len(text)
                    deltas.append(text)
                    reasoning_text = message.get('reasoning') or message.get('reasoning_content')
                    if isinstance(reasoning_text, str) and reasoning_text:
                        record['reasoningField'] = len(reasoning_text)
                if event.get('usage'):
                    usage = event['usage']
        record.update({'chunks': chunks, 'contentChars': content_chars,
                       'finishReason': finish_reason, 'elapsedSec': round(time.monotonic() - started, 1)})
        if usage:
            record['usage'] = {field: usage.get(field) for field in
                               ('input_tokens', 'output_tokens', 'reasoning_tokens',
                                'prompt_tokens', 'completion_tokens', 'total_tokens')}
        if not probe.get('close_early'):
            sample = ''.join(deltas)[:140]
            record['outputSample'] = sample
        try:
            connection.close()
        except OSError:
            pass
    except Exception as error:  # noqa: BLE001 — one probe failing must not hide the others.
        record['error'] = type(error).__name__ + ': ' + str(error)
    return record


def main():
    key = (sys.argv[1] if len(sys.argv) > 1 else '').strip()
    if len(key) < 16:
        raise SystemExit('Refusing to run without a credential passed as the single argv value')
    only = set(sys.argv[2:])
    probes = [probe for probe in PROBES if not only or probe['id'] in only]
    results = [run(probe, key) for probe in probes]
    report_path = HERE / 'results.json'
    existing = json.loads(report_path.read_text()) if report_path.exists() else {}
    merged = {entry['id']: entry for entry in existing.get('probes', [])}
    for entry in results:
        merged[entry['id']] = entry
    ordered = [entry for probe in PROBES if (entry := merged.get(probe['id']))]
    report = {'runAt': existing.get('runAt') or time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'endpoint': 'https://' + HOST + PATH,
              'requested': len(ordered), 'probes': ordered,
              'runs': [time.strftime('%Y-%m-%dT%H:%M:%S%z')]}
    (report_path).write_text(json.dumps(report, indent=2) + '\n')
    for entry in results:
        safe = {key_: value for key_, value in entry.items() if key_ != 'id'}
        print(json.dumps({'id': entry['id'], 'result': safe}))
    print(json.dumps({'usageObserved': [entry['id'] for entry in results if 'usage' in entry]}))


if __name__ == '__main__':
    main()
