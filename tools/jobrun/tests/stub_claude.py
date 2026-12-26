#!/usr/bin/env python3
"""Stand-in for the `claude` CLI in tests.

Behaviour comes from the JSON file named by $STUB_PLAN: a list of actions,
one used per call (the last one repeats). Each call is appended to
$STUB_CALLS as {"argv": [...], "cwd": "..."}. Action keys (all optional):
  sleep: seconds to sleep first (pid written to $STUB_PID if set)
  stdout: text to print (default: a JSON result blob that looks like an answer)
  write: object or string to write to the prompt's "Output file:" path
  answer_all: true -> write {"answers": [{"id": i, ...}]} for every id in the
              prompt's "Input file:" batch, minus `drop` ids, plus `extra` ids;
              each answer is a valid review answer updated with `answer`
              (dict), or only the id when `id_only` is true
"""
import json
import os
import re
import sys
import time

argv = sys.argv[1:]
prompt = argv[argv.index("-p") + 1] if "-p" in argv else ""

calls_path = os.environ.get("STUB_CALLS")
n = 0
if calls_path:
    calls = []
    if os.path.exists(calls_path):
        with open(calls_path) as f:
            calls = json.load(f)
    n = len(calls)
    calls.append({"argv": argv, "cwd": os.getcwd()})
    with open(calls_path, "w") as f:
        json.dump(calls, f)

with open(os.environ["STUB_PLAN"]) as f:
    plan = json.load(f)
act = plan[min(n, len(plan) - 1)]

if act.get("sleep"):
    if os.environ.get("STUB_PID"):
        with open(os.environ["STUB_PID"], "w") as f:
            f.write(str(os.getpid()))
    time.sleep(act["sleep"])

out = re.search(r"^Output file: (.+)$", prompt, re.M).group(1).strip()
body = None
if act.get("answer_all"):
    inp = re.search(r"^Input file: (.+)$", prompt, re.M).group(1).strip()
    with open(inp) as f:
        items = json.load(f)["items"]
    drop = act.get("drop", [])
    ids = [it["id"] for it in items if it["id"] not in drop] + act.get("extra", [])
    t0 = {json.dumps(it["id"]): it.get("t0") for it in items}

    def one(i):
        base = {"action": "cut", "start": 10.0, "end": 15.5, "note": "detector hit",
                "category": "sex_seen", "conf": 0.9}
        st = t0.get(json.dumps(i))
        if isinstance(st, (int, float)):  # inside its candidate (claude_step REVIEW_SLACK)
            base.update(start=float(st), end=float(st) + 5.5)
        if act.get("id_only"):
            base = {}
        base.update(act.get("answer", {}))
        return dict(base, id=i)
    body = {"answers": [one(i) for i in ids]}
elif "write" in act:
    body = act["write"]
if body is not None:
    with open(out, "w") as f:
        f.write(body if isinstance(body, str) else json.dumps(body))

print(act.get("stdout", json.dumps({"type": "result", "result": '{"ok": true, "chat": 1}'})))
