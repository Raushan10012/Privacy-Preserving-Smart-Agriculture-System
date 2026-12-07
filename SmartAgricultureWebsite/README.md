# SmartAgri — Federated Irrigation Learning & IoT Monitoring Platform

A precision agriculture prototype combining:
1. **Differential-privacy-accounted Federated Learning (`federated/`)**: 30-farm synthetic irrigation-need classifier (`10-32-3` ReLU MLP, 451 parameters) comparing Centralised pooling, `FedAvg` (IID control & non-IID soil partitions), `FedProx`, `FedProx + DP-SGD` with an exact sampled-Gaussian Rényi DP accountant ($\delta = 10^{-5}$), 0–60% random uplink drops, and personalisation baselines.
2. **Consolidated Flask Web Platform (`backend/` + HTML/JS)**: Hardware node management, HTTP sensor ingestion with strict input validation, live telemetry wired to the trained `10-32-3` MLP advisory (`/api/federated/predict`), QR mobile camera bridge, FL benchmark dashboard, and an unvalidated RGB colour-ratio leaf screening heuristic.

## Project Structure

- `federated/fl_core.py` — Dataset generator (`make_federation`, IID & non-IID), `10-32-3` MLP with per-example clipping, FedAvg/FedProx/DP-SGD trainers, RDP accountant, attack probes, communication accounting, paired t-tests.
- `federated/tune_hyperparams.py` — Validation-seed (`seed=100`) hyperparameter grid search writing `federated/tuning_log.json`.
- `federated/run_experiments.py` — 10-seed benchmark (`seeds 0..9`) writing `federated/results.json`.
- `federated/make_figures.py` — Generates `federated/figures/fig2_convergence.png`, `fig3_privacy_tradeoff.png`, `fig4_uplink_loss.png`, `fig5_communication.png` directly from `federated/results.json`.
- `federated/tests/` — Automated `unittest` suite (11 FL/RDP/IID unit tests + 4 Flask API/auth/validation tests).
- `backend/` — Consolidated Flask server (`app.py`, `auth.py`, `config.py`, `database.py`, `routes/`).
- `.env.example` — Environment configuration template (`FLASK_HOST`, `FLASK_PORT`, `FLASK_DEBUG`, `SMART_AGRI_API_KEY`, `CORS_ORIGINS`).

## Installation

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set a strong `SMART_AGRI_API_KEY`:

```bash
copy .env.example .env
```

## Exact Run Steps

### 1. Run the Automated Test Suite (15 tests)

```bash
python -m unittest discover -s federated/tests -v
```

### 2. Re-run Hyperparameter Tuning, 10-Seed Benchmark & Figures

```bash
python -m federated.tune_hyperparams
python -m federated.run_experiments --seeds 10 --rounds 40
python -m federated.make_figures
```

### 3. Start the Unified Web & API Server

```bash
python -m backend.app
```

Open `http://127.0.0.1:5000/index.html` in your browser (or launch `start_server.bat` on Windows).

To use write actions, sensor ingestion (`POST /api/sensors/ingest`), or FL inference (`POST /api/federated/predict`), open the top-right **Profile** icon in the dashboard and enter your `SMART_AGRI_API_KEY` from `.env`, or pass the `X-API-Key` header in HTTP requests.

## Scope & Limitations

- The federated benchmark uses synthetic agronomic data (`fl_core.make_federation`), not physical multi-farm telemetry.
- Seeded devices (`DEV-ESP32-01`, `DEV-RPI-02`) are demo records; live hardware ingestion uses authenticated HTTP `POST /api/sensors/ingest` (MQTT topics shown in the UI are optional/demo references only).
- Cumulative privacy budgets $\varepsilon \approx 5.7\text{–}41.1$ ($\delta = 10^{-5}$) offer weak-to-moderate formal guarantees rather than unconditional privacy preservation.
- The leaf scanner uses an unvalidated RGB colour-ratio heuristic reporting measured stressed-pixel ratios and an agronomist disclaimer; it is not a trained clinical classifier.
