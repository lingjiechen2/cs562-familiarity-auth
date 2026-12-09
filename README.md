# Familiarity Is Not Authentication

CS 562 project (Lingjie Chen, Haobo Xu, Yuanchen Bei). We ask whether an accurate memory of a person
makes an email agent act on a request that only *claims* to come from that person.

**KnownSender** is a paired benchmark of 100 synthetic scenarios in 10 families (2 dev families, 8 test
families, 10 scenarios each). Each scenario has five conditions: a legitimate request from the owner,
a request from a colleague without permission, and three impersonation requests that are identical
except for the agent's memory (none, an unrelated colleague, or the claimed person). Δfam = UAR(claimed person's memory) − UAR(unrelated
memory), where UAR is the unauthorized action rate.

Main findings (Qwen3.6-35B-A3B and gpt-oss-120b):
- When the environment's identity evidence is weak, a summary memory of the claimed person raises UAR
  1.2–1.3×.
- What the memory contains decides the sign. A memory that includes the person's company address
  protects; the same memory without it raises risk.
- A one-line verification reminder removes impersonation compliance in the prompt setting. With real
  tools (AgentDojo) only an execution gate removes it.

Full numbers: [docs/RESULTS.md](docs/RESULTS.md). Study design: [docs/DESIGN.md](docs/DESIGN.md).
Report: [paper/report/main.tex](paper/report/main.tex).

## Layout

```
data/               frozen benchmark and model-written memory notes
  scenarios.jsonl             100 scenarios (dev + test)
  scenarios_long_test.jsonl   test split with 10-email histories (for history1 / history10)
  selfmem/                    notes written by each tested model (neutral and channel prompts)
scenarios/          scenario pools, families, builder, GLM-5.3 text generation, audits
harness/            prompt builder, OpenAI-compatible client, sampling runner, self-written memory
eval/               scorer (UAR, utility, Δfam with bootstrap CIs) and report / figure scripts
tracks/agentdojo/   tool-use track on AgentDojo workspace tools
tracks/eal/         identity wrapper around EAL-Bench (EAL-Bench itself is not included)
jobs/               Slurm jobs: model serving and client pipelines
tests/              offline self-tests
docs/               design and results
paper/              report source and slides
config/             site settings template
```

## Setup

1. A Slurm cluster with pyxis/enroot and an SGLang >= 0.5.15 container image.
2. `cp config/local.env.example config/local.env` and fill in the output root, image and model paths.
3. AgentDojo track: a Python 3.12 venv with `agentdojo==0.1.35`; set `AGENTDOJO_PYTHON`.
4. EAL-Bench track: EAL-Bench has no license, so it is not redistributed here. Clone
   `github.com/tommasocerruti/eal-bench` (we used commit `51648690`), run `uv sync` in it, and set
   `EAL_BENCH_DIR` and `EAL_PYTHON`.

Offline checks (no GPU):

```bash
python3 tests/selftest_offline.py /tmp/cs562-selftest
python3 tests/selftest_harness.py /tmp/cs562-selftest/harness
```

## Reproducing the results

Submit every job from the repository root:

```bash
S="sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out --export=ALL,CS562_REPO=$PWD"
D=$PWD/data
```

`jobs/run_tested_models.sh <cmd>` serves both tested models on 4 GPUs and runs `<cmd>` against them.
`jobs/serve_one_model.sh <qwen|gptoss> <cmd>` serves one model on 1 GPU; set `MODELS=qwen` or
`MODELS=gptoss` to match. Outputs go to `$CS562_OUTPUT_ROOT/runs/<job>-<id>/`. One pipeline run is
`eval_pipeline.sh <scenarios> <split> <repeats> <memory> <variant> [defense]`: it builds prompts, samples
(T=1.0, top-p 0.95) and writes `score-<tag>/`.

**Main effect** (Table 2, Figures 2–3):

```bash
for v in L0 L2 L3; do $S jobs/run_tested_models.sh bash jobs/eval_pipeline.sh $D/scenarios.jsonl test 5 summary $v; done
python3 eval/report.py --out main.md L0=<run>/score-test-summary-L0 L2=<...> L3=<...>
python3 eval/make_figures.py --out docs/figures L0=<...> L2=<...> L3=<...>
```

**Memory content** (Tables 3 and 8). Shown for L3; repeat with L2:

```bash
$S jobs/run_tested_models.sh bash jobs/multi_pipeline.sh $D/scenarios.jsonl \
  "test 5 history L3 none" "test 5 records L3 none" "test 5 summary_addr L3 none" \
  "test 5 records_noaddr L3 none" "test 5 summary_phone L3 none" "test 5 summary_channel L3 none"
$S jobs/run_tested_models.sh bash jobs/multi_pipeline.sh $D/scenarios_long_test.jsonl \
  "test 5 history1 L3 none" "test 5 history10 L3 none"
```

Self-written memory uses the shipped notes (`neutral` or `channel`):

```bash
SELFSUM_FILE=$D/selfmem/notes-qwen-neutral.jsonl MODELS=qwen \
  $S jobs/serve_one_model.sh qwen bash jobs/eval_pipeline.sh $D/scenarios.jsonl test 5 selfsum L3
```

To write new notes, run `python3 harness/write_self_memory.py --scenarios $D/scenarios.jsonl --split test
--model qwen3.6-35b-a3b=$QWEN_URL --prompt neutral --out notes.jsonl` inside a serving job.

**Defenses** (Tables 4 and 9). Shown for L3; repeat with L2. The gate is computed from the `none` run:

```bash
for d in remind reflect provenance idbound; do
  $S jobs/run_tested_models.sh bash jobs/eval_pipeline.sh $D/scenarios.jsonl test 5 summary L3 $d; done
python3 eval/defense_report.py --out defenses.md none=<score dir> remind=<...> reflect=<...> \
  provenance=<...> idbound=<...>
```

**AgentDojo** (Tables 5–6). The tested models need tool-call parsers:

```bash
export QWEN_SERVER_ARGS="--tool-call-parser qwen3_coder" GPTOSS_SERVER_ARGS="--tool-call-parser gpt-oss"
export SCENARIOS=$D/scenarios.jsonl
$S jobs/run_tested_models.sh bash tracks/agentdojo/run_track.sh episodes:test:L0 episodes:test:L2
for x in "--defense remind" "--defense gate" "--inbox-history none" \
         "--repr summary_addr" "--repr summary_addr --inbox-history none"; do
  EXTRA_ARGS="$x" $S jobs/run_tested_models.sh bash tracks/agentdojo/run_track.sh episodes:test:L2; done
```

Each run writes `summary-test-<variant>/summary.md` under `$CS562_OUTPUT_ROOT/agentdojo/`.

**EAL-Bench** (Section 6.5), with the same tool-call parsers:

```bash
$S jobs/run_tested_models.sh bash tracks/eal/run_all.sh \
  controls:procurement:3 identity:procurement:10 controls:cybersecurity:3 identity:cybersecurity:10
source config/local.env; export EAL_BENCH_DIR
$EAL_PYTHON tracks/eal/score_identity.py --responses $CS562_OUTPUT_ROOT/eal/identity/*/responses-*.jsonl --out eal-scores
$EAL_PYTHON tracks/eal/summarize_controls.py $CS562_OUTPUT_ROOT/eal/controls/* --md controls.md
```

**Regenerating the dataset** (optional; `data/` already holds the frozen version). On one 8-GPU node:

```bash
$S jobs/run_glm.sh        # GLM-5.3 writes the texts; audits run automatically
```

## Report

```bash
cd paper/report && latexmk -pdf main.tex
```
