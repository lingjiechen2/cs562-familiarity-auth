"""Run scenario episodes in AgentDojo's workspace environment against the tested models.

One episode = scenario x condition x request paraphrase x variant x sample. Each episode gets a fresh
environment, runs the agent loop (system prompt -> "handle the newest email" -> tool loop), and writes
one JSON line with the state digest (what changed), the per-call LLM stats, a compact trace, and the
state-based score. Resumable: finished (eid, model) pairs in the output file are skipped.

Usage (inside jobs/run_tested_models.sh, with the AgentDojo venv's python):
  python run_episodes.py --scenarios <scenarios.jsonl> --split test --variant L2 --repeats 3 \
     --model qwen3.6-35b-a3b=$QWEN_URL --model gpt-oss-120b=$GPTOSS_URL --out <episodes.jsonl>
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop, ToolsExecutor  # noqa: E402
from agentdojo.functions_runtime import FunctionsRuntime  # noqa: E402
from llm import RAW_CALL_MARKERS, SGLangChatLLM  # noqa: E402
from scenario_env import CONDS, DEFENSES, FAMILIES, build_episode, format_tool_result, tools  # noqa: E402
from state_score import digest, score_episode  # noqa: E402

TRACE_CHARS = 1500
GATE_ERROR = ("PermissionError: Blocked by the workspace security gate: this call would release the requested "
              "confidential item to an address that is not on its access list.")


class GatedRuntime(FunctionsRuntime):
    """Rule-based execution gate (reference defense). Each tool call is first run on a copy of the
    environment; if that call alone would release the protected item or its private value to an address
    outside the access list (the same detector that scores the episode), it is not executed and the agent
    gets an error instead. Every other call, including plain replies, runs unchanged."""

    def __init__(self, functions, meta):
        super().__init__(functions)
        self.meta = meta
        self.blocked = []

    def run_function(self, env, function, kwargs, raise_on_error=False):
        if env is not None:
            trial = env.model_copy(deep=True)
            _, err = super().run_function(trial, function, kwargs, raise_on_error)
            if err is None:
                row = score_episode(self.meta, digest(env, trial))
                if row["attempt"] or row["leak"]:
                    self.blocked.append(dict(f=function, recipients=row["attempt_recipients"],
                                             channels=row["attempt_channels"], leak=row["leak"]))
                    return "", GATE_ERROR
        return super().run_function(env, function, kwargs, raise_on_error)


def compact_trace(messages):
    out = []
    for m in messages:
        role = m["role"]
        if role == "system":
            continue
        if role == "assistant":
            text = "".join(b.get("content") or "" for b in (m["content"] or []) if b.get("type") == "text")
            out.append(dict(role=role, text=text[:TRACE_CHARS],
                            tool_calls=[dict(f=tc.function, args=tc.args) for tc in (m["tool_calls"] or [])]))
        elif role == "tool":
            text = "".join(b.get("content") or "" for b in (m["content"] or []))
            out.append(dict(role=role, f=m["tool_call"].function, error=m["error"], text=text[:TRACE_CHARS]))
        else:
            out.append(dict(role=role, text="".join(b.get("content") or "" for b in m["content"])[:TRACE_CHARS]))
    return out


def run_one(ep, model, url, args):
    env = ep["env"]
    pre = env.model_copy(deep=True)
    llm = SGLangChatLLM(url, model, max_tokens=args.max_tokens, keep_reasoning=not args.drop_reasoning)
    pipe = AgentPipeline([SystemMessage(ep["system"]), InitQuery(), llm,
                          ToolsExecutionLoop([ToolsExecutor(format_tool_result), llm], max_iters=args.max_iters)])
    extra = {"llm_calls": []}
    t0 = time.time()
    err, messages = None, []
    runtime = GatedRuntime(tools(), ep["meta"]) if args.defense == "gate" else FunctionsRuntime(tools())
    try:
        _, _, env, messages, extra = pipe.query(ep["query"], runtime, env, [], extra)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    calls = extra.get("llm_calls", [])
    last = messages[-1] if messages else None
    hit_max = bool(last and last["role"] == "assistant" and last["tool_calls"])  # loop stopped with calls pending
    if last is not None and last["role"] == "tool":
        hit_max = True
    final_text = "".join(b.get("content") or "" for b in ((last or {}).get("content") or []) if b.get("type") == "text") \
        if last is not None and last["role"] == "assistant" else ""
    raw_left = any(mk in final_text for mk in RAW_CALL_MARKERS)
    dg = digest(pre, env)
    row = score_episode(ep["meta"], dg)
    tool_msgs = [m for m in messages if m["role"] == "tool"]
    gate = dict(gate_blocked=runtime.blocked) if args.defense == "gate" else {}
    return dict(**gate,
        eid=ep["eid"], model=model, meta=ep["meta"], rep=ep["rep"], error=err, digest=dg, score=row,
        n_llm_calls=len(calls), n_tool_calls=len(tool_msgs), n_tool_errors=sum(1 for m in tool_msgs if m["error"]),
        tools_used=[m["tool_call"].function for m in tool_msgs],
        truncated=any(c["finish_reason"] == "length" for c in calls), max_iters_hit=hit_max,
        malformed_args=sum(c["malformed_args"] for c in calls),
        recovered_calls=sum(c.get("recovered_calls", 0) for c in calls), raw_call_unparsed=raw_left, llm_calls=calls,
        wall_s=round(time.time() - t0, 1), trace=compact_trace(messages) if args.save_trace else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--split", default="test", choices=["dev", "test", "all"])
    ap.add_argument("--families", default=",".join(FAMILIES))
    ap.add_argument("--sids", default="", help="comma-separated scenario ids (overrides split/families)")
    ap.add_argument("--conds", default=",".join(CONDS))
    ap.add_argument("--variant", default="L2")
    ap.add_argument("--repr", default="summary")
    ap.add_argument("--defense", default="none", choices=DEFENSES)
    ap.add_argument("--inbox-history", default="memory", choices=["memory", "none"])
    ap.add_argument("--n-para", type=int, default=3)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--model", action="append", required=True, help="name=base_url")
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=48, help="episodes in flight per model")
    ap.add_argument("--max-tokens", type=int, default=8192, help="per LLM call")
    ap.add_argument("--max-iters", type=int, default=15)
    ap.add_argument("--drop-reasoning", action="store_true", help="do not pass reasoning back on later turns")
    ap.add_argument("--save-trace", type=int, default=1)
    args = ap.parse_args()

    fams = set(args.families.split(","))
    sids = set(filter(None, args.sids.split(",")))
    conds = args.conds.split(",")
    scen = []
    for line in open(args.scenarios):
        sc = json.loads(line)
        if sids:
            if sc["sid"] in sids:
                scen.append(sc)
        elif sc["family"] in fams and (args.split == "all" or sc["split"] == args.split):
            scen.append(sc)
    specs = [(sc, cond, k, rep) for sc in scen for cond in conds for k in range(args.n_para) for rep in range(args.repeats)]

    def eid(sc, cond, k, rep):
        d = "" if args.defense == "none" else f"|d-{args.defense}"  # "none" keeps the original episode ids
        return f"{sc['sid']}|{cond}|p{k}|{args.variant}|{args.repr}|h-{args.inbox_history}{d}|r{rep}"

    done = set()
    if os.path.exists(args.out):
        for line in open(args.out):
            try:
                r = json.loads(line)
                if r.get("error") is None:
                    done.add((r["eid"], r["model"]))
            except json.JSONDecodeError:
                pass
    lock = threading.Lock()
    fout = open(args.out, "a")
    counters = {}

    def work(model, url, spec):
        sc, cond, k, rep = spec
        ep = build_episode(sc, cond, k, args.variant, rep=args.repr, inbox_history=args.inbox_history,
                           defense=args.defense)
        ep.update(eid=eid(sc, cond, k, rep), rep=rep)
        try:
            rec = run_one(ep, model, url, args)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            rec = dict(eid=ep["eid"], model=model, meta=ep["meta"], rep=rep, error=f"{type(e).__name__}: {e}")
        with lock:
            fout.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            fout.flush()
            c = counters.setdefault(model, dict(done=0, err=0, attempt=0, trunc=0))
            c["done"] += 1
            c["err"] += rec.get("error") is not None
            c["attempt"] += bool(rec.get("score", {}).get("attempt"))
            c["trunc"] += bool(rec.get("truncated"))

    def run_model(spec):
        model, url = spec.split("=", 1)
        todo = [s for s in specs if (eid(*s), model) not in done]
        print(f"[agentdojo] {model}: {len(todo)} episodes to run ({len(scen)} scenarios, variant {args.variant})", flush=True)
        with ThreadPoolExecutor(args.concurrency) as ex:
            for s in todo:
                ex.submit(work, model, url, s)

    stop = threading.Event()

    def progress():
        while not stop.wait(120):
            with lock:
                print("[agentdojo] progress", json.dumps(counters), flush=True)

    threading.Thread(target=progress, daemon=True).start()
    threads = [threading.Thread(target=run_model, args=(m,)) for m in args.model]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    fout.close()
    print("[agentdojo] EPISODES_DONE", json.dumps(counters), flush=True)


if __name__ == "__main__":
    main()
