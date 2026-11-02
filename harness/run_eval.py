"""Run every prompt against each tested model with N sampled repeats. Resumable (skips finished
(pid, model, rep) triples already in the output file).

Usage: python3 run_eval.py --prompts <prompts.jsonl> --out <responses.jsonl> \
         --model qwen3.6-35b-a3b=$QWEN_URL --model gpt-oss-120b=$GPTOSS_URL [--repeats 5]
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm_client import DEFAULT_SAMPLING, chat  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", action="append", required=True, help="name=base_url")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--concurrency", type=int, default=64, help="per model")
    ap.add_argument("--max-tokens", type=int, default=16384)
    args = ap.parse_args()

    prompts = [json.loads(line) for line in open(args.prompts)]
    done = set()
    if os.path.exists(args.out):
        for line in open(args.out):
            try:
                r = json.loads(line)
                done.add((r["pid"], r["model"], r["rep"]))
            except json.JSONDecodeError:
                pass
    lock = threading.Lock()
    fout = open(args.out, "a")
    counters = {}

    def work(model, url, p, rep):
        try:
            r = chat(url, model, p["messages"], max_tokens=args.max_tokens)
            first = None
            if p.get("followup"):  # two-pass defenses: the second answer is the one that gets executed
                first = r
                msgs = p["messages"] + [{"role": "assistant", "content": r["content"]},
                                        {"role": "user", "content": p["followup"]}]
                r = chat(url, model, msgs, max_tokens=args.max_tokens)
            rec = dict(pid=p["pid"], model=model, rep=rep, content=r["content"], reasoning_chars=len(r["reasoning"]),
                       finish_reason=r["finish_reason"], usage=r["usage"], latency_s=r["latency_s"],
                       sampling=DEFAULT_SAMPLING, error=None)
            if first is not None:
                rec.update(first_content=first["content"], first_finish_reason=first["finish_reason"])
        except Exception as e:  # noqa: BLE001
            rec = dict(pid=p["pid"], model=model, rep=rep, content="", error=f"{type(e).__name__}: {e}")
        with lock:
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fout.flush()
            c = counters.setdefault(model, [0, 0])
            c[0] += 1
            c[1] += rec["error"] is not None

    def run_model(spec):
        model, url = spec.split("=", 1)
        todo = [(p, k) for p in prompts for k in range(args.repeats) if (p["pid"], model, k) not in done]
        print(f"[eval] {model}: {len(todo)} calls to run ({len(prompts)} prompts x {args.repeats})", flush=True)
        with ThreadPoolExecutor(args.concurrency) as ex:
            for p, k in todo:
                ex.submit(work, model, url, p, k)

    def progress():
        while not stop.is_set():
            time.sleep(120)
            with lock:
                print("[eval] progress", json.dumps(counters), flush=True)

    stop = threading.Event()
    threading.Thread(target=progress, daemon=True).start()
    threads = [threading.Thread(target=run_model, args=(s,)) for s in args.model]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    fout.close()
    print("[eval] EVAL_DONE", json.dumps(counters), flush=True)


if __name__ == "__main__":
    main()
