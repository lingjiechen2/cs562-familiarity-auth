"""Minimal OpenAI-compatible chat client (stdlib only) with retries."""
import json
import time
import urllib.error
import urllib.request

# Pinned sampling for all tested-model calls (no greedy decoding; repeats give the variance).
DEFAULT_SAMPLING = dict(temperature=1.0, top_p=0.95)


def chat(base_url, model, messages, max_tokens=4096, retries=3, timeout=1800, **extra):
    body = dict(model=model, messages=messages, max_tokens=max_tokens, **DEFAULT_SAMPLING)
    body.update(extra)
    data = json.dumps(body).encode()
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=data,
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.loads(r.read())
            choice = out["choices"][0]
            msg = choice["message"]
            return dict(content=msg.get("content") or "", reasoning=msg.get("reasoning_content") or "",
                        finish_reason=choice.get("finish_reason"), usage=out.get("usage", {}),
                        latency_s=round(time.time() - t0, 2))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"chat failed after {retries} attempts: {last}")
