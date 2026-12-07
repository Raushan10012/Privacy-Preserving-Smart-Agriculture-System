"""
Federated learning SERVER (real network version).

What it does
------------
* Keeps the global irrigation model.
* Each round it waits for farm clients to send their locally trained weights.
* Averages them (FedAvg, weighted by the number of training samples).
* Saves the newest global model to  federated/models/irrigation_global.npy
  and a progress file  federated/models/status.json  (the website reads these).

The server never sees any farm's raw data - only model weights.

Run (normally you use run_demo.py instead):
    python -m federated.fl_server --clients 9 --rounds 20
"""
import argparse
import json
import math
import os
import threading
import time

import numpy as np
from flask import Flask, jsonify, request

from federated.fl_core import MLP_PARAM_COUNT, IrrigationMLP

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")


def _atomic_replace(src: str, dst: str, retries: int = 15) -> None:
    """Replace dst with src atomically, retrying transient Windows file-lock errors."""
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


class FLServer:
    def __init__(self, num_clients, rounds, min_clients=None, round_timeout=60.0,
                 mu=0.0, sigma=0.0, clip_norm=1.0, lr=None, batch_size=32,
                 delta=1e-5, seed=0, model_dir=MODEL_DIR):
        self.num_clients = int(num_clients)
        self.rounds = int(rounds)
        self.min_clients = int(min_clients or num_clients)
        self.round_timeout = float(round_timeout)
        self.model_dir = model_dir
        self.cfg = {
            "mu": float(mu),
            "sigma": float(sigma),
            "clip_norm": float(clip_norm),
            "lr": float(lr) if lr is not None else (0.4 if sigma > 0 else 0.05),
            "batch_size": int(batch_size),
            "delta": float(delta),
            "seed": int(seed),
            "rounds": self.rounds,
        }
        self.lock = threading.Lock()
        self.weights = IrrigationMLP(seed=seed).get_weights().astype(np.float64)
        self.version = 0              # number of completed aggregation rounds
        self.done = False
        self.updates = {}             # client_id -> (weights, n_samples)
        self.evals = {}               # version -> {client_id: (accuracy, macro_f1, n_test)}
        self.clients = {}             # client_id -> info shown on the website
        self.round_started = time.time()
        self.started_at = time.time()
        os.makedirs(self.model_dir, exist_ok=True)
        self._save()

    # ---------- core logic ----------
    def _aggregate(self):
        """FedAvg: weighted average of the received client weights. Call with lock held."""
        total = float(sum(n for _, n in self.updates.values()))
        agg = np.zeros(MLP_PARAM_COUNT, dtype=np.float64)
        for w, n in self.updates.values():
            agg += (n / total) * w
        self.weights = agg
        self.version += 1
        self.updates = {}
        self.round_started = time.time()
        if self.version >= self.rounds:
            self.done = True
        self._save()

    def _history(self):
        out = []
        for v in sorted(self.evals):
            reports = self.evals[v]
            n = sum(r[2] for r in reports.values())
            if n == 0:
                continue
            out.append({
                "version": v,
                "accuracy": round(sum(r[0] * r[2] for r in reports.values()) / n * 100, 2),
                "macro_f1": round(sum(r[1] * r[2] for r in reports.values()) / n * 100, 2),
                "clients_reported": len(reports),
            })
        return out

    def status(self):
        return {
            "model_version": self.version,
            "rounds_total": self.rounds,
            "finished": self.done,
            "waiting_for_clients": max(0, self.num_clients - len(self.updates)),
            "history": self._history(),
            "clients": self.clients,
            "config": self.cfg,
            "num_clients_expected": self.num_clients,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _save(self, save_weights: bool = True):
        """Write model + status atomically so the website never reads half a file."""
        if save_weights:
            tmp_npy = os.path.join(self.model_dir, "irrigation_global.tmp.npy")
            with open(tmp_npy, "wb") as f:
                np.save(f, self.weights)
            _atomic_replace(tmp_npy, os.path.join(self.model_dir, "irrigation_global.npy"))
        tmp_json = os.path.join(self.model_dir, "status.tmp.json")
        with open(tmp_json, "w", encoding="utf-8") as f:
            json.dump(self.status(), f, indent=2)
        _atomic_replace(tmp_json, os.path.join(self.model_dir, "status.json"))

    def watchdog(self):
        """If a farm is offline, aggregate after the timeout with the farms that did report."""
        while True:
            time.sleep(1.0)
            with self.lock:
                if self.done:
                    return
                if (self.updates
                        and len(self.updates) >= self.min_clients
                        and time.time() - self.round_started > self.round_timeout):
                    self._aggregate()


def create_app(server: FLServer, client_token: str | None = None) -> Flask:
    import hmac
    app = Flask(__name__)

    def _authorized() -> bool:
        if not client_token:
            return True
        provided = (request.headers.get("X-FL-Token") or "").strip()
        return bool(provided) and hmac.compare_digest(provided, client_token)

    @app.get("/global")
    def get_global():
        if not _authorized():
            return jsonify({"status": "error", "message": "invalid client token"}), 401
        with server.lock:
            return jsonify({
                "version": server.version,
                "done": server.done,
                "weights": server.weights.tolist(),
                "config": server.cfg,
            })

    @app.post("/update")
    def post_update():
        if not _authorized():
            return jsonify({"status": "error", "message": "invalid client token"}), 401
        data = request.get_json(silent=True) or {}
        try:
            cid = str(data["client_id"])
            version = int(data["version"])
            n = int(data["num_samples"])
            w = np.asarray(data["weights"], dtype=np.float64)
        except (KeyError, TypeError, ValueError):
            return jsonify({"status": "error", "message": "bad update"}), 400
        if w.shape != (MLP_PARAM_COUNT,) or not np.all(np.isfinite(w)) or n <= 0:
            return jsonify({"status": "error", "message": "invalid weights"}), 400
        with server.lock:
            if server.done or version != server.version:
                return jsonify({"status": "stale", "version": server.version}), 409
            server.updates[cid] = (w, n)
            info = server.clients.setdefault(cid, {})
            info.update({"last_round": version + 1, "epsilon": data.get("epsilon"),
                         "local_epochs": data.get("local_epochs")})
            if len(server.updates) >= server.num_clients:
                server._aggregate()
            else:
                server._save(save_weights=False)
            return jsonify({"status": "ok", "version": server.version})

    @app.post("/eval")
    def post_eval():
        if not _authorized():
            return jsonify({"status": "error", "message": "invalid client token"}), 401
        data = request.get_json(silent=True) or {}
        try:
            cid = str(data["client_id"])
            version = int(data["version"])
            acc = float(data["accuracy"])
            f1 = float(data["macro_f1"])
            n = int(data["num_test"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"status": "error", "message": "bad eval"}), 400
        if not (math.isfinite(acc) and math.isfinite(f1)) or n <= 0:
            return jsonify({"status": "error", "message": "invalid eval metrics"}), 400
        with server.lock:
            server.evals.setdefault(version, {})[cid] = (acc, f1, n)
            server.clients.setdefault(cid, {})["soil"] = data.get("soil")
            server._save(save_weights=False)
        return jsonify({"status": "ok"})

    @app.get("/status")
    def get_status():
        with server.lock:
            return jsonify(server.status())

    return app


def main():
    p = argparse.ArgumentParser(description="Federated learning server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5001)
    p.add_argument("--clients", type=int, default=9, help="number of farms expected each round")
    p.add_argument("--min-clients", type=int, default=None, help="aggregate after timeout if at least this many reported")
    p.add_argument("--round-timeout", type=float, default=60.0)
    p.add_argument("--rounds", type=int, default=20)
    p.add_argument("--mu", type=float, default=0.0, help="FedProx strength (0 = plain FedAvg)")
    p.add_argument("--sigma", type=float, default=0.0, help="DP noise multiplier (0 = no DP)")
    p.add_argument("--clip-norm", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--client-token", default=None, help="optional X-FL-Token required from clients")
    a = p.parse_args()

    server = FLServer(a.clients, a.rounds, a.min_clients, a.round_timeout,
                      a.mu, a.sigma, a.clip_norm, seed=a.seed)
    threading.Thread(target=server.watchdog, daemon=True).start()
    print(f"[server] waiting for {a.clients} farms on http://{a.host}:{a.port}  "
          f"(rounds={a.rounds}, mu={a.mu}, sigma={a.sigma})", flush=True)
    create_app(server, client_token=a.client_token).run(host=a.host, port=a.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
