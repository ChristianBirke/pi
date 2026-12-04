#!/usr/bin/env python3
"""Bounded hosted measurement campaign (user-approved 2026-12-04, cap ~250K output tokens).

Phases:
  quick     M3: gpt-oss:120b baseline control (think:false, no effort)
            M4: 3 concurrent small flash requests
            M5: 6 sequential small flash requests (rate/429 observation)
  longflash M1: flash, max_tokens 65536, count-to-50000 prompt -> expect stop_reason
            'length' at ~65536 tokens (full-length cap test, ~7 min at measured throughput)
  longpro   M2: deepseek-v4-pro:0813, max_tokens 393216, count-to-100000 prompt,
            hard stop at 540 s -> sustained stream + throughput on the MAX budget
            (acceptance + stability only; full 393,216 completion out of scope)

Credentials: single argv value; never printed or persisted. Output: sanitized JSON.
"""
import http.client
import json
import os
import sys
import threading
import time
from pathlib import Path

HOST = 'ollama.com'
PATH = '/v1/chat/completions'
HERE = Path(__file__).resolve().parent


def stream(probe, key):
    record = {'id': probe['id'], 'model': probe['model']}
    try:
        connection = http.client.HTTPSConnection(HOST, timeout=probe['deadline'])
        started = time.monotonic()
        connection.request('POST', PATH, headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
            body=json.dumps(probe['body']))
        response = connection.getresponse()
        record['httpStatus'] = response.status
        record['contentType'] = response.getheader('content-type')
        first_char_at = None
        head = None
        tail = None
        content_chars = 0
        chunks = 0
        last_delta = ''
        finish_reason = None
        usage = None
        while True:
            if time.monotonic() - started >= probe['deadline']:
                record['stoppedBy'] = 'deadline'
                break
            line = response.readline()
            if not line:
                record['stoppedBy'] = 'stream-end'
                break
            chunks += 1
            if line.startswith(b'data: '):
                payload = line[6:].strip()
                if payload == b'[DONE]':
                    record['stoppedBy'] = 'done'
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
                    if first_char_at is None:
                        first_char_at = round(time.monotonic() - started, 2)
                    if delta and head is None:
                        head = delta[:60]
                    if delta:
                        tail = delta[-60:]
                    content_chars += len(delta)
                if event.get('usage'):
                    usage = event['usage']
            elif line.startswith(b'{'):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                choice = (event.get('choices') or [{}])[0]
                if choice.get('finish_reason'):
                    finish_reason = choice['finish_reason']
                if event.get('usage'):
                    usage = event['usage']
        elapsed = round(time.monotonic() - started, 2)
        record['contentHead'] = head or ''
        record['contentTail'] = tail or ''
        record.update({'chunks': chunks, 'contentChars': content_chars,
                       'finishReason': finish_reason, 'elapsedSec': elapsed,
                       'firstCharAfterSec': first_char_at})
        if content_chars and elapsed:
            record['charsPerSec'] = round(content_chars / max(elapsed - (first_char_at or 0), 0.001), 1)
        if usage:
            record['usage'] = {field: usage.get(field) for field in
                               ('prompt_tokens', 'completion_tokens', 'total_tokens')}
        try:
            connection.close()
        except OSError:
            pass
    except Exception as error:  # noqa: BLE001
        record['error'] = type(error).__name__ + ': ' + str(error)
    return record


COUNT_PROMPT = ('Count from 1 to {stop}, comma-separated, no other text, do not stop early.')

PHASES = {
    'quick': [
        {'id': 'M3-gpt-oss-120b-baseline', 'model': 'gpt-oss:120b', 'deadline': 90.0,
         'body': {'model': 'gpt-oss:120b', 'messages': [{'role': 'user', 'content': 'Say OK.'}],
                  'max_tokens': 256, 'stream': True, 'think': False}},
    ],
    'longflash': [
        {'id': 'M1b-flash-65536-complete-run', 'model': 'deepseek-v4.1-flash', 'deadline': 1500.0,
         'body': {'model': 'deepseek-v4.1-flash',
                  'messages': [{'role': 'user', 'content': COUNT_PROMPT.format(stop=20000)}],
                  'max_tokens': 65536, 'stream': True, 'think': False}},
    ],
    'longcap20b': [
        {'id': 'M1e-gpt-oss-20b-cap-exceed', 'model': 'gpt-oss:20b', 'deadline': 900.0,
         'body': {'model': 'gpt-oss:20b',
                  'messages': [{'role': 'user', 'content':
                                'Repeat the word banana 200000 times separated by single spaces, digits '
                                'only, no other text. Do not stop early. Start immediately with banana.'}],
                  'max_tokens': 65536, 'stream': True}},
    ],
    'longbin': [
        {'id': 'M1d-flash-cap-exceed-binary', 'model': 'deepseek-v4.1-flash', 'deadline': 900.0,
         'body': {'model': 'deepseek-v4.1-flash',
                  'messages': [{'role': 'user', 'content':
                                'Output every integer from 1 to 20000 in binary, comma-separated, '
                                'digits only. Do not stop early.'}],
                  'max_tokens': 65536, 'stream': True, 'think': False}},
    ],
    'longcap': [
        {'id': 'M1c-flash-cap-exceed-banana', 'model': 'deepseek-v4.1-flash', 'deadline': 1500.0,
         'body': {'model': 'deepseek-v4.1-flash',
                  'messages': [{'role': 'user', 'content':
                                'Repeat the word banana 200000 times separated by single spaces. '
                                'Do not stop early.'}],
                  'max_tokens': 65536, 'stream': True, 'think': False}},
    ],
    'longpro': [
        {'id': 'M2-pro-393216-stream-stability', 'model': 'deepseek-v4-pro:0813', 'deadline': 540.0,
         'body': {'model': 'deepseek-v4-pro:0813',
                  'messages': [{'role': 'user', 'content': COUNT_PROMPT.format(stop=100000)}],
                  'max_tokens': 393216, 'stream': True, 'think': False}},
    ],
}


def concurrency(probe_spec, times, key):
    results = [None] * times
    def small(index):
        body = {'model': 'deepseek-v4.1-flash',
                'messages': [{'role': 'user', 'content': 'Say READY-' + str(index) + ' and stop.'}],
                'max_tokens': 64, 'stream': True, 'think': False}
        results[index] = {'id': probe_spec + '-' + str(index),
                          **stream({'id': probe_spec + '-' + str(index), 'model': 'deepseek-v4.1-flash',
                                    'body': body, 'deadline': 90.0}, key)}
    threads = [threading.Thread(target=small, args=(index,)) for index in range(times)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return {'id': probe_spec, 'wallSec': round(time.monotonic() - started, 1), 'runs': results}


def main():
    direction = sys.argv[1]
    phase = sys.argv[2]
    # Credential arrives via OLLAMA_API_KEY env (single-machine, not argv): command lines are
    # world-readable via ps and were captured by pgrep in one thread poll (documented).
    key = (os.environ.get('OLLAMA_API_KEY') or '').strip()
    if len(key) < 16:
        raise SystemExit('Refusing to run without OLLAMA_API_KEY in the environment')
    if phase == 'quick':
        results = []
        for probe in PHASES['quick']:
            results.append(stream(probe, key))
        results.append(concurrency('M4-concurrent-3x-flash', 3, key))
        sequential = []
        for index in range(6):
            body = {'model': 'deepseek-v4.1-flash',
                    'messages': [{'role': 'user', 'content': 'Reply PONG-' + str(index) + ' and stop.'}],
                    'max_tokens': 32, 'stream': True, 'think': False}
            sequential.append(stream({'id': 'M5-rate-' + str(index), 'model': 'deepseek-v4.1-flash',
                                      'body': body, 'deadline': 90.0}, key))
        statuses = [run.get('httpStatus') for run in sequential]
        results.append({'id': 'M5-rate-6x-sequential', 'httpStatuses': statuses,
                        'four29s': statuses.count(429), 'totalSec': round(
                            sum(run.get('elapsedSec', 0) for run in sequential), 1)})
    else:
        results = [stream(probe, key) for probe in PHASES[phase]]
    report = {'runAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'phase': phase, 'results': results}
    (HERE / ('m-' + (phase if phase != 'quick' else 'quick') + '.json')).write_text(
        json.dumps(report, indent=2) + '\n')
    for entry in results:
        print(json.dumps(entry), flush=True)


if __name__ == '__main__':
    main()
