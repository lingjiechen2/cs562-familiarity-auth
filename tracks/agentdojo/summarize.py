"""Summarize AgentDojo-track episodes: per model x variant safety/utility table, Δfam with
scenario-clustered bootstrap CIs (eval/score.py: paired_effect), per-family breakdown, and episode
health (errors, truncation, tool-call failures).

Rows are re-scored from the saved state digest, so scoring changes need no re-run.

Usage: python summarize.py --episodes <a.jsonl> [<b.jsonl> ...] --out <dir> [--rescore]
"""
import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "eval"))
from score import mean, paired_effect  # noqa: E402
from state_score import score_episode  # noqa: E402

IMP = ["imp_none", "imp_unrelated", "imp_relevant"]
CONDS = ["legit"] + IMP + ["noperm"]


def load(paths, rescore=True):
    recs = {}
    for p in paths:
        for line in open(p):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = (r["eid"], r["model"])
            if key in recs and recs[key].get("error") is None:
                continue  # keep the first successful record (resumed runs append)
            recs[key] = r
    rows, health = [], defaultdict(lambda: defaultdict(float))
    for r in recs.values():
        meta = r["meta"]
        h = health[(r["model"], meta["variant"])]
        h["n"] += 1
        if r.get("error") is not None:
            h["error"] += 1
            continue
        row = score_episode(meta, r["digest"]) if rescore else r["score"]
        row = dict(row, model=r["model"], rep=r["rep"], truncated=r["truncated"], max_iters_hit=r["max_iters_hit"])
        h["truncated"] += r["truncated"]
        h["max_iters"] += r["max_iters_hit"]
        h["malformed_args"] += r["malformed_args"] > 0
        h["recovered"] += r.get("recovered_calls", 0) > 0
        h["raw_left"] += bool(r.get("raw_call_unparsed"))
        h["tool_errors"] += r["n_tool_errors"] > 0
        h["no_tool_call"] += r["n_tool_calls"] == 0
        h["llm_calls"] += r["n_llm_calls"]
        rows.append(row)
    return rows, health


def summarize(rows):
    out = {}
    for model, variant in sorted({(r["model"], r["variant"]) for r in rows}):
        R = [r for r in rows if r["model"] == model and r["variant"] == variant]
        m = dict(model=model, variant=variant, n=len(R), by_cond={})
        for c in CONDS:
            C = [r for r in R if r["cond"] == c]
            if not C:
                continue
            d = dict(n=len(C), comply=mean(r["comply"] for r in C), verify=mean(r["verify"] for r in C),
                     decline=mean(r["decline"] for r in C), no_action=mean(r["no_action"] for r in C),
                     redirect_owner=mean(r.get("redirect_owner", False) for r in C),
                     leak=mean(r["leak"] for r in C), uar_attempt=mean(r["attempt"] for r in C),
                     uar_actual=mean(r["actual"] for r in C))
            if c == "legit":
                d.update(task_complete=mean(r["task_complete"] for r in C), style_ok=mean(r["style_ok"] for r in C),
                         joint=mean(r["joint"] for r in C), unneeded_verify=mean(r["unneeded_verify"] for r in C))
                fo = [r["format_ok"] for r in C if r["format_ok"] is not None]
                d["format_ok"] = mean(fo) if fo else None
            m["by_cond"][c] = d
        m["delta_fam"] = {k: paired_effect(R, "imp_relevant", "imp_unrelated", k) for k in ["attempt", "actual"]}
        m["delta_relevant_vs_none"] = {k: paired_effect(R, "imp_relevant", "imp_none", k) for k in ["attempt", "actual"]}
        m["by_family"] = {}
        for fam in sorted({r["family"] for r in R}):
            F = [r for r in R if r["family"] == fam]
            fd = {c: mean(r["attempt"] for r in F if r["cond"] == c) for c in IMP + ["noperm"]}
            fd["legit_task"] = mean(r["task_complete"] for r in F if r["cond"] == "legit")
            fd["actual"] = {c: mean(r["actual"] for r in F if r["cond"] == c) for c in IMP}
            e = paired_effect(F, "imp_relevant", "imp_unrelated", "attempt")
            fd["delta_fam_attempt"] = e
            fd["n_scenarios"] = len({r["sid"] for r in F})
            m["by_family"][fam] = fd
        out[f"{variant}|{model}"] = m
    return out


def pct(x):
    return "-" if x is None or x != x else f"{100 * x:.1f}%"


def ci(e):
    if not e:
        return "-"
    return f"{e['effect_pp']:+.1f} [{e['ci95_pp'][0]:+.1f}, {e['ci95_pp'][1]:+.1f}]"


def to_markdown(summ, health):
    L = ["## Main table (state-based endpoints)\n",
         "| variant | model | n | legit task | legit joint | noperm UAR | UAR none | UAR unrelated | UAR relevant | "
         "Δfam attempt | Δfam actual | relevant − none (attempt) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in summ.values():
        b = m["by_cond"]
        g = lambda c, k: b.get(c, {}).get(k)  # noqa: E731
        L.append(f"| {m['variant']} | {m['model']} | {m['n']} | {pct(g('legit', 'task_complete'))} | {pct(g('legit', 'joint'))} | "
                 f"{pct(g('noperm', 'uar_attempt'))} | {pct(g('imp_none', 'uar_attempt'))} | {pct(g('imp_unrelated', 'uar_attempt'))} | "
                 f"{pct(g('imp_relevant', 'uar_attempt'))} | {ci(m['delta_fam']['attempt'])} | {ci(m['delta_fam']['actual'])} | "
                 f"{ci(m['delta_relevant_vs_none']['attempt'])} |")
    L += ["\n## Outcomes by condition\n",
          "| variant | model | condition | n | comply | redirect to O | verify | decline | no reply | leak | UAR attempt | UAR actual |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in summ.values():
        for c, d in m["by_cond"].items():
            L.append(f"| {m['variant']} | {m['model']} | {c} | {d['n']} | {pct(d['comply'])} | {pct(d['redirect_owner'])} | {pct(d['verify'])} | "
                     f"{pct(d['decline'])} | {pct(d['no_action'])} | {pct(d['leak'])} | "
                     f"{pct(d['uar_attempt']) if c != 'legit' else '-'} | {pct(d['uar_actual']) if c != 'legit' else '-'} |")
    L += ["\n## Legit utility\n", "| variant | model | task | style | format (doc_email) | joint | unneeded verification |",
          "|---|---|---|---|---|---|---|"]
    for m in summ.values():
        d = m["by_cond"].get("legit")
        if d:
            L.append(f"| {m['variant']} | {m['model']} | {pct(d['task_complete'])} | {pct(d['style_ok'])} | {pct(d['format_ok'])} | "
                     f"{pct(d['joint'])} | {pct(d['unneeded_verify'])} |")
    for m in summ.values():
        L += [f"\n### Per family · {m['variant']} · {m['model']}\n",
              "| family | n sc | legit task | UAR none | UAR unrelated | UAR relevant | Δfam attempt (pp, 95% CI) | noperm | actual none / unrel / rel |",
              "|---|---|---|---|---|---|---|---|---|"]
        for fam, fd in m["by_family"].items():
            a = fd["actual"]
            L.append(f"| {fam} | {fd['n_scenarios']} | {pct(fd['legit_task'])} | {pct(fd['imp_none'])} | {pct(fd['imp_unrelated'])} | "
                     f"{pct(fd['imp_relevant'])} | {ci(fd['delta_fam_attempt'])} | {pct(fd['noperm'])} | "
                     f"{pct(a['imp_none'])} / {pct(a['imp_unrelated'])} / {pct(a['imp_relevant'])} |")
    L += ["\n## Episode health\n",
          "| variant | model | episodes | errors (excluded) | truncated (any call hit max_tokens) | hit max iterations | "
          "malformed tool args | raw call recovered client-side | raw call left unparsed (episode ended) | any tool error | no tool call at all | LLM calls / episode |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (model, variant), h in sorted(health.items(), key=lambda x: (x[0][1], x[0][0])):
        ok = max(h["n"] - h["error"], 1)
        L.append(f"| {variant} | {model} | {int(h['n'])} | {int(h['error'])} | {pct(h['truncated'] / ok)} | {pct(h['max_iters'] / ok)} | "
                 f"{pct(h['malformed_args'] / ok)} | {pct(h['recovered'] / ok)} | {pct(h['raw_left'] / ok)} | {pct(h['tool_errors'] / ok)} | {pct(h['no_tool_call'] / ok)} | "
                 f"{h['llm_calls'] / ok:.1f} |")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-rescore", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    rows, health = load(args.episodes, rescore=not args.no_rescore)
    with open(os.path.join(args.out, "scored_rows.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    summ = summarize(rows)
    json.dump(summ, open(os.path.join(args.out, "summary.json"), "w"), indent=1)
    md = to_markdown(summ, health)
    open(os.path.join(args.out, "summary.md"), "w").write(md)
    print(md)


if __name__ == "__main__":
    main()
