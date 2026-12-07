"""
Federated learning CLIENT = one farm.

Each client:
  1. downloads the current global model from the server,
  2. tests it on its OWN test data and reports only accuracy numbers,
  3. trains it on its OWN training data (stays on this machine),
  4. uploads only the new weights (451 numbers) - never the raw data.

Run one farm by hand:
    python -m federated.fl_client --farm-id 0
"""
import argparse
import json
import time
import urllib.error
import urllib.request

import numpy as np

from federated.fl_core import (IrrigationMLP, _train_farm_dp, _train_farm_nonprivate,
                               compute_privacy_budget, macro_f1_score, make_federation)


def call(method, url, payload=None, retries=120, wait=0.5, token=None):
    """Small HTTP helper (standard library only). Retries while the server is starting."""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-FL-Token"] = token
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, data=body, method=method, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:      # 409 = stale round; >=500 retried
            raw = exc.read().decode("utf-8", errors="replace")
            if exc.code >= 500:
                last = exc
                time.sleep(wait)
                continue
            try:
                data = json.loads(raw or "{}")
            except ValueError:
                data = {"status": "error", "message": raw}
            return exc.code, data
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            last = exc
            time.sleep(wait)
    raise SystemExit(f"[client] cannot reach server: {last}")


def main():
    p = argparse.ArgumentParser(description="Federated learning client (one farm)")
    p.add_argument("--farm-id", type=int, required=True, help="0-9 Clay, 10-19 Loam, 20-29 Sand (or custom ID with --data-csv)")
    p.add_argument("--server", default="http://127.0.0.1:5001")
    p.add_argument("--data-seed", type=int, default=0, help="must be the same for all synthetic farms")
    p.add_argument("--data-csv", default=None, help="optional path to real local farm CSV file")
    p.add_argument("--soil-type", default="Real-CSV", help="soil label when using --data-csv")
    p.add_argument("--token", default=None, help="optional X-FL-Token matching server --client-token")
    a = p.parse_args()

    if a.data_csv:
        from federated.real_dataset import load_farm_csv
        farm = load_farm_csv(a.data_csv, farm_id=a.farm_id, soil_type=a.soil_type, seed=a.data_seed)
    else:
        farm = make_federation(seed=a.data_seed)[a.farm_id]   # this farm's private data
    cid = f"farm-{a.farm_id}"
    total_dp_steps = 0
    last_version = -1

    while True:
        _, g = call("GET", f"{a.server}/global", token=a.token)
        version, cfg = g["version"], g["config"]
        if version == last_version:                      # already did this round, wait for others
            time.sleep(0.4)
            continue
        weights = np.asarray(g["weights"], dtype=np.float64)

        # --- evaluate the received global model on this farm's own test data
        model = IrrigationMLP(seed=0)
        model.set_weights(weights)
        pred = model.predict(farm.X_test)
        acc = float(np.mean(pred == farm.y_test))
        f1 = float(macro_f1_score(farm.y_test, pred))
        call("POST", f"{a.server}/eval", {
            "client_id": cid, "version": version, "accuracy": acc, "macro_f1": f1,
            "num_test": int(len(farm.y_test)), "soil": farm.soil_type}, token=a.token)
        print(f"[{cid}] model v{version}: local test accuracy {acc*100:.1f}%", flush=True)

        if g["done"]:
            break

        # --- train locally (data never leaves this process)
        rng = np.random.default_rng(cfg["seed"] * 100003 + a.farm_id * 1009 + version)
        epochs = int(rng.integers(1, 5))
        eps = None
        if cfg["sigma"] > 0:
            new_w, steps = _train_farm_dp(weights, farm, epochs, cfg["batch_size"], cfg["lr"],
                                          cfg["mu"], cfg["clip_norm"], cfg["sigma"], rng)
            total_dp_steps += steps
            q = min(1.0, cfg["batch_size"] / float(len(farm.y_train)))
            eps = float(compute_privacy_budget(q, cfg["sigma"], total_dp_steps, delta=cfg["delta"]))
        else:
            new_w, _ = _train_farm_nonprivate(weights, farm, epochs, cfg["batch_size"], cfg["lr"],
                                              cfg["mu"], rng)

        # --- upload only the weights
        status, _ = call("POST", f"{a.server}/update", {
            "client_id": cid, "version": version, "weights": new_w.tolist(),
            "num_samples": int(len(farm.y_train)), "epsilon": eps, "local_epochs": epochs}, token=a.token)
        if status == 409:
            print(f"[{cid}] round already closed, syncing again", flush=True)
        last_version = version

    print(f"[{cid}] finished", flush=True)


if __name__ == "__main__":
    main()
