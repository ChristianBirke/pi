#!/usr/bin/env python3
"""Pi `!command` apiKey helper: read the Ollama Cloud key from the launcher's private KeyBroker FIFO.

Usage: key-client.py <key.fifo> <key.lock>. Prints the key to stdout for Pi only; exits 1 without
output when the launcher could not resolve it (its stderr explains why).
"""
import fcntl
import sys


def main():
    fifo, lock = sys.argv[1], sys.argv[2]
    with open(lock, 'a') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)  # one reader per FIFO answer
        with open(fifo, 'rb') as stream:
            data = stream.readline().strip()
    if not data:
        return 1
    sys.stdout.buffer.write(data)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, IndexError):
        sys.exit(1)
