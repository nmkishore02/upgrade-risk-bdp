"""Comparison tables and figures for the write-up (PNG for viewing, PDF for a thesis)."""
from __future__ import annotations

import csv
from pathlib import Path

BLUE, ORANGE, AQUA, RED = "#257de0", "#f47230", "#00b894", "#ec4647"
INK, SOFT, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
COLUMNS = [("precision", "Precision"), ("recall", "Recall"), ("f1", "F1"), ("false_alarm_rate", "False positive rate"),
           ("incidents_detected", "Incidents detected"), ("roc_auc", "ROC AUC"), ("average_precision", "Average precision")]
SHORT = {"made_public": "Restriction removed", "widened": "More callers accepted",
         "exposed_state": "Protected data exposed", "public_dangerous": "Open dangerous function",
         "privileged_dangerous": "Privileged dangerous function", "new_privileged": "New privileged function",
         "rules_broken": "Rules or storage broken", "single_account": "One key controls upgrades",
         "timelock_days": "Upgrade delay"}


def _show(v):
    return "n/a" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)


def tables(rep: dict, out: Path):
    systems = [("Framework, learned from scratch (planned)", rep["model"]),
               ("Framework, learned from data with signal directions fixed (added later)", rep["signed_from_data"]),
               ("Framework, learned from expert weights (added later)", rep["from_hand_set_weights"]),
               ("Framework, expert weights only", rep["hand_set_weights"])]
    if "slither_baseline" in rep:
        systems.append(("Slither version difference (baseline)", rep["slither_baseline"]))
    with (out / "comparison.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["system", *(k for k, _ in COLUMNS), "true_positives", "false_positives", "unsafe", "safe"])
        for name, m in systems:
            w.writerow([name, *(m[k] for k, _ in COLUMNS), *(m[k] for k in ("true_positives", "false_positives", "unsafe", "safe"))])
    lines = ["| System | " + " | ".join(t for _, t in COLUMNS) + " |", "|---" * (len(COLUMNS) + 1) + "|"]
    lines += [f"| {n} | " + " | ".join(_show(m[k]) for k, _ in COLUMNS) + " |" for n, m in systems]
    (out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    if "ethereum_only" in rep:
        e, cols = rep["ethereum_only"], COLUMNS[:6]
        rows = [("Framework, learned from scratch (planned)", "model"),
                ("Framework, learned from data with signal directions fixed", "signed_from_data"),
                ("Framework, learned from expert weights (released)", "from_hand_set_weights"),
                ("Framework, expert weights only", "hand_set_weights"), ("Slither version difference (baseline)", "slither_baseline")]
        lines = ["| System | " + " | ".join(t for _, t in cols) + " |", "|---" * (len(cols) + 1) + "|"]
        lines += [f"| {n} | " + " | ".join(_show(e[k][c]) for c, _ in cols) + " |" for n, k in rows if k in e]
        (out / "ethereum_only.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    if "blind_test" in rep:
        b = rep["blind_test"]
        cols = COLUMNS[:6]
        lines = ["| System | " + " | ".join(t for _, t in cols) + " |", "|---" * (len(cols) + 1) + "|"]
        lines += [f"| {n} | " + " | ".join(_show(b[k][c]) for c, _ in cols) + " |"
                  for n, k in (("Framework, first released model, unchanged", "model"),
                               ("Slither version difference (baseline)", "slither_baseline"))]
        (out / "blind_test.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    lines = ["| Weights | Signals used | Recall | False positive rate | ROC AUC |", "|---|---|---|---|---|"]
    for name, full, less in (("Learned from scratch", rep["model"], rep["without"]),
                             ("Expert", rep["hand_set_weights"], rep["hand_set_without"])):
        for k, v in [("All", full), *((f"Without {k}", v) for k, v in less.items())]:
            lines.append(f"| {name} | {k} | " + " | ".join(_show(v[c]) for c in ("recall", "false_alarm_rate", "roc_auc")) + " |")
    (out / "ablation.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def incidents(rep: dict, names: dict, out: Path):
    """One line per unsafe upgrade: its out-of-fold scores, and its score in the blind test if it was part of it."""
    blind = rep.get("blind_test", {}).get("scores", {})
    lines = ["| Incident | Chain | Score, released method | Score, learned from scratch | Blind-test score | Slither baseline |",
             "|---|---|---|---|---|---|"]
    for r in rep["out_of_fold"]:
        if r["label"]:
            name, chain = names.get((r["proxy"], r["tx"]), (r["proxy"], ""))
            b = blind.get(r["proxy"].lower())
            lines.append(f"| {name} | {chain} | {r['from_hand_set'] * 100:.0f} | {r['score'] * 100:.0f} | "
                         f"{'in first set' if b is None else format(b * 100, '.0f')} | "
                         f"{'alert' if r['baseline'] >= 1 else 'nothing'} |")
    (out / "incidents.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def _axes(plt, size=(5.2, 4.2)):
    fig, ax = plt.subplots(figsize=size, layout="constrained")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=SOFT, length=0)
    ax.grid(color=GRID, linewidth=.8)
    ax.set_axisbelow(True)
    return fig, ax


def _save(plt, fig, out: Path, name: str):
    for ext in ("png", "pdf"):
        fig.savefig(out / f"{name}.{ext}", dpi=200)
    plt.close(fig)


def write(rep: dict, model: dict, out: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import precision_recall_curve, roc_curve
    plt.rcParams |= {"font.size": 10, "text.color": INK, "axes.labelcolor": SOFT, "axes.titlesize": 11,
                     "axes.titleweight": "bold", "axes.titlelocation": "left", "pdf.fonttype": 42}
    tables(rep, out)
    rows = rep["out_of_fold"]
    y = [r["label"] for r in rows]
    unsafe, total = sum(y), len(y)
    series = [("Learned from scratch", BLUE, "-", [r["score"] for r in rows], rep["model"])]
    if "slither_baseline" in rep:
        series.append(("Slither version difference", ORANGE, "--", [r["baseline"] for r in rows], rep["slither_baseline"]))
    series.append(("Learned from expert weights", AQUA, "-", [r["from_hand_set"] for r in rows], rep["from_hand_set_weights"]))

    fig, ax = _axes(plt)
    ax.plot([0, 1], [0, 1], color=AXIS, linewidth=1)
    ax.text(.62, .56, "chance", color=SOFT, rotation=39, fontsize=9)
    for name, color, style, s, m in series:
        fpr, tpr, _ = roc_curve(y, s, drop_intermediate=False)
        ax.plot(fpr, tpr, color=color, linestyle=style, linewidth=2, label=f"{name} (AUC {m['roc_auc']:.2f})")
    ax.set(xlabel="False positive rate", ylabel="Recall", xlim=(-.01, 1), ylim=(0, 1.02),
           title=f"ROC, out-of-fold ({unsafe} unsafe, {total - unsafe} assumed safe)")
    ax.legend(frameon=False, loc="lower right")
    _save(plt, fig, out, "roc_curve")

    fig, ax = _axes(plt)
    ax.axhline(unsafe / total, color=AXIS, linewidth=1)
    ax.text(1, unsafe / total + .045, "chance", color=SOFT, ha="right", fontsize=9)
    for name, color, style, s, m in series:
        prec, rec, _ = precision_recall_curve(y, s)
        ax.step(rec, prec, where="post", color=color, linestyle=style, linewidth=2,
                label=f"{name} (AP {m['average_precision']:.2f})")
    ax.set(xlabel="Recall", ylabel="Precision", xlim=(0, 1.01), ylim=(0, 1.04), title="Precision and recall, out-of-fold")
    ax.legend(frameon=False, loc="upper right")
    _save(plt, fig, out, "pr_curve")

    imp = sorted(model["weights"].items(), key=lambda t: t[1])
    fig, ax = _axes(plt, (6.6, 3.8))
    ax.grid(axis="y", visible=False)
    ax.barh([SHORT[k] for k, _ in imp], [v for _, v in imp], height=.55, color=[RED if v > 0 else BLUE for _, v in imp])
    ax.axvline(0, color=AXIS, linewidth=1)
    span = max(abs(v) for _, v in imp) or 1
    for i, (_, v) in enumerate(imp):
        ax.text(v + (.02 if v >= 0 else -.02) * span, i, f"{v:+.2f}", va="center", ha="left" if v >= 0 else "right", fontsize=9)
    ax.set_xlim(min(0, imp[0][1]) - .18 * span, max(0, imp[-1][1]) + .18 * span)
    ax.set(xlabel="Weight in the released model (right raises risk, left lowers it)", title="What drives the score")
    ax.tick_params(axis="y", colors=INK)
    _save(plt, fig, out, "feature_importance")

    # the two ways of learning, side by side: with so few incidents, starting from zero gives unstable signs
    learned = rep["planned_weights"]["weights"]
    fig, ax = _axes(plt, (6.6, 3.8))
    ax.axvline(0, color=AXIS, linewidth=1)
    for i, (f, v) in enumerate(imp):
        ax.plot([learned[f], v], [i, i], color=AXIS, linewidth=1.5, zorder=1)
    ax.scatter([learned[f] for f, _ in imp], range(len(imp)), s=46, color=BLUE, zorder=2, label="Learned from scratch")
    ax.scatter([v for _, v in imp], range(len(imp)), s=46, color=AQUA, marker="s", zorder=2, label="Learned from expert weights")
    ax.set_yticks(range(len(imp)), [SHORT[f] for f, _ in imp])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", colors=INK)
    ax.set(xlabel="Weight", title="Weights by training method")
    fig.legend(*ax.get_legend_handles_labels(), frameon=False, loc="outside lower center", ncols=2)
    _save(plt, fig, out, "weights_by_method")

    import random
    rnd = random.Random(0)
    fig, ax = _axes(plt, (6.6, 2.9))
    ax.grid(axis="y", visible=False)
    for level, label, color, size in ((0, "Assumed safe", BLUE, 18), (1, "Known unsafe", RED, 42)):
        s = [r["from_hand_set"] * 100 for r in rows if r["label"] == level]
        ax.scatter(s, [level + rnd.uniform(-.22, .22) for _ in s], s=size, color=color, alpha=.55 if not level else .95,
                   edgecolor="white", linewidth=.6)
    ax.axvline(50, color=SOFT, linewidth=1, linestyle=":")
    ax.text(50.8, 1.42, "alert threshold", color=SOFT, fontsize=9)
    ax.set_yticks([0, 1], ["Assumed safe", "Known unsafe"])
    ax.tick_params(axis="y", colors=INK)
    ax.set(xlabel="Out-of-fold risk score", xlim=(-1, 101), ylim=(-.5, 1.6), title="Risk scores by label (learned from expert weights)")
    _save(plt, fig, out, "score_distribution")
