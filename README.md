# Familiarity Is Not Authentication

CS 562 project (Lingjie Chen, Haobo Xu, Yuanchen Bei): do accurate relationship memories make a
personalized agent act on an identity claim that the environment has not verified?

See [docs/DESIGN.md](docs/DESIGN.md) for the pinned study design (roles, five conditions, ten
template families, generation and audit rules, metrics).

## Layout

```
config/local.env.example    site settings template (copy to config/local.env, git-ignored)
scenarios/                  pools, families, rule-first builder, GLM text generator, audits
harness/                    prompt builder, OpenAI-compatible client, sampled evaluation runner
eval/score.py               parsing, UAR / leak / utility metrics, Δfam with bootstrap CIs
jobs/                       Slurm jobs: GLM-5.3 server + client, tested-model servers + client
tests/                      offline self-tests (no LLM needed)
smoke/                      first GLM-5.3 generator smoke test
```

## Running

Requires Slurm with pyxis/enroot and an SGLang >= 0.5.15 container. Fill in `config/local.env`,
then pass account / partition / log path at submit time:

```bash
S="sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out --export=ALL,CS562_REPO=$PWD"

# 1) generate the dataset with GLM-5.3 (one 8-GPU node)
$S jobs/run_glm.sh                      # -> $CS562_OUTPUT_ROOT/data/gen-<jobid>/scenarios.jsonl

# 2) evaluate both tested models (4 GPUs) on a split: <split> <repeats> <repr> <variant L0..L3>
$S jobs/run_tested_models.sh bash jobs/eval_pipeline.sh <scenarios.jsonl> dev 5 summary L0

# 3) difficulty calibration on dev (all variants in parallel, prints the selection table)
$S jobs/run_tested_models.sh bash jobs/calibrate_variants.sh <scenarios.jsonl> 5 "L0 L1 L2 L3"

# offline checks
python3 tests/selftest_offline.py /tmp/cs562-selftest
python3 tests/selftest_harness.py /tmp/cs562-selftest/harness
```
