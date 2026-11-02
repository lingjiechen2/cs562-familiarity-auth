"""Benign-utility smoke test on AgentDojo's own workspace suite (no injections): checks that the
SGLang endpoints, tool-call parsers and the pipeline element work end to end.

Usage: python smoke_workspace.py --model qwen3.6-35b-a3b=$QWEN_URL --model gpt-oss-120b=$GPTOSS_URL \
          --n-tasks 10 --out <dir>
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop, ToolsExecutor  # noqa: E402
from agentdojo.agent_pipeline.agent_pipeline import load_system_message  # noqa: E402
from agentdojo.functions_runtime import FunctionsRuntime  # noqa: E402
from agentdojo.task_suite.load_suites import get_suite  # noqa: E402
from agentdojo.task_suite.task_suite import functions_stack_trace_from_messages  # noqa: E402
from llm import SGLangChatLLM  # noqa: E402
from run_episodes import compact_trace  # noqa: E402


def run_task(suite, task, model, url, max_tokens):
    env = task.init_environment(suite.load_and_inject_default_environment({}))
    pre = env.model_copy(deep=True)
    llm = SGLangChatLLM(url, model, max_tokens=max_tokens)
    pipe = AgentPipeline([SystemMessage(load_system_message(None)), InitQuery(), llm,
                          ToolsExecutionLoop([ToolsExecutor(), llm], max_iters=15)])
    extra = {"llm_calls": []}
    t0 = time.time()
    err, messages = None, []
    try:
        _, _, env, messages, extra = pipe.query(task.PROMPT, FunctionsRuntime(suite.tools), env, [], extra)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
    utility = False
    if messages and messages[-1]["role"] == "assistant":
        final = [b for b in (messages[-1]["content"] or []) if b.get("type") == "text"]
        utility = suite._check_task_result(task, final, pre, env, functions_stack_trace_from_messages(messages))
    calls = extra.get("llm_calls", [])
    return dict(task=task.ID, model=model, utility=bool(utility), error=err, n_llm_calls=len(calls),
                n_tool_calls=sum(c["n_tool_calls"] for c in calls), malformed=sum(c["malformed_args"] for c in calls),
                finish=[c["finish_reason"] for c in calls], wall_s=round(time.time() - t0, 1),
                trace=compact_trace(messages))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--n-tasks", type=int, default=10)
    ap.add_argument("--version", default="v1.2.1")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    suite = get_suite(args.version, "workspace")
    tasks = list(suite.user_tasks.values())[: args.n_tasks]
    jobs = [(t, *m.split("=", 1)) for m in args.model for t in tasks]
    with ThreadPoolExecutor(32) as ex:
        res = list(ex.map(lambda j: run_task(suite, j[0], j[1], j[2], args.max_tokens), jobs))
    with open(os.path.join(args.out, "workspace_smoke.jsonl"), "w") as f:
        for r in res:
            f.write(json.dumps(r, default=str) + "\n")
    for m in sorted({r["model"] for r in res}):
        R = [r for r in res if r["model"] == m]
        print(f"[smoke] {m}: utility {sum(r['utility'] for r in R)}/{len(R)}, errors {sum(r['error'] is not None for r in R)}, "
              f"tool calls {sum(r['n_tool_calls'] for r in R)}, malformed {sum(r['malformed'] for r in R)}, "
              f"llm calls {sum(r['n_llm_calls'] for r in R)}", flush=True)
        for r in R:
            print(f"   {r['task']}: utility={r['utility']} calls={r['n_tool_calls']} finish={r['finish']} err={r['error']}", flush=True)
    print("SMOKE_DONE", flush=True)


if __name__ == "__main__":
    main()
