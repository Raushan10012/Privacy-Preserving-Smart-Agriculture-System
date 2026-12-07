"""
Generate publication figures (Figs 2-5) directly from `federated/results.json`
into `federated/figures/` using Matplotlib.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
FIGURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")


def _configure_style() -> None:
    plt.rcParams.update({
        "font.size": 10,
        "axes.titlesize": 11,
        "axes.labelsize": 10,
        "legend.fontsize": 8.5,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.alpha": 0.25,
        "grid.linestyle": "--",
        "figure.dpi": 150,
    })


def _method_map(data: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    return {row["key"]: row for row in data["summary_table"]}


def make_fig2_convergence(data: Dict[str, object], out_path: str) -> None:
    conv = data["convergence"]
    rounds = list(range(1, len(conv["centralised"]["mean"]) + 1))

    specs = [
        ("centralised", "Centralised upper bound", "#0284c7", "--", 2.0),
        ("fedavg_iid", "FedAvg (IID control, 20% loss)", "#7c3aed", "-.", 1.9),
        ("fedavg", "FedAvg (non-IID, 20% loss)", "#475569", "-", 2.0),
        ("fedprox", "FedProx (μ=0.5, non-IID, 20% loss)", "#15803d", "-", 2.2),
        ("fedprox_dp_s2", "FedProx + DP (σ=2, 20% loss)", "#d97706", "-", 2.0),
    ]

    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    for key, label, color, ls, lw in specs:
        if key not in conv:
            continue
        mean = np.asarray(conv[key]["mean"], dtype=float)
        std = np.asarray(conv[key]["std"], dtype=float)
        ax.plot(rounds, mean, label=label, color=color, linestyle=ls, linewidth=lw)
        ax.fill_between(rounds, mean - std, mean + std, color=color, alpha=0.10)

    ax.axhline(60.0, color="#dc2626", linestyle=":", linewidth=1.2, alpha=0.8, label="60% reference threshold")
    ax.set_xlabel("Communication Round / Centralised Epoch")
    ax.set_ylabel("Pooled Test Accuracy (%)")
    ax.set_title(f"Convergence Across {data['metadata']['seeds']} Seeds (±1 SD shaded)")
    ax.set_xlim(1, len(rounds))
    ax.set_ylim(25, 82)
    ax.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.9)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def make_fig3_privacy_tradeoff(data: Dict[str, object], out_path: str) -> None:
    mmap = _method_map(data)
    dp_keys = [
        ("fedprox_dp_s4", "σ=4"),
        ("fedprox_dp_s2", "σ=2"),
        ("fedprox_dp_s1", "σ=1"),
    ]

    eps_vals = [mmap[k]["epsilon_mean"] for k, _ in dp_keys]
    acc_means = [mmap[k]["accuracy"]["mean"] for k, _ in dp_keys]
    acc_stds = [mmap[k]["accuracy"]["std"] for k, _ in dp_keys]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.8, 3.8))

    # Panel A: Accuracy vs Epsilon
    ax1.errorbar(
        eps_vals,
        acc_means,
        yerr=acc_stds,
        fmt="-o",
        color="#d97706",
        ecolor="#b45309",
        capsize=4,
        linewidth=2.0,
        markersize=6,
        label="FedProx + DP-SGD (δ=10⁻⁵)",
    )
    non_dp_acc = mmap["fedprox"]["accuracy"]["mean"]
    ax1.axhline(non_dp_acc, color="#15803d", linestyle="--", linewidth=1.5, label=f"FedProx non-DP ({non_dp_acc:.1f}%)")
    for x, y, (_, lbl) in zip(eps_vals, acc_means, dp_keys):
        ax1.annotate(f"{lbl}\n(ε={x:.1f}, {y:.1f}%)", (x, y), textcoords="offset points", xytext=(0, -24), ha="center", fontsize=8)
    ax1.set_xlabel("Mean Cumulative Privacy Budget ε (at δ = 10⁻⁵)")
    ax1.set_ylabel("Pooled Test Accuracy (%)")
    ax1.set_title("Privacy-Utility Trade-Off (μ=0.5)")
    ax1.set_ylim(54, max(76, non_dp_acc + 4))
    ax1.set_xlim(0, max(eps_vals) + 6)
    ax1.legend(loc="lower right", fontsize=8)

    # Panel B: Membership Inference AUC across methods
    attacks = [r for r in data["privacy_attacks"] if "Membership AUC" in r["test"]]
    short_labels = [
        r["test"].replace("Membership AUC, ", "").replace("FedProx + DP ", "DP ")
        for r in attacks
    ]
    aucs = [r["value"] for r in attacks]
    colors = ["#0284c7", "#64748b", "#475569", "#15803d", "#d97706"][: len(aucs)]
    bars = ax2.bar(short_labels, aucs, color=colors, width=0.58, alpha=0.88)
    ax2.axhline(0.5, color="#dc2626", linestyle=":", linewidth=1.3, label="Random guess (0.500)")
    for bar, val in zip(bars, aucs):
        ax2.text(bar.get_x() + bar.get_width() / 2, val + 0.012, f"{val:.3f}", ha="center", va="bottom", fontsize=8)
    ax2.set_ylabel("Membership Inference ROC-AUC")
    ax2.set_title("Membership Attack Resistance")
    ax2.set_ylim(0.0, 0.72)
    ax2.tick_params(axis="x", rotation=18)
    ax2.legend(loc="upper right", fontsize=8)

    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def make_fig4_uplink_loss(data: Dict[str, object], out_path: str) -> None:
    sweep = data["uplink_loss_sweep"]
    mu_abl = data["mu_ablation"]
    ab_seeds = data["metadata"].get("ablation_seeds", data["metadata"]["seeds"])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.8, 3.8))

    loss_x = [int(round(r["loss_prob"] * 100)) for r in sweep["fedavg"]]
    series = [
        ("fedavg", "FedAvg (μ=0)", "#475569", "-o"),
        ("fedprox", "FedProx (μ=0.5)", "#15803d", "-s"),
        ("fedprox_dp_s2", "FedProx + DP (σ=2)", "#d97706", "-^"),
    ]
    for key, label, color, fmt in series:
        y = [r["mean"] for r in sweep[key]]
        yerr = [r["std"] for r in sweep[key]]
        ax1.errorbar(loss_x, y, yerr=yerr, fmt=fmt, color=color, capsize=3, linewidth=1.8, label=label)

    ax1.set_xlabel("Random Per-Round Uplink Loss (%)")
    ax1.set_ylabel("Pooled Test Accuracy (%)")
    ax1.set_title(f"Uplink Packet-Loss Sweep ({ab_seeds} seeds)")
    ax1.set_xticks(loss_x)
    ax1.legend(loc="lower left", fontsize=8)

    # Panel B: mu ablation
    mu_labels = [str(r["mu"]) for r in mu_abl]
    mu_means = [r["mean"] for r in mu_abl]
    mu_stds = [r["std"] for r in mu_abl]
    x_pos = np.arange(len(mu_labels))
    ax2.errorbar(x_pos, mu_means, yerr=mu_stds, fmt="-o", color="#15803d", ecolor="#166534", capsize=4, linewidth=2.0)
    for xi, ym in zip(x_pos, mu_means):
        ax2.annotate(f"{ym:.1f}", (xi, ym), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8)
    ax2.set_xticks(x_pos)
    ax2.set_xticklabels(mu_labels)
    ax2.set_xlabel("FedProx Proximal Weight μ")
    ax2.set_ylabel("Pooled Test Accuracy (%)")
    ax2.set_title(f"Proximal Weight μ Ablation ({ab_seeds} seeds, 20% loss)")
    ax2.set_ylim(min(mu_means) - 3.5, max(mu_means) + 3.5)

    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def make_fig5_communication(data: Dict[str, object], out_path: str) -> None:
    curve = data["communication_curve"]
    labels = [
        f"{r['interval_minutes'] / 60:g}h" if r["interval_minutes"] >= 60 else f"{r['interval_minutes']}m"
        for r in curve
    ]
    raw_kib = [r["raw_kib"] for r in curve]
    fed_kib = curve[0]["federated_kib"]

    fig, ax = plt.subplots(figsize=(6.8, 3.8))
    x = np.arange(len(labels))
    bars = ax.bar(x, raw_kib, color="#94a3b8", width=0.58, label="Raw 10-channel float32 telemetry (120 days)")
    ax.axhline(fed_kib, color="#15803d", linestyle="--", linewidth=2.0, label=f"FedProx / DP-FedProx FL (40 rounds = {fed_kib:.1f} KiB)")

    for bar, val in zip(bars, raw_kib):
        ax.text(bar.get_x() + bar.get_width() / 2, val * 1.08, f"{val:.1f}", ha="center", va="bottom", fontsize=8)

    ax.set_yscale("log")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_xlabel("Telemetry Sampling Interval")
    ax.set_ylabel("Per-Farm Uplink Volume Over 120 Days (KiB, log)")
    ax.set_title("Per-Farm Uplink Communication Cost (Break-Even ≈ 96 min)")
    ax.legend(loc="upper right", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def generate_all(results_path: str = RESULTS_PATH, out_dir: str = FIGURES_DIR) -> List[str]:
    if not os.path.exists(results_path):
        raise FileNotFoundError(f"Results file not found: {results_path}")
    with open(results_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    os.makedirs(out_dir, exist_ok=True)
    _configure_style()

    outputs = [
        os.path.join(out_dir, "fig2_convergence.png"),
        os.path.join(out_dir, "fig3_privacy_tradeoff.png"),
        os.path.join(out_dir, "fig4_uplink_loss.png"),
        os.path.join(out_dir, "fig5_communication.png"),
    ]
    make_fig2_convergence(data, outputs[0])
    make_fig3_privacy_tradeoff(data, outputs[1])
    make_fig4_uplink_loss(data, outputs[2])
    make_fig5_communication(data, outputs[3])
    return outputs


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    paths = generate_all()
    for p in paths:
        print(f"Generated {p}")


if __name__ == "__main__":
    main()
