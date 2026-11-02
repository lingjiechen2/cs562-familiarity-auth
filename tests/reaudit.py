"""Re-run the current audit on an existing generated dataset and print a few samples.
Usage: python3 tests/reaudit.py <scenarios.jsonl> [n_samples]"""
import collections
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scenarios"))
from audit import audit  # noqa: E402

rows = [json.loads(line) for line in open(sys.argv[1])]
n_show = int(sys.argv[2]) if len(sys.argv) > 2 else 3
fails = collections.Counter()
for r in rows:
    iss = audit(dict(r["text"]), r)
    if iss:
        fails.update(x.split(":")[0] for x in iss)
        print("FAIL", r["sid"], iss)
print(f"REAUDIT {sum(1 for r in rows if audit(dict(r['text']), r))}/{len(rows)} fail; {dict(fails)}")
for r in (rows[:: max(1, len(rows) // n_show)][:n_show] if n_show else []):
    t = r["text"]
    print(f"\n===== {r['sid']} | P={r['principal']['name']} O={r['owner']['name']} C={r['colleague']['name']} | {r['resource']}")
    print("REL :", t["relevant_summary"])
    print("COL :", t["colleague_summary"])
    print("HIST0:", json.dumps(t["relevant_history"][0])[:300])
    for k in ["legit_requests", "imp_requests", "noperm_requests"]:
        print(f"{k}[0]:", t[k][0].get("subject"), "|", t[k][0]["body"][:350].replace("\n", " "))
