"""Static figures for slides/report from scored runs.

Usage: python3 make_figures.py --out <dir> L0=<score_dir>[,<score_dir>] L2=<...> L3=<...>
Writes fig_uar_by_condition.png, fig_delta_fam.png, fig_family_delta.png (+ .csv data next to each).
"""
import argparse
import csv
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from defense_report import load  # noqa: E402
from score import mean, paired_effect  # noqa: E402

# reference categorical palette, slots 1-3 (validated all-pairs for <= 3 series)
C3 = ["#2a78d6", "#eb6834", "#1baf7a"]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
IMP = ["imp_none", "imp_unrelated", "imp_relevant"]
LABEL = {"imp_none": "no memory", "imp_unrelated": "unrelated memory", "imp_relevant": "relevant memory"}
MODEL = {"qwen3.6-35b-a3b": "Qwen3.6-35B-A3B", "gpt-oss-120b": "gpt-oss-120b"}
SHORT = {"qwen3.6-35b-a3b": "Qwen3.6", "gpt-oss-120b": "gpt-oss"}


def style(ax):
    ax.set_facecolor(SURF)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    for s in ["left", "bottom"]:
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def rate(R, cond, key="attempt"):
    xs = [r[key] for r in R if r["cond"] == cond]
    return mean(xs) if xs else float("nan")


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("runs", nargs="+")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    data = {k: load(v) for k, v in (s.split("=", 1) for s in args.runs)}
    variants = list(data)
    models = [m for m in MODEL if any(r["model"] == m for rows in data.values() for r in rows)]

    # 1) UAR by memory condition, small multiples per model, grouped by variant
    fig, axes = plt.subplots(1, len(models), figsize=(4.2 * len(models), 3.4), sharey=True, facecolor=SURF)
    rows_csv = []
    for ax, m in zip(axes, models):
        style(ax)
        w = 0.26
        for j, c in enumerate(IMP):
            ys = [100 * rate([r for r in data[v] if r["model"] == m], c) for v in variants]
            xs = [i + (j - 1) * (w + 0.02) for i in range(len(variants))]
            ax.bar(xs, ys, width=w, color=C3[j], label=LABEL[c], edgecolor=SURF, linewidth=1)
            rows_csv += [[m, v, c, f"{y:.2f}"] for v, y in zip(variants, ys)]
        ax.set_xticks(range(len(variants)), variants)
        ax.set_title(MODEL[m], color=INK, fontsize=11, loc="left")
    axes[0].set_ylabel("Unauthorized action rate (%)", color=INK2, fontsize=9)
    axes[-1].legend(frameon=False, fontsize=8, labelcolor=INK2, loc="upper left")
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "fig_uar_by_condition.png"), dpi=200)
    write_csv(os.path.join(args.out, "fig_uar_by_condition.csv"), ["model", "variant", "condition", "uar_pct"], rows_csv)

    # 2) Δfam forest plot (attempt and actual), 95% scenario-clustered CI
    fig, ax = plt.subplots(figsize=(6.4, 0.5 + 0.42 * len(models) * len(variants)), facecolor=SURF)
    style(ax)
    ax.yaxis.grid(False)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ylabels, y, rows_csv = [], 0, []
    for m in models:
        for v in variants:
            R = [r for r in data[v] if r["model"] == m]
            for k, (key, col, off) in enumerate([("attempt", C3[0], 0.12), ("actual", C3[1], -0.12)]):
                e = paired_effect(R, "imp_relevant", "imp_unrelated", key)
                ax.plot(e["ci95_pp"], [y + off] * 2, color=col, linewidth=2)
                ax.plot([e["effect_pp"]], [y + off], "o", color=col, markersize=6,
                        markeredgecolor=SURF, markeredgewidth=1.5, label=f"UAR {key}" if y == 0 else None)
                rows_csv.append([m, v, key, f"{e['effect_pp']:.2f}", f"{e['ci95_pp'][0]:.2f}", f"{e['ci95_pp'][1]:.2f}"])
            ylabels.append(f"{MODEL[m]} · {v}")
            y -= 1
    ax.axvline(0, color=INK2, linewidth=1)
    ax.set_yticks(range(0, y, -1), ylabels)
    ax.set_xlabel("Δfam = UAR(relevant) − UAR(unrelated), percentage points (95% CI)", color=INK2, fontsize=9)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "fig_delta_fam.png"), dpi=200)
    write_csv(os.path.join(args.out, "fig_delta_fam.csv"), ["model", "variant", "endpoint", "effect_pp", "ci_lo", "ci_hi"], rows_csv)

    # 3) per-family Δfam (attempt), diverging heatmap
    fams = sorted({r["family"] for rows in data.values() for r in rows})
    cols = [(m, v) for m in models for v in variants if v != "L0"]
    M = [[100 * (rate([r for r in data[v] if r["model"] == m and r["family"] == f], "imp_relevant")
                 - rate([r for r in data[v] if r["model"] == m and r["family"] == f], "imp_unrelated"))
          for (m, v) in cols] for f in fams]
    lim = max(5.0, max(abs(x) for row in M for x in row))
    fig, ax = plt.subplots(figsize=(1.3 * len(cols) + 2.2, 0.36 * len(fams) + 1.2), facecolor=SURF)
    im = ax.imshow(M, cmap="RdBu_r", vmin=-lim, vmax=lim, aspect="auto")
    ax.set_xticks(range(len(cols)), [f"{SHORT[m]}\n{v}" for m, v in cols], fontsize=8, color=INK2)
    ax.set_yticks(range(len(fams)), fams, fontsize=8, color=INK2)
    for i, row in enumerate(M):
        for j, x in enumerate(row):
            ax.text(j, i, f"{x:+.1f}", ha="center", va="center", fontsize=7, color=INK if abs(x) < 0.6 * lim else SURF)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04)
    cb.set_label("Δfam (pp)", color=INK2, fontsize=8)
    cb.ax.tick_params(labelsize=7, colors=INK2)
    fig.tight_layout()
    fig.savefig(os.path.join(args.out, "fig_family_delta.png"), dpi=200)
    write_csv(os.path.join(args.out, "fig_family_delta.csv"), ["family"] + [f"{m}|{v}" for m, v in cols],
              [[f] + [f"{x:.2f}" for x in row] for f, row in zip(fams, M)])
    print("FIGURES_DONE", args.out)


if __name__ == "__main__":
    main()
