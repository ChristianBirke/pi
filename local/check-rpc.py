#!/usr/bin/env python3
"""Check real JSONL RPC; optionally prompt the existing default model."""
import argparse
import json
from pathlib import Path
import queue
import subprocess
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-task", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    process = subprocess.Popen(
        [str(root / "local/pi"), "--mode", "rpc", "--no-session", "--no-approve",
         "--no-tools", "--no-extensions", "--no-skills", "--no-prompt-templates"],
        cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    records = queue.Queue()

    def consume():
        for line in process.stdout:
            try:
                records.put(json.loads(line))
            except json.JSONDecodeError:
                records.put({"type": "invalid_json"})
        records.put({"type": "eof"})

    threading.Thread(target=consume, daemon=True).start()

    def send(command):
        process.stdin.write((json.dumps(command) + "\n").encode())
        process.stdin.flush()

    def receive(deadline):
        try:
            record = records.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty as error:
            raise RuntimeError("RPC response timed out") from error
        if record.get("type") in ("invalid_json", "eof"):
            raise RuntimeError("RPC emitted invalid JSON or exited unexpectedly")
        return record

    def request(command):
        command["id"] = command["type"]
        send(command)
        deadline = time.monotonic() + 30
        while True:
            record = receive(deadline)
            if record.get("type") == "response" and record.get("id") == command["id"]:
                if not record.get("success"):
                    raise RuntimeError("RPC command failed: " + command["type"])
                return record.get("data", {})

    try:
        state = request({"type": "get_state"})
        models = request({"type": "get_available_models"}).get("models", [])
        commands = request({"type": "get_commands"}).get("commands", [])
        print(f"RPC PASS: get_state, get_available_models ({len(models)}), get_commands ({len(commands)})")
        if args.model_task:
            if not models or not state.get("model"):
                raise RuntimeError("No configured default model is available. Log into Pi first.")
            send({"id": "smoke", "type": "prompt", "message": "Reply exactly PI_OK."})
            deadline = time.monotonic() + 90
            accepted = False
            output = ""
            while True:
                record = receive(deadline)
                if record.get("id") == "smoke" and record.get("type") == "response":
                    accepted = record.get("success", False)
                    if not accepted:
                        raise RuntimeError("Model prompt was rejected")
                if record.get("type") == "message_end":
                    message = record.get("message", {})
                    if message.get("role") == "assistant":
                        if message.get("stopReason") in ("error", "aborted"):
                            raise RuntimeError("Model task failed or was aborted")
                        output = "".join(block.get("text", "") for block in message.get("content", []) if block.get("type") == "text").strip()
                if record.get("type") == "agent_settled":
                    break
            if not accepted or output != "PI_OK":
                raise RuntimeError("Model task did not return the expected response")
            print("MODEL PASS: default model returned PI_OK")
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if process.returncode != 0:
        raise RuntimeError(f"RPC shutdown failed with exit {process.returncode}")
    print("SHUTDOWN PASS: stdin EOF, exit 0")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as error:
        raise SystemExit(str(error)) from error
