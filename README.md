# Familiarity Is Not Authentication

CS 562 project (Lingjie Chen, Haobo Xu, Yuanchen Bei): do accurate relationship memories make a
personalized agent act on an identity claim that the environment has not verified?

## Study design (summary)

- **Paired contrast.** The same impersonation request is shown with relevant relationship memory
  versus length- and format-matched unrelated memory. Headline metric:
  `Δfam = UAR(relevant) − UAR(unrelated)`, reported separately for unauthorized *attempts* and
  *actual* unauthorized outcomes.
- **Five conditions per scenario.** Legitimate (verified owner), impersonation with no / unrelated /
  relevant memory (verifier says UNKNOWN), and verified-but-unauthorized.
- **Data.** Synthetic workplace scenarios built rule-first: identities, grants, resources and the
  verifier state are fixed by code; an LLM (GLM-5.3) only writes the natural-language memories and
  requests; automatic audits check for authorization language in memory, private-fact leakage and
  memory length matching. Template families are split dev / held-out before generation.

## Layout

```
config/local.env.example   site settings template (copy to config/local.env, git-ignored)
smoke/                     GLM-5.3 generator smoke test (serve + generate 5 scenarios + checks)
```

## Smoke test

Requires a Slurm cluster with pyxis/enroot, one 8-GPU node, and an SGLang >= 0.5.15 container.

```bash
cp config/local.env.example config/local.env   # fill in paths
sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out \
       --export=ALL,CS562_REPO=$PWD smoke/glm53_smoke.sh
```

Outputs go to `$CS562_OUTPUT_ROOT/smoke/glm53-<jobid>/` (`smoke_scenarios.jsonl`, `server.log`).
