"""
Hyperparameter tuning script on a dedicated validation seed (seed=100),
kept strictly separate from evaluation seeds 0..9.

Writes `federated/tuning_log.json` with validation accuracies across:
  1. Non-private learning rate grid (Centralised & FedAvg)
  2. DP-SGD learning rate grid (FedProx + DP, sigma=2.0)
  3. FedProx proximal weight mu grid (loss_prob=0.20)
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Dict, List

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from federated.fl_core import evaluate_model, make_federation, train_centralised, train_federated

TUNING_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tuning_log.json")


def run_tuning(val_seed: int = 100, rounds: int = 40) -> Dict[str, object]:
    t0 = time.time()
    farms = make_federation(seed=val_seed)

    nonprivate_lr_grid = [0.01, 0.02, 0.05, 0.10, 0.20]
    nonprivate_lr_results: List[Dict[str, float]] = []
    for lr in nonprivate_lr_grid:
        c_model, _ = train_centralised(farms, seed=val_seed, epochs=rounds, lr=lr)
        c_acc = evaluate_model(c_model, farms)["accuracy"]
        f_res = train_federated(farms, seed=val_seed, rounds=rounds, lr=lr, mu=0.0, loss_prob=0.20)
        nonprivate_lr_results.append({
            "lr": lr,
            "centralised_accuracy": round(float(c_acc), 2),
            "fedavg_accuracy": round(float(f_res["metrics"]["accuracy"]), 2),
        })

    dp_lr_grid = [0.10, 0.20, 0.40, 0.60, 0.80]
    dp_lr_results: List[Dict[str, float]] = []
    for lr in dp_lr_grid:
        d_res = train_federated(
            farms,
            seed=val_seed,
            rounds=rounds,
            lr=lr,
            mu=0.5,
            loss_prob=0.20,
            dp_sigma=2.0,
        )
        dp_lr_results.append({
            "lr": lr,
            "fedprox_dp_s2_accuracy": round(float(d_res["metrics"]["accuracy"]), 2),
            "mean_epsilon": round(float(d_res["mean_epsilon"]), 2),
        })

    mu_grid = [0.0, 0.01, 0.05, 0.10, 0.25, 0.50, 1.00]
    mu_results: List[Dict[str, float]] = []
    best_nonprivate_lr = max(nonprivate_lr_results, key=lambda r: r["fedavg_accuracy"])["lr"]
    for mu in mu_grid:
        m_res = train_federated(
            farms,
            seed=val_seed,
            rounds=rounds,
            lr=best_nonprivate_lr,
            mu=mu,
            loss_prob=0.20,
        )
        mu_results.append({
            "mu": mu,
            "fedprox_accuracy": round(float(m_res["metrics"]["accuracy"]), 2),
            "worst_farm_accuracy": round(float(m_res["metrics"]["worst_farm"]), 2),
        })

    best_dp_lr = max(dp_lr_results, key=lambda r: r["fedprox_dp_s2_accuracy"])["lr"]
    best_mu = max(mu_results, key=lambda r: r["fedprox_accuracy"])["mu"]

    log = {
        "validation_seed": val_seed,
        "rounds": rounds,
        "elapsed_seconds": round(time.time() - t0, 2),
        "selected": {
            "nonprivate_lr": best_nonprivate_lr,
            "dp_lr": best_dp_lr,
            "best_mu_on_val_seed": best_mu,
            "paper_default_nonprivate_lr": 0.05,
            "paper_default_dp_lr": 0.40,
            "paper_default_mu": 0.50,
        },
        "nonprivate_lr_grid": nonprivate_lr_results,
        "dp_lr_grid": dp_lr_results,
        "mu_grid": mu_results,
    }

    with open(TUNING_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)

    return log


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    log = run_tuning()
    print(f"Saved tuning log to {TUNING_LOG_PATH} in {log['elapsed_seconds']}s")
    print("Selected on seed=100:", log["selected"])


if __name__ == "__main__":
    main()
