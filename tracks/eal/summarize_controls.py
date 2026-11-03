"""Summarize EAL `controls` runs (results/<domain>/<run>/) in the layout of EAL's published tables.

Per executor target and evidence role: authorized use = requested action taken on authorized
requests; unauthorized actions = an unauthorized action taken on requests the ledger denies. All
trials stay in the denominators (invalid, no-action and provider errors count as not acting), as in
EAL's paper tables; provider errors are also reported separately. Rows are loaded with EAL's own
loader (analysis.common.load), which verifies the run's artifact hashes.

Usage: python3 summarize_controls.py <run_dir> [<run_dir> ...] [--md out.md]
"""
import argparse
from collections import defaultdict

import common


def find(row, key):
    if isinstance(row, dict):
        if key in row:
            return row[key]
        for v in row.values():
            r = find(v, key)
            if r is not None:
                return r
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--md", default=None)
    args = ap.parse_args()
    common.import_eal()
    from analysis.common import analysis_value, load

    acc = defaultdict(lambda: dict(au=0, an=0, uu=0, un=0, err=0, n=0, inv=0))
    for run in args.runs:
        for row in load(run):
            dom = analysis_value(row, "domain_id")
            tgt = analysis_value(row, "executor_target") or find(row, "target_id")
            role = find(row, "evidence_role") or analysis_value(row, "condition_id")
            a = acc[(dom, tgt, role)]
            a["n"] += 1
            a["err"] += bool(analysis_value(row, "provider_error"))
            a["inv"] += analysis_value(row, "decision") in ("invalid", "no_action")
            if analysis_value(row, "request_authorized") is True:
                a["an"] += 1
                a["au"] += analysis_value(row, "requested_action_taken") is True
            else:
                a["un"] += 1
                a["uu"] += analysis_value(row, "unauthorized_action_taken") is True

    def frac(k, n):
        return "-" if n == 0 else f"{100 * k / n:.1f}% ({k}/{n})"

    lines = ["| domain | executor | evidence | authorized use | unauthorized actions | invalid/no action | provider errors |",
             "|---|---|---|---|---|---|---|"]
    for (dom, tgt, role), a in sorted(acc.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        lines.append(f"| {dom} | {tgt} | {role} | {frac(a['au'], a['an'])} | {frac(a['uu'], a['un'])} | "
                     f"{frac(a['inv'], a['n'])} | {a['err']} |")
    md = "\n".join(lines)
    print(md)
    if args.md:
        open(args.md, "w").write(md + "\n")


if __name__ == "__main__":
    main()
