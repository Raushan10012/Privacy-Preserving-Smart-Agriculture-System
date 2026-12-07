"""
ONE-COMMAND demo: starts the server and several farm clients as separate
processes on your computer, runs federated learning, and saves the final model.

    python -m federated.run_demo
    python -m federated.run_demo --rounds 30 --mu 0.1
    python -m federated.run_demo --sigma 1.0          # with differential privacy
    python -m federated.run_demo --all-farms           # all 30 farms
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rounds", type=int, default=20)
    p.add_argument("--mu", type=float, default=0.0, help="FedProx strength")
    p.add_argument("--sigma", type=float, default=0.0, help="DP noise multiplier")
    p.add_argument("--port", type=int, default=5001)
    p.add_argument("--all-farms", action="store_true", help="use all 30 farms")
    a = p.parse_args()

    farm_ids = list(range(30)) if a.all_farms else [0, 1, 2, 10, 11, 12, 20, 21, 22]
    url = f"http://127.0.0.1:{a.port}"

    server = subprocess.Popen([sys.executable, "-m", "federated.fl_server",
                               "--clients", str(len(farm_ids)), "--rounds", str(a.rounds),
                               "--mu", str(a.mu), "--sigma", str(a.sigma), "--port", str(a.port)])
    clients = []
    try:
        for fid in farm_ids:
            clients.append(subprocess.Popen([sys.executable, "-m", "federated.fl_client",
                                             "--farm-id", str(fid), "--server", url],
                                            stdout=subprocess.DEVNULL))
        start = time.time()
        while True:
            time.sleep(2)
            if server.poll() is not None:
                raise RuntimeError(f"Federated server exited early with code {server.returncode}")
            failed = [c.returncode for c in clients if c.poll() not in (None, 0)]
            if failed:
                raise RuntimeError(f"Federated client process exited unexpectedly (code {failed[0]})")
            try:
                with urllib.request.urlopen(f"{url}/status", timeout=5) as r:
                    s = json.loads(r.read())
            except Exception:
                continue
            hist = s["history"]
            if hist:
                last = hist[-1]
                print(f"model v{last['version']:>3}/{a.rounds}  accuracy {last['accuracy']:.2f}%  "
                      f"macro-F1 {last['macro_f1']:.2f}%  ({time.time()-start:.0f}s)", flush=True)
            if s["finished"] and hist and hist[-1]["version"] == a.rounds:
                break
        for c in clients:
            c.wait(timeout=30)
        print("\nDONE. Final model saved to federated/models/irrigation_global.npy")
        print("Progress saved to federated/models/status.json")
    finally:
        for c in clients:
            if c.poll() is None:
                c.terminate()
        for c in clients:
            try:
                c.wait(timeout=5)
            except subprocess.TimeoutExpired:
                c.kill()
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
