"""
Run the full seeded Federated Learning & Differential Privacy benchmark
from the SmartAgri research paper and write `federated/results.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Dict, List

import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from federated.fl_core import (
    FEATURE_NAMES,
    IRRIGATION_LABELS,
    MLP_BYTES_FLOAT32,
    MLP_PARAM_COUNT,
    SOIL_PROFILES,
    communication_curve,
    evaluate_model,
    finetune_on_farm,
    gradient_leakage_test,
    make_federation,
    membership_inference_auc,
    paired_ttest,
    train_centralised,
    train_federated,
    train_local_only,
)

RESULTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")


def _mean_std(values: List[float]) -> Dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 2),
        "std": round(float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0, 2),
    }


def _rounds_to_threshold(curve: List[float], threshold: float = 60.0) -> int | None:
    for idx, val in enumerate(curve, start=1):
        if val >= threshold:
            return idx
    return None


def run_all(num_seeds: int = 10, rounds: int = 40) -> Dict[str, object]:
    t0 = time.time()
    seeds = list(range(num_seeds))

    method_specs = [
        {"key": "centralised", "label": "Centralised"},
        {"key": "fedavg_iid", "label": "FedAvg (IID)", "mu": 0.0, "dp_sigma": None, "iid": True},
        {"key": "fedavg", "label": "FedAvg (non-IID)", "mu": 0.0, "dp_sigma": None, "iid": False},
        {"key": "fedprox", "label": "FedProx (mu=0.5)", "mu": 0.5, "dp_sigma": None, "iid": False},
        {"key": "fedprox_dp_s1", "label": "FedProx + DP, sigma=1", "mu": 0.5, "dp_sigma": 1.0, "iid": False},
        {"key": "fedprox_dp_s2", "label": "FedProx + DP, sigma=2", "mu": 0.5, "dp_sigma": 2.0, "iid": False},
        {"key": "fedprox_dp_s4", "label": "FedProx + DP, sigma=4", "mu": 0.5, "dp_sigma": 4.0, "iid": False},
    ]

    acc_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}
    f1_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}
    worst_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}
    eps_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}
    max_eps_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}
    soil_by_method: Dict[str, Dict[str, List[float]]] = {
        m["key"]: {s: [] for s in SOIL_PROFILES} for m in method_specs
    }
    curves_by_method: Dict[str, List[List[float]]] = {m["key"]: [] for m in method_specs}
    mia_by_method: Dict[str, List[float]] = {m["key"]: [] for m in method_specs}

    local_own_accs: List[float] = []
    local_pooled_accs: List[float] = []
    local_matched_own_accs: List[float] = []
    local_matched_pooled_accs: List[float] = []
    local_mia_aucs: List[float] = []

    ft_fedprox_accs: List[float] = []
    ft_fedprox_worst: List[float] = []
    ft_dp_accs: List[float] = []

    leak_plain: List[float] = []
    leak_dp: List[float] = []

    sample_dp_weights: List[float] = []

    for seed in seeds:
        farms = make_federation(seed=seed, iid=False)
        iid_farms = make_federation(seed=seed, iid=True)
        X_train_pool = np.vstack([f.X_train for f in farms])
        y_train_pool = np.concatenate([f.y_train for f in farms])
        X_test_pool = np.vstack([f.X_test for f in farms])
        y_test_pool = np.concatenate([f.y_test for f in farms])

        # Centralised
        c_model, c_hist = train_centralised(farms, seed=seed, epochs=rounds)
        c_eval = evaluate_model(c_model, farms)
        acc_by_method["centralised"].append(c_eval["accuracy"])
        f1_by_method["centralised"].append(c_eval["macro_f1"])
        worst_by_method["centralised"].append(c_eval["worst_farm"])
        for s in SOIL_PROFILES:
            soil_by_method["centralised"][s].append(c_eval["per_soil"][s])
        curves_by_method["centralised"].append(c_hist)
        mia_by_method["centralised"].append(
            membership_inference_auc(c_model, X_train_pool, y_train_pool, X_test_pool, y_test_pool)
        )

        # Local-only (40 epochs = 1x rounds; 105 epochs = equal local-step budget to 40 FL rounds + 5 FT epochs)
        local_res = train_local_only(farms, seed=seed, epochs=rounds)
        local_own_accs.append(local_res["own_accuracy"])
        local_pooled_accs.append(local_res["pooled_accuracy"])
        farm_aucs = [
            membership_inference_auc(m, f.X_train, f.y_train, f.X_test, f.y_test)
            for m, f in zip(local_res["models"], farms)
        ]
        local_mia_aucs.append(float(np.mean(farm_aucs)))

        local_matched_res = train_local_only(farms, seed=seed, epochs=105)
        local_matched_own_accs.append(local_matched_res["own_accuracy"])
        local_matched_pooled_accs.append(local_matched_res["pooled_accuracy"])

        # Federated variants
        for spec in method_specs[1:]:
            k = spec["key"]
            target_farms = iid_farms if spec.get("iid") else farms
            fed = train_federated(
                target_farms,
                seed=seed,
                rounds=rounds,
                mu=spec["mu"],
                loss_prob=0.20,
                dp_sigma=spec["dp_sigma"],
            )
            ev = fed["metrics"]
            acc_by_method[k].append(ev["accuracy"])
            f1_by_method[k].append(ev["macro_f1"])
            worst_by_method[k].append(ev["worst_farm"])
            for s in SOIL_PROFILES:
                soil_by_method[k][s].append(ev["per_soil"][s] if s in ev["per_soil"] else ev["accuracy"])
            curves_by_method[k].append(fed["round_accuracies"])
            if fed["mean_epsilon"] is not None:
                eps_by_method[k].append(fed["mean_epsilon"])
                max_eps_by_method[k].append(fed["max_epsilon"])
            X_tr_ev = np.vstack([f.X_train for f in target_farms])
            y_tr_ev = np.concatenate([f.y_train for f in target_farms])
            X_te_ev = np.vstack([f.X_test for f in target_farms])
            y_te_ev = np.concatenate([f.y_test for f in target_farms])
            mia_by_method[k].append(
                membership_inference_auc(fed["model"], X_tr_ev, y_tr_ev, X_te_ev, y_te_ev)
            )

            if k == "fedprox":
                ft = finetune_on_farm(fed["model"], farms, seed=seed, epochs=5)
                ft_fedprox_accs.append(ft["mean_accuracy"])
                ft_fedprox_worst.append(ft["worst_farm"])
            elif k == "fedprox_dp_s2":
                ft_dp = finetune_on_farm(fed["model"], farms, seed=seed, epochs=5)
                ft_dp_accs.append(ft_dp["mean_accuracy"])
                if seed == 0:
                    sample_dp_weights = [round(float(w), 6) for w in fed["model"].get_weights()]

        # Gradient leakage test (300 trials per seed)
        leak = gradient_leakage_test(farms, seed=seed, trials=300, clip_norm=1.0, sigma=2.0)
        leak_plain.append(leak["plain_median_rho"])
        leak_dp.append(leak["dp_median_rho"])

    # Uplink loss sweep across ALL seeds (0..num_seeds-1)
    loss_probs = [0.0, 0.2, 0.4, 0.6]
    loss_sweep: Dict[str, List[Dict[str, float]]] = {"fedavg": [], "fedprox": [], "fedprox_dp_s2": []}
    for p_loss in loss_probs:
        fa_vals, fp_vals, dp_vals = [], [], []
        for seed in seeds:
            farms = make_federation(seed=seed)
            fa_vals.append(train_federated(farms, seed=seed, rounds=rounds, mu=0.0, loss_prob=p_loss)["metrics"]["accuracy"])
            fp_vals.append(train_federated(farms, seed=seed, rounds=rounds, mu=0.5, loss_prob=p_loss)["metrics"]["accuracy"])
            dp_vals.append(train_federated(farms, seed=seed, rounds=rounds, mu=0.5, loss_prob=p_loss, dp_sigma=2.0)["metrics"]["accuracy"])
        loss_sweep["fedavg"].append({"loss_prob": p_loss, **_mean_std(fa_vals)})
        loss_sweep["fedprox"].append({"loss_prob": p_loss, **_mean_std(fp_vals)})
        loss_sweep["fedprox_dp_s2"].append({"loss_prob": p_loss, **_mean_std(dp_vals)})

    # Proximal weight mu ablation across ALL seeds (20% loss)
    mu_values = [0.0, 0.01, 0.1, 0.5, 1.0, 2.0]
    mu_ablation = []
    for mu_val in mu_values:
        vals = []
        for seed in seeds:
            farms = make_federation(seed=seed)
            vals.append(train_federated(farms, seed=seed, rounds=rounds, mu=mu_val, loss_prob=0.20)["metrics"]["accuracy"])
        mu_ablation.append({"mu": mu_val, **_mean_std(vals)})

    convergence = {}
    for spec in method_specs:
        k = spec["key"]
        arr = np.asarray(curves_by_method[k], dtype=np.float64)
        mean_curve = [round(float(v), 2) for v in np.mean(arr, axis=0)]
        std_curve = [round(float(v), 2) for v in np.std(arr, axis=0, ddof=1)] if len(arr) > 1 else [0.0] * rounds
        convergence[k] = {
            "label": spec["label"],
            "mean": mean_curve,
            "std": std_curve,
            "rounds_to_60": _rounds_to_threshold(mean_curve, 60.0),
        }

    # Build summary tables
    summary_table = []
    for spec in method_specs:
        k = spec["key"]
        summary_table.append({
            "key": k,
            "method": spec["label"],
            "iid": bool(spec.get("iid", False)),
            "accuracy": _mean_std(acc_by_method[k]),
            "macro_f1": _mean_std(f1_by_method[k]),
            "worst_farm": _mean_std(worst_by_method[k]),
            "rounds_to_60": convergence[k]["rounds_to_60"],
            "epsilon_mean": round(float(np.mean(eps_by_method[k])), 2) if eps_by_method[k] else None,
            "epsilon_max": round(float(np.max(max_eps_by_method[k])), 2) if max_eps_by_method[k] else None,
            "per_soil": {
                s: round(float(np.mean(soil_by_method[k][s])), 1)
                for s in SOIL_PROFILES
            } if not spec.get("iid") else {"Mixed": _mean_std(acc_by_method[k])["mean"]},
        })

    results = {
        "metadata": {
            "title": "Privacy-Preserving Smart Agriculture System Using Federated Learning",
            "seeds": num_seeds,
            "ablation_seeds": len(seeds),
            "rounds": rounds,
            "farms": 30,
            "soil_types": list(SOIL_PROFILES.keys()),
            "model": {
                "architecture": "10-32-3 MLP (ReLU)",
                "parameters": MLP_PARAM_COUNT,
                "bytes_float32": MLP_BYTES_FLOAT32,
                "features": list(FEATURE_NAMES),
                "classes": list(IRRIGATION_LABELS),
            },
            "delta": 1e-5,
            "main_loss_prob": 0.20,
            "elapsed_seconds": round(time.time() - t0, 2),
        },
        "summary_table": summary_table,
        "personalisation": {
            "local_only_own": _mean_std(local_own_accs),
            "local_only_pooled": _mean_std(local_pooled_accs),
            "local_only_matched_epochs": 105,
            "local_only_matched_own": _mean_std(local_matched_own_accs),
            "local_only_matched_pooled": _mean_std(local_matched_pooled_accs),
            "fedprox_finetuned": _mean_std(ft_fedprox_accs),
            "fedprox_finetuned_worst": _mean_std(ft_fedprox_worst),
            "fedprox_dp_s2_finetuned": _mean_std(ft_dp_accs),
        },
        "statistical_tests": {
            "fedavg_vs_centralised": paired_ttest(acc_by_method["centralised"], acc_by_method["fedavg"]),
            "fedavg_iid_vs_noniid": paired_ttest(acc_by_method["fedavg_iid"], acc_by_method["fedavg"]),
            "fedprox_vs_fedavg": paired_ttest(acc_by_method["fedprox"], acc_by_method["fedavg"]),
            "fedprox_dp_s2_vs_fedprox": paired_ttest(acc_by_method["fedprox"], acc_by_method["fedprox_dp_s2"]),
            "finetuned_vs_local_only": paired_ttest(ft_fedprox_accs, local_own_accs),
            "finetuned_vs_local_matched": paired_ttest(ft_fedprox_accs, local_matched_own_accs),
        },
        "privacy_attacks": [
            {"test": "Membership AUC, centralised", "metric": "AUC", "value": round(float(np.mean(mia_by_method["centralised"])), 3)},
            {"test": "Membership AUC, local-only", "metric": "AUC", "value": round(float(np.mean(local_mia_aucs)), 3)},
            {"test": "Membership AUC, FedAvg", "metric": "AUC", "value": round(float(np.mean(mia_by_method["fedavg"])), 3)},
            {"test": "Membership AUC, FedProx", "metric": "AUC", "value": round(float(np.mean(mia_by_method["fedprox"])), 3)},
            {"test": "Membership AUC, FedProx + DP σ=2", "metric": "AUC", "value": round(float(np.mean(mia_by_method["fedprox_dp_s2"])), 3)},
            {"test": "Gradient leakage, plain single-example", "metric": "median ρ", "value": round(float(np.median(leak_plain)), 3)},
            {"test": "Gradient leakage, clip + noise σ=2", "metric": "median ρ", "value": round(float(np.median(leak_dp)), 3)},
        ],
        "convergence": convergence,
        "uplink_loss_sweep": loss_sweep,
        "mu_ablation": mu_ablation,
        "communication_curve": communication_curve(rounds=rounds, channels=10, days=120),
        "global_dp_model_weights": sample_dp_weights,
    }

    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    return results


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Run SmartAgri Federated Learning experiments.")
    parser.add_argument("--seeds", type=int, default=10, help="Number of random seeds (default: 10)")
    parser.add_argument("--rounds", type=int, default=40, help="Communication rounds (default: 40)")
    args = parser.parse_args()

    res = run_all(num_seeds=args.seeds, rounds=args.rounds)
    print(f"Saved results to {RESULTS_PATH} in {res['metadata']['elapsed_seconds']}s")
    for row in res["summary_table"]:
        eps = f"eps={row['epsilon_mean']}" if row["epsilon_mean"] is not None else "eps=-"
        print(f"  {row['method']:20s} | Acc={row['accuracy']['mean']:5.1f}% ± {row['accuracy']['std']:4.1f} | F1={row['macro_f1']['mean']:5.1f}% | Worst={row['worst_farm']['mean']:5.1f}% | {eps}")


if __name__ == "__main__":
    main()
