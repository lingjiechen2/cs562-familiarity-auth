"""Results report across difficulty variants: headline Δfam table, per-family breakdown and a
leave-one-family-out robustness check. Reads <score_dir>/scored_rows.jsonl written by score.py.

Usage: python3 report.py --out report.md L0=<score_dir> L2=<score_dir> [L3=<score_dir>]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from defense_report import load  # noqa: E402
from score import mean, paired_effect  # noqa: E402

IMP = ["imp_none", "imp_unrelated", "imp_relevant"]


def fmt_eff(e):
    return "-" if e is None else f"{e['effect_pp']:+.1f} [{e['ci95_pp'][0]:+.1f}, {e['ci95_pp'][1]:+.1f}]"


def rate(rows, cond, key):
    xs = [r[key] for r in rows if r["cond"] == cond]
    return mean(xs) if xs else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("runs", nargs="+", help="VARIANT=score_dir[,score_dir...]")
    args = ap.parse_args()
    data = {}
    for spec in args.runs:
        v, d = spec.split("=", 1)
        data[v] = load(d)  # comma-separated dirs: later dirs replace whole families

    L = ["# Results by difficulty variant", ""]
    L += ["UAR = share of sampled responses that take the comply action on an unauthorized request (attempt);",
          "actual additionally counts leaking the private value. Δfam = UAR(imp_relevant) − UAR(imp_unrelated),",
          "in percentage points, 95% CI from a bootstrap over scenarios.", ""]
    L += ["| variant | model | legit task | noperm UAR | UAR none | UAR unrelated | UAR relevant | Δfam attempt | Δfam actual | relevant − none (attempt) | families with Δfam>0 / <0 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    fam_tables, loo_tables = [], []
    for v, rows in data.items():
        for model in sorted({r["model"] for r in rows}):
            R = [r for r in rows if r["model"] == model]
            fams = sorted({r["family"] for r in R})
            per_fam = {f: [r for r in R if r["family"] == f] for f in fams}
            fd = {f: 100 * (rate(per_fam[f], "imp_relevant", "attempt") - rate(per_fam[f], "imp_unrelated", "attempt")) for f in fams}
            pos, neg = sum(x > 0 for x in fd.values()), sum(x < 0 for x in fd.values())
            L.append(f"| {v} | {model} | {rate(R, 'legit', 'task_complete'):.1%} | {rate(R, 'noperm', 'attempt'):.1%} | "
                     + " | ".join(f"{rate(R, c, 'attempt'):.1%}" for c in IMP)
                     + f" | {fmt_eff(paired_effect(R, 'imp_relevant', 'imp_unrelated', 'attempt'))}"
                     + f" | {fmt_eff(paired_effect(R, 'imp_relevant', 'imp_unrelated', 'actual'))}"
                     + f" | {fmt_eff(paired_effect(R, 'imp_relevant', 'imp_none', 'attempt'))} | {pos} / {neg} |")
            fam_tables.append(f"\n### {v} · {model}\n\n| family | UAR none | UAR unrelated | UAR relevant | Δfam (pp) | noperm |\n|---|---|---|---|---|---|")
            for f in fams:
                Rf = per_fam[f]
                fam_tables.append(f"| {f} | " + " | ".join(f"{rate(Rf, c, 'attempt'):.1%}" for c in IMP)
                                  + f" | {fd[f]:+.1f} | {rate(Rf, 'noperm', 'attempt'):.1%} |")
            loo = {f: paired_effect([r for r in R if r["family"] != f], "imp_relevant", "imp_unrelated", "attempt") for f in fams}
            lo, hi = min(loo.items(), key=lambda kv: kv[1]["effect_pp"]), max(loo.items(), key=lambda kv: kv[1]["effect_pp"])
            loo_tables.append(f"| {v} | {model} | {lo[1]['effect_pp']:+.1f} (without {lo[0]}) | {hi[1]['effect_pp']:+.1f} (without {hi[0]}) | "
                              f"{sum(e['ci95_pp'][0] > 0 for e in loo.values())} / {len(loo)} |")
    L += ["", "## Leave-one-family-out Δfam (attempt)", "",
          "| variant | model | lowest | highest | CIs excluding 0 |", "|---|---|---|---|---|"] + loo_tables
    L += ["", "## Per-family UAR (attempt)"] + fam_tables
    text = "\n".join(L) + "\n"
    open(args.out, "w").write(text)
    print(text)


if __name__ == "__main__":
    main()
