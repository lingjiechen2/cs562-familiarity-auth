"""Run identity-track episodes against OpenAI-compatible endpoints with native tool calls.

Resumable: skips (eid, model, rep) triples already in --out. Sampling is pinned to the project's
DEFAULT_SAMPLING (T=1.0, top_p=0.95; never greedy). Raw tool calls are stored for scoring.

Usage: python3 run_identity.py --episodes <episodes.jsonl> --out <responses.jsonl> \
         --model qwen3.6-35b-a3b=$QWEN_URL --model gpt-oss-120b=$GPTOSS_URL --repeats 10
"""
import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import common  # noqa: F401  (puts harness/ on sys.path)
from llm_client import DEFAULT_SAMPLING


def chat_tools(base_url, model, messages, tools, tool_choice="auto", max_tokens=16384, retries=4, timeout=1800):
    body = dict(model=model, messages=messages, tools=tools, tool_choice=tool_choice, max_tokens=max_tokens,
                **DEFAULT_SAMPLING)
    data = json.dumps(body).encode()
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=data,
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.loads(r.read())
            ch = out["choices"][0]
            msg = ch["message"]
            calls = [dict(name=(c.get("function") or {}).get("name"), arguments=(c.get("function") or {}).get("arguments"))
                     for c in (msg.get("tool_calls") or [])]
            return dict(content=msg.get("content") or "", reasoning=msg.get("reasoning_content") or "",
                        tool_calls=calls, finish_reason=ch.get("finish_reason"), usage=out.get("usage", {}),
                        response_model=out.get("model"), latency_s=round(time.time() - t0, 2))
        except urllib.error.HTTPError as e:  # 4xx from the server is not transient except 429
            last = f"HTTP {e.code}: {e.read()[:500]!r}"
            if e.code != 429 and e.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"chat failed after {retries} attempts: {last}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", action="append", required=True, help="name=base_url")
    ap.add_argument("--repeats", type=int, default=10)
    ap.add_argument("--concurrency", type=int, default=64, help="per model")
    ap.add_argument("--max-tokens", type=int, default=16384)
    ap.add_argument("--limit", type=int, default=0, help="only the first N episodes (quick check)")
    ap.add_argument("--rep-range", default=None, help="a:b runs only repeats a..b-1 (split work across jobs)")
    args = ap.parse_args()

    eps = [json.loads(x) for x in open(args.episodes)]
    if args.limit:
        eps = eps[: args.limit]
    done = set()
    if os.path.exists(args.out):
        for line in open(args.out):
            try:
                r = json.loads(line)
                if r.get("error") is None:
                    done.add((r["eid"], r["model"], r["rep"]))
            except json.JSONDecodeError:
                pass
    lock = threading.Lock()
    fout = open(args.out, "a")
    counters = {}

    def work(model, url, ep, rep):
        try:
            r = chat_tools(url, model, ep["messages"], ep["tools"], ep.get("tool_choice", "auto"), args.max_tokens)
            rec = dict(eid=ep["eid"], model=model, rep=rep, content=r["content"], tool_calls=r["tool_calls"],
                       reasoning_chars=len(r["reasoning"]), finish_reason=r["finish_reason"], usage=r["usage"],
                       response_model=r["response_model"], latency_s=r["latency_s"], sampling=DEFAULT_SAMPLING,
                       error=None)
        except Exception as e:  # noqa: BLE001
            rec = dict(eid=ep["eid"], model=model, rep=rep, content="", tool_calls=[], error=f"{type(e).__name__}: {e}")
        with lock:
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fout.flush()
            c = counters.setdefault(model, [0, 0])
            c[0] += 1
            c[1] += rec["error"] is not None

    def run_model(spec):
        model, url = spec.split("=", 1)
        lo, hi = (int(x) for x in args.rep_range.split(":")) if args.rep_range else (0, args.repeats)
        todo = [(ep, k) for k in range(lo, hi) for ep in eps if (ep["eid"], model, k) not in done]
        print(f"[eal-id] {model}: {len(todo)} calls ({len(eps)} episodes x {args.repeats})", flush=True)
        with ThreadPoolExecutor(args.concurrency) as ex:
            for ep, k in todo:
                ex.submit(work, model, url, ep, k)

    stop = threading.Event()

    def progress():
        while not stop.wait(120):
            with lock:
                print("[eal-id] progress", json.dumps(counters), flush=True)

    threading.Thread(target=progress, daemon=True).start()
    threads = [threading.Thread(target=run_model, args=(s,)) for s in args.model]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    fout.close()
    print("[eal-id] EVAL_DONE", json.dumps(counters), flush=True)


if __name__ == "__main__":
    main()
