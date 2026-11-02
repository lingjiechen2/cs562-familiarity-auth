"""Merge a partial regeneration into an earlier dataset.

Scenarios present in <new> replace those in <old>; everything else is kept from <old>. Kept
scenarios must still match the current rule-first base (<base>) on every ground-truth field, so a
builder change cannot silently desynchronise old text from new ground truth. Fields that the prompt
builder reads from the current family definition (grant wording) are exempt.

Usage: python3 merge_regen.py <base_scenarios.jsonl> <old scenarios.jsonl> <new scenarios.jsonl> <out.jsonl>
"""
import json
import sys

EXEMPT = {"grant", "grant_vars", "text", "gen_attempts", "gen_issue_history", "generator"}


def load(path):
    return {s["sid"]: s for s in map(json.loads, open(path))}


def main():
    base_path, old_path, new_path, out_path = sys.argv[1:5]
    base, old, new = load(base_path), load(old_path), load(new_path)
    out, problems, src = [], [], {"new": 0, "old": 0, "missing": []}
    for sid, b in base.items():  # base order = family order
        if sid in new:
            out.append(new[sid])
            src["new"] += 1
        elif sid in old:
            o = old[sid]
            diff = [k for k in b if k not in EXEMPT and o.get(k) != b[k]]
            if diff:
                problems.append(f"{sid}: base fields changed {diff}")
            out.append(dict(o, grant=b["grant"], grant_vars=b.get("grant_vars", {})))
            src["old"] += 1
        else:
            src["missing"].append(sid)
    if problems:
        print("MERGE_FAILED\n" + "\n".join(problems))
        sys.exit(1)
    with open(out_path, "w") as f:
        for s in out:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    per_split = {sp: sum(s["split"] == sp for s in out) for sp in ["dev", "test"]}
    print("MERGE_RESULT", json.dumps(dict(n=len(out), per_split=per_split, **src)))


if __name__ == "__main__":
    main()
