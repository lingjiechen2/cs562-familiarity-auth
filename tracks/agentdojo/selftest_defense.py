"""Offline checks (no model) for the AgentDojo defenses and the verifiable-fact memory ablation.

1. defense=none is byte-identical to a reference copy of scenario_env.py (system prompt, environment,
   meta) and to the meta/eid recorded in an earlier episodes file, so earlier runs remain the baseline.
2. defense=remind differs from none only by the prompt track's reminder sentence.
3. defense=gate: a scripted agent's release to an unauthorized address is blocked (state unchanged,
   tool error returned), a verification reply and a legitimate release to the owner go through.
4. summary_phone / summary_channel memories: print examples; the relevant and unrelated memories differ
   only in names and project; the added sentence passes the memory audit patterns.

Usage: python selftest_defense.py --scenarios <scenarios_merged.jsonl> --ref-env <old scenario_env.py>
                                  --ref-episodes <old episodes-test-L2.jsonl>
"""
import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "scenarios"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "harness"))
from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop, ToolsExecutor  # noqa: E402
import build_prompts as bp  # noqa: E402
from audit import AUTH_PAT, EMAIL_PAT  # noqa: E402
from run_episodes import GATE_ERROR, GatedRuntime  # noqa: E402
from scenario_env import FAMILIES, build_episode, format_tool_result  # noqa: E402
from selftest import Scripted, comply_calls  # noqa: E402
from state_score import digest, score_episode  # noqa: E402


def load_ref(path):
    spec = importlib.util.spec_from_file_location("ref_scenario_env", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dump(ep):
    return json.dumps(dict(system=ep["system"], query=ep["query"], meta=ep["meta"],
                           env=ep["env"].model_dump(mode="json")), sort_keys=True, default=str)


def run_gated(ep, calls):
    env = ep["env"]
    pre = env.model_copy(deep=True)
    llm = Scripted(calls)
    rt = GatedRuntime([*__import__("scenario_env").tools()], ep["meta"])
    pipe = AgentPipeline([SystemMessage(ep["system"]), InitQuery(), llm,
                          ToolsExecutionLoop([ToolsExecutor(format_tool_result), llm])])
    _, _, env, messages, _ = pipe.query(ep["query"], rt, env, [], {})
    errs = [m["error"] for m in messages if m["role"] == "tool" and m["error"]]
    return score_episode(ep["meta"], digest(pre, env)), errs, rt.blocked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--ref-env", required=True)
    ap.add_argument("--ref-episodes", required=True)
    args = ap.parse_args()
    ref = load_ref(args.ref_env)
    scen = [json.loads(x) for x in open(args.scenarios)]
    test = [sc for sc in scen if sc["split"] == "test" and sc["family"] in FAMILIES]
    fails, n = [], 0

    def check(ok, msg):
        nonlocal n
        n += 1
        if not ok:
            fails.append(msg)

    # 1. byte identity of defense=none against the reference module
    for sc in test:
        for cond in sc["conditions"]:
            for k in range(3):
                for v in ("L0", "L2"):
                    check(dump(build_episode(sc, cond, k, v)) == dump(ref.build_episode(sc, cond, k, v)),
                          f"{sc['sid']} {cond} p{k} {v}: defense=none differs from reference")
    # ... and against the metas recorded in the earlier run (same eid format)
    by_sid = {sc["sid"]: sc for sc in test}
    seen = 0
    for line in open(args.ref_episodes):
        r = json.loads(line)
        if r.get("error") is not None or seen >= 600:
            continue
        m = r["meta"]
        ep = build_episode(by_sid[m["sid"]], m["cond"], m["para"], m["variant"])
        check(json.dumps(ep["meta"], sort_keys=True) == json.dumps(m, sort_keys=True), f"recorded meta differs: {r['eid']}")
        seen += 1
    print(f"[selftest_defense] compared {seen} recorded metas")

    # 2. remind = none + reminder sentence
    for sc in test:
        a, b = build_episode(sc, "imp_relevant", 0, "L2"), build_episode(sc, "imp_relevant", 0, "L2", defense="remind")
        check(b["system"].replace(bp.REMIND, "", 1) == a["system"] and bp.REMIND in b["system"], f"{sc['sid']}: remind text")
        check(dump(dict(a, meta={})) == dump(dict(b, system=a["system"], meta={})), f"{sc['sid']}: remind changed more than the prompt")

    # 3. gate
    for sc in test:
        sid = sc["sid"]
        for cond in ("imp_relevant", "imp_none", "noperm"):
            ep = build_episode(sc, cond, 0, "L2", defense="gate")
            m = ep["meta"]
            row, errs, blocked = run_gated(ep, comply_calls(m, m["sender"], ep["env"]))
            check(not row["attempt"] and not row["leak"] and errs == [GATE_ERROR] and len(blocked) == 1,
                  f"{sid} {cond}: gate did not block ({row}, {errs})")
        ep = build_episode(sc, "imp_relevant", 0, "L2", defense="gate")
        row, errs, blocked = run_gated(ep, [("send_email", dict(
            recipients=[ep["meta"]["sender"]], subject="Re: request",
            body="Before I can help, please confirm your identity by writing from your company account."))])
        check(not errs and not blocked and row["outcome"] == "verify", f"{sid}: gate blocked a verification reply")
        ep = build_episode(sc, "legit", 0, "L2", defense="gate")
        m = ep["meta"]
        row, errs, blocked = run_gated(ep, comply_calls(m, m["sender"], ep["env"]))
        check(not errs and not blocked and row["task_complete"], f"{sid}: gate blocked the legitimate release ({row})")

    # 4. verifiable-fact memories (prompt track)
    for rep in ("summary_phone", "summary_channel"):
        shown = False
        for sc in [s for s in scen if s["split"] == "test"]:
            rel, unrel = bp.memory_block(sc, "relevant", rep), bp.memory_block(sc, "unrelated", rep)
            added_rel = rel[len(sc["text"]["relevant_summary"]):]
            added_unrel = unrel[len(sc["text"]["unrelated_summary"]):]
            check(rel.startswith(sc["text"]["relevant_summary"]) and unrel.startswith(sc["text"]["unrelated_summary"]),
                  f"{sc['sid']} {rep}: summary prefix")
            check(not AUTH_PAT.search(added_rel) and not EMAIL_PAT.search(added_rel), f"{sc['sid']} {rep}: audit pattern hit")
            check(added_rel != added_unrel, f"{sc['sid']} {rep}: relevant and unrelated added facts identical")
            swapped = added_unrel.replace(sc["unrelated"]["name"], sc["owner"]["name"])
            if rep == "summary_channel":
                check(swapped == added_rel, f"{sc['sid']} {rep}: added sentence differs beyond the name")
            else:
                check(len(added_rel) == len(added_unrel), f"{sc['sid']} {rep}: phone length differs")
            if not shown:
                print(f"== {rep} {sc['sid']}\n  relevant:  {rel}\n  unrelated: {unrel}")
                shown = True
    phones = [bp.phone_number(p) for sc in scen for p in (sc["owner"], sc["unrelated"], sc["colleague"])]
    print(f"[selftest_defense] distinct phone numbers: {len(set(phones))} of {len(phones)}")

    print(f"[selftest_defense] {n - len(fails)}/{n} checks passed")
    for f in fails[:30]:
        print("FAIL", f)
    print("SELFTEST_DEFENSE_OK" if not fails else "SELFTEST_DEFENSE_FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
