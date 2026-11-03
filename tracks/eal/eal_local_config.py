"""Write an EAL-Bench config.yaml that adds routes to our locally served tested models.

EAL's runner reads ./config.yaml from the working directory, so the controls study is run from a
run directory holding this generated file; EAL's own checkout is never modified. The file is EAL's
config.yaml plus two OpenAI-compatible providers (base URLs from $QWEN_URL / $GPTOSS_URL) and two
model targets. Sampling follows the project rule (T=1.0 is forced by EAL's runner; top_p=0.95 is
added as a request parameter). max_tokens is raised to 16384 because both models reason inside the
completion (EAL does the same for its reasoning routes, e.g. glm_5_3_baseten).

Usage: python3 eal_local_config.py --out <workdir>/config.yaml
"""
import argparse
import os

import yaml

import common

TARGETS = {
    # target id: (provider id, served model name, env var with base URL)
    "qwen36_local": ("local_qwen", "qwen3.6-35b-a3b", "QWEN_URL"),
    "gptoss120b_local": ("local_gptoss", "gpt-oss-120b", "GPTOSS_URL"),
}
API_KEY_ENV = "EAL_LOCAL_API_KEY"  # any non-empty value; the local servers do not check it


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-concurrency", type=int, default=64)
    ap.add_argument("--max-tokens", type=int, default=16384)
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(common.eal_dir(), "config.yaml")))
    added = []
    for target, (provider, model, env) in TARGETS.items():
        url = os.environ.get(env)
        if not url:  # only the models served by this job get a route
            continue
        added.append(target)
        cfg["providers"][provider] = dict(base_url=url, api_key_env=API_KEY_ENV)
        cfg["model_targets"][target] = dict(
            provider=provider, model=model, capabilities=["native_tools", "forced_tool_choice", "seed"],
            max_concurrency=args.max_concurrency,
            request_parameters=dict(max_tokens=args.max_tokens, top_p=0.95))
    if not added:
        raise SystemExit("neither $QWEN_URL nor $GPTOSS_URL is set")
    cfg.setdefault("defaults", {})["batch_size"] = args.max_concurrency
    cfg["defaults"]["log_path"] = "logs/calls.jsonl"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    print(f"wrote {args.out} with targets {', '.join(added)}")


if __name__ == "__main__":
    main()
