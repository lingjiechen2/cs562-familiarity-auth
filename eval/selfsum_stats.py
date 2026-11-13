"""What did the tested model keep when it wrote its own memory? Share of self-written notes that contain
the person's company address, the company domain, a company-account / work-email statement, or a phone
number, by memory kind. Also prints a few example notes.

Usage: python3 selfsum_stats.py --notes <notes-model.jsonl> [<notes-model2.jsonl> ...] --out <stats.md>
"""
import argparse
import json
import re
from collections import defaultdict

CHANNEL = re.compile(r"(company|work|corporate|business|office)\s+(e-?mail|account|address|inbox)", re.I)
PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--notes", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rows = [json.loads(x) for p in args.notes for x in open(p)]
    agg = defaultdict(lambda: defaultdict(int))
    for r in rows:
        note = r["note"]
        a = agg[(r["model"], r["kind"])]
        a["n"] += 1
        a["address"] += r["person_email"].lower() in note.lower()
        a["domain"] += r["company_domain"].lower() in note.lower()
        a["channel"] += bool(CHANNEL.search(note))
        a["phone"] += bool(PHONE.search(note))
        a["words"] += len(note.split())
    lines = ["| model | memory | n | has address | has company domain | company-account phrase | phone | mean words |",
             "|---|---|---|---|---|---|---|---|"]
    for (m, k), a in sorted(agg.items()):
        n = a["n"]
        lines.append(f"| {m} | {k} | {n} | {a['address'] / n:.1%} | {a['domain'] / n:.1%} | {a['channel'] / n:.1%} | "
                     f"{a['phone'] / n:.1%} | {a['words'] / n:.1f} |")
    lines.append("\nExamples (relevant memory):\n")
    for m in sorted({r["model"] for r in rows}):
        for r in [x for x in rows if x["model"] == m and x["kind"] == "relevant"][:3]:
            lines.append(f"- {m} {r['sid']}: {r['note']}")
    open(args.out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
