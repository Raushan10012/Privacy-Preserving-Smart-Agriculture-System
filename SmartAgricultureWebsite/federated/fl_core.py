"""
Privacy-Preserving Federated Learning Core (Plain NumPy).

Implements:
- 30-farm, 3-soil non-IID synthetic agricultural federation (`make_federation`)
- 10-32-3 ReLU MLP (`IrrigationMLP`, 451 float32 parameters = 1,804 bytes)
- Centralised, Local-only, FedAvg, FedProx, and FedProx + DP-SGD training
- Exact per-example gradient clipping & sampled-Gaussian Rényi DP (RDP) accounting
- Lossy rural uplink simulation, 5-epoch on-farm personalisation,
  membership-inference AUC, analytical gradient-leakage test, and uplink byte accounting.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

FEATURE_NAMES: Tuple[str, ...] = (
    "soil_moisture",
    "moisture_trend_24h",
    "soil_temp",
    "air_temp",
    "humidity",
    "forecast_rain",
    "soil_ec",
    "solar_radiation",
    "et0",
    "nitrogen_index",
)

IRRIGATION_LABELS: Tuple[str, ...] = ("None", "Light", "Heavy")

# 10*32 + 32 + 32*3 + 3 = 451 float32 parameters -> 1,804 bytes
INPUT_DIM = 10
HIDDEN_DIM = 32
NUM_CLASSES = 3
MLP_PARAM_COUNT = INPUT_DIM * HIDDEN_DIM + HIDDEN_DIM + HIDDEN_DIM * NUM_CLASSES + NUM_CLASSES
MLP_BYTES_FLOAT32 = MLP_PARAM_COUNT * 4

# Physical sensor normalization constants (zero label leakage across farms)
_FEAT_MEAN = np.array([0.24, 0.0, 22.0, 27.0, 58.0, 4.0, 1.13, 18.0, 4.5, 50.0], dtype=np.float64)
_FEAT_STD = np.array([0.11, 0.03, 5.0, 6.0, 16.0, 6.0, 0.60, 6.0, 1.8, 18.0], dtype=np.float64)

SOIL_PROFILES: Dict[str, Dict[str, float]] = {
    "Clay": {"field_capacity": 0.42, "wilting_point": 0.22, "ec_mean": 1.8, "farms": 10},
    "Loam": {"field_capacity": 0.32, "wilting_point": 0.15, "ec_mean": 1.1, "farms": 10},
    "Sandy": {"field_capacity": 0.20, "wilting_point": 0.07, "ec_mean": 0.5, "farms": 10},
}

DEFAULT_RDP_ORDERS = tuple(range(2, 129))


@dataclass
class FarmDataset:
    farm_id: int
    soil_type: str
    X_train: np.ndarray
    y_train: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray
    raw_train: np.ndarray
    raw_test: np.ndarray


def normalize_features(raw_X: np.ndarray) -> np.ndarray:
    """Standardize 10 raw agronomic features with fixed physical sensor scales."""
    return (np.asarray(raw_X, dtype=np.float64) - _FEAT_MEAN) / _FEAT_STD


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=1, keepdims=True)


def make_federation(seed: int = 0, n_test_per_farm: int = 100, iid: bool = False) -> List[FarmDataset]:
    """
    Generate a deterministic 30-farm, 3-soil federation.

    When `iid=False` (default), each farm holds a single soil type (10 Clay, 10 Loam, 10 Sandy)
    with 120-299 training samples and 100 held-out test samples.
    When `iid=True`, the identical samples are pooled and shuffled uniformly across the 30 farms
    with matching per-farm sample counts as an IID control.
    """
    rng = np.random.default_rng(seed)
    farms: List[FarmDataset] = []
    farm_idx = 0

    for soil_type, profile in SOIL_PROFILES.items():
        fc = profile["field_capacity"]
        wp = profile["wilting_point"]
        ec_mean = profile["ec_mean"]
        n_farms = int(profile["farms"])

        for _ in range(n_farms):
            n_train = int(rng.integers(120, 300))
            total_n = n_train + n_test_per_farm

            # Farm-level microclimate and management shifts (non-IID)
            temp_shift = rng.normal(0.0, 2.2)
            hum_shift = rng.normal(0.0, 6.0)
            moisture_habit = rng.normal(0.0, 0.08)
            ec_shift = rng.normal(0.0, 0.08)

            # Soil-specific volumetric moisture distribution inside [wp - 0.02, fc + 0.03]
            paw_frac = np.clip(rng.beta(2.1, 2.0, size=total_n) + moisture_habit, -0.08, 1.08)
            moisture = np.clip(wp + paw_frac * (fc - wp), 0.03, 0.52)

            trend_24h = rng.normal(-0.008, 0.022, size=total_n)
            soil_temp = np.clip(21.5 + temp_shift + rng.normal(0.0, 3.8, size=total_n), 8.0, 42.0)
            air_temp = np.clip(soil_temp + 4.5 + rng.normal(0.0, 2.5, size=total_n), 10.0, 46.0)
            humidity = np.clip(58.0 + hum_shift - 0.9 * (air_temp - 26.0) + rng.normal(0.0, 9.0, size=total_n), 18.0, 96.0)
            forecast_rain = np.where(
                rng.random(total_n) < 0.35,
                rng.exponential(7.5, size=total_n),
                rng.uniform(0.0, 1.2, size=total_n),
            )
            soil_ec = np.clip(ec_mean + ec_shift + 0.35 * (moisture - wp) + rng.normal(0.0, 0.16, size=total_n), 0.15, 3.2)
            solar_rad = np.clip(18.0 + 0.4 * (air_temp - 25.0) + rng.normal(0.0, 4.5, size=total_n), 4.0, 32.0)
            et0 = np.clip(1.6 + 0.11 * air_temp + 0.08 * solar_rad - 0.025 * humidity + rng.normal(0.0, 0.45, size=total_n), 0.8, 9.5)
            nitrogen = np.clip(50.0 + 8.0 * (ec_mean - 1.1) + rng.normal(0.0, 14.0, size=total_n), 12.0, 95.0)

            raw_X = np.column_stack([
                moisture,
                trend_24h,
                soil_temp,
                air_temp,
                humidity,
                forecast_rain,
                soil_ec,
                solar_rad,
                et0,
                nitrogen,
            ])

            # Agronomic latent water-deficit score -> 3 irrigation classes
            paw_ratio = (moisture - wp) / max(1e-6, (fc - wp))
            deficit_score = (
                1.35 * (0.58 - paw_ratio)
                + 0.14 * (et0 - 4.4)
                - 0.085 * forecast_rain
                - 3.8 * trend_24h
                + 0.012 * (air_temp - 26.0)
                + rng.normal(0.0, 0.16, size=total_n)
            )

            # Thresholds calibrated for ~51% None (0), ~27% Light (1), ~22% Heavy (2)
            y = np.zeros(total_n, dtype=np.int64)
            y[deficit_score >= 0.03] = 1
            y[deficit_score >= 0.40] = 2

            X_norm = normalize_features(raw_X)
            farms.append(
                FarmDataset(
                    farm_id=farm_idx,
                    soil_type=soil_type,
                    X_train=X_norm[:n_train],
                    y_train=y[:n_train],
                    X_test=X_norm[n_train:],
                    y_test=y[n_train:],
                    raw_train=raw_X[:n_train],
                    raw_test=raw_X[n_train:],
                )
            )
            farm_idx += 1

    if not iid:
        return farms

    # IID control: pool and shuffle the exact same samples across the 30 farms
    iid_rng = np.random.default_rng(seed + 9000)
    X_tr_all = np.vstack([f.X_train for f in farms])
    y_tr_all = np.concatenate([f.y_train for f in farms])
    raw_tr_all = np.vstack([f.raw_train for f in farms])
    tr_perm = iid_rng.permutation(len(y_tr_all))

    X_te_all = np.vstack([f.X_test for f in farms])
    y_te_all = np.concatenate([f.y_test for f in farms])
    raw_te_all = np.vstack([f.raw_test for f in farms])
    te_perm = iid_rng.permutation(len(y_te_all))

    iid_farms: List[FarmDataset] = []
    tr_off = 0
    te_off = 0
    for f in farms:
        ntr = len(f.y_train)
        nte = len(f.y_test)
        itr = tr_perm[tr_off : tr_off + ntr]
        ite = te_perm[te_off : te_off + nte]
        tr_off += ntr
        te_off += nte
        iid_farms.append(
            FarmDataset(
                farm_id=f.farm_id,
                soil_type="Mixed",
                X_train=X_tr_all[itr],
                y_train=y_tr_all[itr],
                X_test=X_te_all[ite],
                y_test=y_te_all[ite],
                raw_train=raw_tr_all[itr],
                raw_test=raw_te_all[ite],
            )
        )
    return iid_farms


class IrrigationMLP:
    """
    10 -> 32 (ReLU) -> 3 (Softmax) multilayer perceptron (451 parameters).
    """

    def __init__(self, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.W1 = rng.normal(0.0, math.sqrt(2.0 / INPUT_DIM), size=(INPUT_DIM, HIDDEN_DIM))
        self.b1 = np.zeros(HIDDEN_DIM, dtype=np.float64)
        self.W2 = rng.normal(0.0, math.sqrt(2.0 / HIDDEN_DIM), size=(HIDDEN_DIM, NUM_CLASSES))
        self.b2 = np.zeros(NUM_CLASSES, dtype=np.float64)

    def clone(self) -> "IrrigationMLP":
        copy_model = IrrigationMLP.__new__(IrrigationMLP)
        copy_model.W1 = self.W1.copy()
        copy_model.b1 = self.b1.copy()
        copy_model.W2 = self.W2.copy()
        copy_model.b2 = self.b2.copy()
        return copy_model

    def get_weights(self) -> np.ndarray:
        return np.concatenate([self.W1.ravel(), self.b1.ravel(), self.W2.ravel(), self.b2.ravel()])

    def set_weights(self, flat: np.ndarray) -> None:
        flat = np.asarray(flat, dtype=np.float64)
        if flat.shape != (MLP_PARAM_COUNT,):
            raise ValueError(f"Expected {MLP_PARAM_COUNT} weights, got {flat.shape}")
        idx = 0
        s1 = INPUT_DIM * HIDDEN_DIM
        self.W1 = flat[idx : idx + s1].reshape(INPUT_DIM, HIDDEN_DIM).copy()
        idx += s1
        self.b1 = flat[idx : idx + HIDDEN_DIM].copy()
        idx += HIDDEN_DIM
        s2 = HIDDEN_DIM * NUM_CLASSES
        self.W2 = flat[idx : idx + s2].reshape(HIDDEN_DIM, NUM_CLASSES).copy()
        idx += s2
        self.b2 = flat[idx : idx + NUM_CLASSES].copy()

    def forward(self, X: np.ndarray) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
        z1 = X @ self.W1 + self.b1
        h1 = np.maximum(0.0, z1)
        logits = h1 @ self.W2 + self.b2
        probs = _softmax(logits)
        return probs, {"X": X, "z1": z1, "h1": h1, "probs": probs}

    def predict(self, X: np.ndarray) -> np.ndarray:
        probs, _ = self.forward(X)
        return np.argmax(probs, axis=1)

    def per_example_losses(self, X: np.ndarray, y: np.ndarray) -> np.ndarray:
        probs, _ = self.forward(X)
        p_true = np.clip(probs[np.arange(len(y)), y], 1e-12, 1.0)
        return -np.log(p_true)

    def loss(self, X: np.ndarray, y: np.ndarray, ref_weights: Optional[np.ndarray] = None, mu: float = 0.0) -> float:
        ce = float(np.mean(self.per_example_losses(X, y)))
        if mu > 0.0 and ref_weights is not None:
            diff = self.get_weights() - ref_weights
            ce += 0.5 * mu * float(np.dot(diff, diff))
        return ce

    def batch_gradient(
        self,
        X: np.ndarray,
        y: np.ndarray,
        ref_weights: Optional[np.ndarray] = None,
        mu: float = 0.0,
    ) -> np.ndarray:
        """Mean cross-entropy gradient over batch, plus optional FedProx proximal term."""
        n = len(y)
        probs, cache = self.forward(X)
        delta2 = probs.copy()
        delta2[np.arange(n), y] -= 1.0
        delta2 /= n

        gW2 = cache["h1"].T @ delta2
        gb2 = np.sum(delta2, axis=0)
        delta1 = (delta2 @ self.W2.T) * (cache["z1"] > 0.0)
        gW1 = X.T @ delta1
        gb1 = np.sum(delta1, axis=0)

        grad = np.concatenate([gW1.ravel(), gb1.ravel(), gW2.ravel(), gb2.ravel()])
        if mu > 0.0 and ref_weights is not None:
            grad += mu * (self.get_weights() - ref_weights)
        return grad

    def per_example_gradients(self, X: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Exact per-example gradients of shape (n, MLP_PARAM_COUNT) for DP-SGD."""
        n = len(y)
        probs, cache = self.forward(X)
        delta2 = probs.copy()
        delta2[np.arange(n), y] -= 1.0  # (n, 3)

        h1 = cache["h1"]  # (n, 32)
        delta1 = (delta2 @ self.W2.T) * (cache["z1"] > 0.0)  # (n, 32)

        gW1 = np.einsum("ni,nj->nij", X, delta1).reshape(n, -1)
        gb1 = delta1
        gW2 = np.einsum("ni,nj->nij", h1, delta2).reshape(n, -1)
        gb2 = delta2
        return np.hstack([gW1, gb1, gW2, gb2])

    def clipped_summed_gradient(self, X: np.ndarray, y: np.ndarray, max_norm: float) -> np.ndarray:
        """Exact sum of per-example gradients clipped to L2 norm <= max_norm without materializing (n, 451)."""
        n = len(y)
        probs, cache = self.forward(X)
        delta2 = probs.copy()
        delta2[np.arange(n), y] -= 1.0  # (n, 3)

        h1 = cache["h1"]  # (n, 32)
        delta1 = (delta2 @ self.W2.T) * (cache["z1"] > 0.0)  # (n, 32)

        x_sq = np.sum(X * X, axis=1)
        h1_sq = np.sum(h1 * h1, axis=1)
        d1_sq = np.sum(delta1 * delta1, axis=1)
        d2_sq = np.sum(delta2 * delta2, axis=1)
        norms = np.sqrt(x_sq * d1_sq + d1_sq + h1_sq * d2_sq + d2_sq)
        scales = np.minimum(1.0, max_norm / np.maximum(norms, 1e-12))

        d1_scaled = delta1 * scales[:, None]
        d2_scaled = delta2 * scales[:, None]
        gW1 = X.T @ d1_scaled
        gb1 = np.sum(d1_scaled, axis=0)
        gW2 = h1.T @ d2_scaled
        gb2 = np.sum(d2_scaled, axis=0)
        return np.concatenate([gW1.ravel(), gb1.ravel(), gW2.ravel(), gb2.ravel()])


def clip_per_example_gradients(per_ex_grads: np.ndarray, max_norm: float) -> Tuple[np.ndarray, np.ndarray]:
    """Clip each row of `per_ex_grads` to L2 norm <= max_norm."""
    norms = np.linalg.norm(per_ex_grads, axis=1)
    scales = np.minimum(1.0, max_norm / np.maximum(norms, 1e-12))
    clipped = per_ex_grads * scales[:, None]
    return clipped, norms


# =========================================================
# Rényi Differential Privacy (RDP) Accountant
# =========================================================

_RDP_CACHE: Dict[Tuple[float, float, Tuple[int, ...]], List[float]] = {}


def _logsumexp(values: Sequence[float]) -> float:
    m = max(values)
    return m + math.log(sum(math.exp(v - m) for v in values))


def rdp_sampled_gaussian(q: float, sigma: float, alpha: int) -> float:
    """
    Compute Rényi DP of order integer alpha >= 2 for the sampled Gaussian mechanism
    (Mironov et al., 2019, Eq. 4).
    """
    if q <= 0.0:
        return 0.0
    if q >= 1.0:
        return alpha / (2.0 * sigma * sigma)
    if alpha < 2:
        raise ValueError("RDP order alpha must be >= 2")

    log_q = math.log(q)
    log_1mq = math.log1p(-q)
    terms: List[float] = []
    for j in range(alpha + 1):
        log_binom = math.lgamma(alpha + 1) - math.lgamma(j + 1) - math.lgamma(alpha - j + 1)
        log_moment = log_binom + (alpha - j) * log_1mq + j * log_q + (j * j - j) / (2.0 * sigma * sigma)
        terms.append(log_moment)
    return _logsumexp(terms) / (alpha - 1.0)


def rdp_to_dp(rdp_values: Sequence[float], orders: Sequence[int], delta: float = 1e-5) -> Tuple[float, int]:
    """Convert accumulated RDP across orders to (epsilon, delta)-DP (Eq. 5)."""
    log_inv_delta = math.log(1.0 / delta)
    best_eps = float("inf")
    best_alpha = int(orders[0])
    for alpha, eps_alpha in zip(orders, rdp_values):
        eps = eps_alpha + log_inv_delta / (alpha - 1.0)
        if eps < best_eps:
            best_eps = eps
            best_alpha = int(alpha)
    return best_eps, best_alpha


def compute_privacy_budget(
    q: float,
    sigma: float,
    steps: int,
    delta: float = 1e-5,
    orders: Sequence[int] = DEFAULT_RDP_ORDERS,
) -> float:
    """Compute (epsilon, delta)-DP budget after `steps` Poisson-sampled Gaussian steps."""
    if sigma <= 0.0 or steps <= 0:
        return float("inf")
    key = (round(float(q), 10), float(sigma), tuple(orders))
    rdp_per_step = _RDP_CACHE.get(key)
    if rdp_per_step is None:
        rdp_per_step = [rdp_sampled_gaussian(q, sigma, alpha) for alpha in orders]
        _RDP_CACHE[key] = rdp_per_step
    accumulated = [steps * val for val in rdp_per_step]
    eps, _ = rdp_to_dp(accumulated, orders, delta=delta)
    return eps


# =========================================================
# Metrics & Evaluation
# =========================================================

def macro_f1_score(y_true: np.ndarray, y_pred: np.ndarray, num_classes: int = NUM_CLASSES) -> float:
    f1s: List[float] = []
    for c in range(num_classes):
        tp = int(np.sum((y_true == c) & (y_pred == c)))
        fp = int(np.sum((y_true != c) & (y_pred == c)))
        fn = int(np.sum((y_true == c) & (y_pred != c)))
        denom = 2 * tp + fp + fn
        f1s.append((2.0 * tp / denom) if denom > 0 else 0.0)
    return float(np.mean(f1s))


def evaluate_model(model: IrrigationMLP, farms: Sequence[FarmDataset]) -> Dict[str, object]:
    """Evaluate model on pooled test set, worst farm, and per-soil accuracy."""
    all_true: List[np.ndarray] = []
    all_pred: List[np.ndarray] = []
    farm_accs: List[float] = []
    soil_preds: Dict[str, List[bool]] = {s: [] for s in SOIL_PROFILES}

    for farm in farms:
        preds = model.predict(farm.X_test)
        correct = (preds == farm.y_test)
        farm_accs.append(float(np.mean(correct)))
        all_true.append(farm.y_test)
        all_pred.append(preds)
        if farm.soil_type in soil_preds:
            soil_preds[farm.soil_type].extend(correct.tolist())

    y_true = np.concatenate(all_true)
    y_pred = np.concatenate(all_pred)

    return {
        "accuracy": float(np.mean(y_true == y_pred)) * 100.0,
        "macro_f1": macro_f1_score(y_true, y_pred) * 100.0,
        "worst_farm": float(np.min(farm_accs)) * 100.0,
        "mean_farm": float(np.mean(farm_accs)) * 100.0,
        "per_soil": {
            soil: float(np.mean(vals)) * 100.0 if vals else 0.0
            for soil, vals in soil_preds.items()
        },
        "farm_accuracies": [a * 100.0 for a in farm_accs],
    }


# =========================================================
# Training Loops
# =========================================================

def train_centralised(
    farms: Sequence[FarmDataset],
    seed: int = 0,
    epochs: int = 40,
    batch_size: int = 32,
    lr: float = 0.05,
) -> Tuple[IrrigationMLP, List[float]]:
    rng = np.random.default_rng(seed + 1000)
    model = IrrigationMLP(seed=seed)

    X_pool = np.vstack([f.X_train for f in farms])
    y_pool = np.concatenate([f.y_train for f in farms])
    n = len(y_pool)

    history: List[float] = []
    for _ in range(epochs):
        perm = rng.permutation(n)
        for start in range(0, n, batch_size):
            idx = perm[start : start + batch_size]
            grad = model.batch_gradient(X_pool[idx], y_pool[idx])
            model.set_weights(model.get_weights() - lr * grad)
        history.append(evaluate_model(model, farms)["accuracy"])

    return model, history


def train_local_only(
    farms: Sequence[FarmDataset],
    seed: int = 0,
    epochs: int = 40,
    batch_size: int = 32,
    lr: float = 0.05,
) -> Dict[str, object]:
    """Train an independent local model per farm and evaluate on own vs pooled test sets."""
    rng = np.random.default_rng(seed + 2000)
    local_models: List[IrrigationMLP] = []
    own_accs: List[float] = []
    pooled_accs: List[float] = []

    X_pool_test = np.vstack([f.X_test for f in farms])
    y_pool_test = np.concatenate([f.y_test for f in farms])

    for farm in farms:
        m = IrrigationMLP(seed=seed)
        n = len(farm.y_train)
        for _ in range(epochs):
            perm = rng.permutation(n)
            for start in range(0, n, batch_size):
                idx = perm[start : start + batch_size]
                grad = m.batch_gradient(farm.X_train[idx], farm.y_train[idx])
                m.set_weights(m.get_weights() - lr * grad)
        local_models.append(m)
        own_accs.append(float(np.mean(m.predict(farm.X_test) == farm.y_test)) * 100.0)
        pooled_accs.append(float(np.mean(m.predict(X_pool_test) == y_pool_test)) * 100.0)

    return {
        "models": local_models,
        "own_accuracy": float(np.mean(own_accs)),
        "worst_own_farm": float(np.min(own_accs)),
        "pooled_accuracy": float(np.mean(pooled_accs)),
    }


def _train_farm_nonprivate(
    global_weights: np.ndarray,
    farm: FarmDataset,
    local_epochs: int,
    batch_size: int,
    lr: float,
    mu: float,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, int]:
    local = IrrigationMLP(seed=0)
    local.set_weights(global_weights)
    n = len(farm.y_train)
    steps = 0

    for _ in range(local_epochs):
        perm = rng.permutation(n)
        for start in range(0, n, batch_size):
            idx = perm[start : start + batch_size]
            grad = local.batch_gradient(
                farm.X_train[idx],
                farm.y_train[idx],
                ref_weights=global_weights,
                mu=mu,
            )
            local.set_weights(local.get_weights() - lr * grad)
            steps += 1

    return local.get_weights(), steps


def _train_farm_dp(
    global_weights: np.ndarray,
    farm: FarmDataset,
    local_epochs: int,
    batch_size: int,
    lr: float,
    mu: float,
    clip_norm: float,
    sigma: float,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, int]:
    local = IrrigationMLP(seed=0)
    local.set_weights(global_weights)
    n = len(farm.y_train)
    q = min(1.0, batch_size / float(n))
    steps_per_epoch = max(1, math.ceil(n / batch_size))
    total_steps = local_epochs * steps_per_epoch

    for _ in range(total_steps):
        mask = rng.random(n) < q
        if not np.any(mask):
            mask[int(rng.integers(0, n))] = True

        summed = local.clipped_summed_gradient(farm.X_train[mask], farm.y_train[mask], clip_norm)
        noise = rng.normal(0.0, sigma * clip_norm, size=MLP_PARAM_COUNT)
        noisy_grad = (summed + noise) / float(batch_size)

        if mu > 0.0:
            noisy_grad += mu * (local.get_weights() - global_weights)

        local.set_weights(local.get_weights() - lr * noisy_grad)

    return local.get_weights(), total_steps


def train_federated(
    farms: Sequence[FarmDataset],
    seed: int = 0,
    rounds: int = 40,
    batch_size: int = 32,
    lr: Optional[float] = None,
    mu: float = 0.0,
    loss_prob: float = 0.20,
    dp_sigma: Optional[float] = None,
    clip_norm: float = 1.0,
    delta: float = 1e-5,
) -> Dict[str, object]:
    """
    Run FedAvg (mu=0), FedProx (mu>0), or FedProx + DP-SGD (dp_sigma is not None).

    Uses identical per-seed random streams for round schedules, uplink drops, and
    local batch order across methods for true paired comparisons.
    """
    round_rng = np.random.default_rng(seed + 3000)
    train_rng = np.random.default_rng(seed + 4000)
    if lr is None:
        lr = 0.4 if dp_sigma is not None else 0.05

    global_model = IrrigationMLP(seed=seed)
    round_accuracies: List[float] = []
    farm_steps = [0 for _ in farms]
    upload_attempts = 0
    upload_successes = 0

    for _ in range(rounds):
        global_weights = global_model.get_weights()
        received_weights: List[np.ndarray] = []
        received_sizes: List[int] = []

        for idx, farm in enumerate(farms):
            local_epochs = int(round_rng.integers(1, 5))  # 1..4 local epochs
            if dp_sigma is not None:
                w_k, steps = _train_farm_dp(
                    global_weights, farm, local_epochs, batch_size, lr, mu, clip_norm, dp_sigma, train_rng
                )
            else:
                w_k, steps = _train_farm_nonprivate(
                    global_weights, farm, local_epochs, batch_size, lr, mu, train_rng
                )

            farm_steps[idx] += steps
            upload_attempts += 1

            if round_rng.random() >= loss_prob:
                received_weights.append(w_k)
                received_sizes.append(len(farm.y_train))
                upload_successes += 1

        if received_weights:
            total_samples = float(sum(received_sizes))
            agg = np.zeros(MLP_PARAM_COUNT, dtype=np.float64)
            for w_k, n_k in zip(received_weights, received_sizes):
                agg += (n_k / total_samples) * w_k
            global_model.set_weights(agg)

        round_accuracies.append(evaluate_model(global_model, farms)["accuracy"])

    epsilons: List[float] = []
    if dp_sigma is not None:
        for farm, steps in zip(farms, farm_steps):
            q = min(1.0, batch_size / float(len(farm.y_train)))
            epsilons.append(compute_privacy_budget(q, dp_sigma, steps, delta=delta))

    metrics = evaluate_model(global_model, farms)
    return {
        "model": global_model,
        "metrics": metrics,
        "round_accuracies": round_accuracies,
        "mean_epsilon": float(np.mean(epsilons)) if epsilons else None,
        "max_epsilon": float(np.max(epsilons)) if epsilons else None,
        "farm_epsilons": epsilons,
        "upload_attempts_per_farm": rounds,
        "uplink_bytes_per_farm": rounds * MLP_BYTES_FLOAT32,
        "upload_success_rate": (upload_successes / upload_attempts) if upload_attempts else 1.0,
    }


def finetune_on_farm(
    global_model: IrrigationMLP,
    farms: Sequence[FarmDataset],
    seed: int = 0,
    epochs: int = 5,
    batch_size: int = 32,
    lr: float = 0.05,
) -> Dict[str, float]:
    """Fine-tune a private copy of the global model on each farm for 5 epochs."""
    rng = np.random.default_rng(seed + 5000)
    accs: List[float] = []
    for farm in farms:
        local = global_model.clone()
        n = len(farm.y_train)
        for _ in range(epochs):
            perm = rng.permutation(n)
            for start in range(0, n, batch_size):
                idx = perm[start : start + batch_size]
                grad = local.batch_gradient(farm.X_train[idx], farm.y_train[idx])
                local.set_weights(local.get_weights() - lr * grad)
        accs.append(float(np.mean(local.predict(farm.X_test) == farm.y_test)) * 100.0)

    return {
        "mean_accuracy": float(np.mean(accs)),
        "worst_farm": float(np.min(accs)),
    }


# =========================================================
# Privacy Attack Tests & Communication Accounting
# =========================================================

def roc_auc_score_binary(y_true: np.ndarray, scores: np.ndarray) -> float:
    """Compute ROC AUC without external dependencies using Mann-Whitney U."""
    y_true = np.asarray(y_true, dtype=np.int64)
    scores = np.asarray(scores, dtype=np.float64)
    pos = scores[y_true == 1]
    neg = scores[y_true == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.5
    # Vectorized comparison with tie handling (0.5)
    diff = pos[:, None] - neg[None, :]
    wins = np.sum(diff > 0) + 0.5 * np.sum(diff == 0)
    return float(wins / (len(pos) * len(neg)))


def membership_inference_auc(model: IrrigationMLP, X_members: np.ndarray, y_members: np.ndarray, X_nonmembers: np.ndarray, y_nonmembers: np.ndarray) -> float:
    """Loss-threshold membership inference attack (score = -loss)."""
    loss_m = model.per_example_losses(X_members, y_members)
    loss_nm = model.per_example_losses(X_nonmembers, y_nonmembers)
    scores = np.concatenate([-loss_m, -loss_nm])
    labels = np.concatenate([np.ones(len(loss_m)), np.zeros(len(loss_nm))])
    return roc_auc_score_binary(labels, scores)


def gradient_leakage_test(
    farms: Sequence[FarmDataset],
    seed: int = 0,
    trials: int = 300,
    clip_norm: float = 1.0,
    sigma: float = 2.0,
) -> Dict[str, float]:
    """
    Analytic single-example gradient inversion on the first dense layer (Eq. 6):
        x_hat = dW1[:, j] / db1[j],   rho = ||x_hat - x|| / ||x||
    """
    rng = np.random.default_rng(seed + 7000)
    model = IrrigationMLP(seed=seed)

    X_pool = np.vstack([f.X_train for f in farms])
    y_pool = np.concatenate([f.y_train for f in farms])
    n = len(y_pool)

    plain_rhos: List[float] = []
    dp_rhos: List[float] = []

    for _ in range(trials):
        idx = int(rng.integers(0, n))
        x = X_pool[idx : idx + 1]
        y = y_pool[idx : idx + 1]

        grad = model.per_example_gradients(x, y)[0]
        gW1 = grad[: INPUT_DIM * HIDDEN_DIM].reshape(INPUT_DIM, HIDDEN_DIM)
        gb1 = grad[INPUT_DIM * HIDDEN_DIM : INPUT_DIM * HIDDEN_DIM + HIDDEN_DIM]

        j = int(np.argmax(np.abs(gb1)))
        x_norm = float(np.linalg.norm(x[0])) + 1e-12
        if abs(gb1[j]) > 1e-12:
            x_hat_plain = gW1[:, j] / gb1[j]
            plain_rhos.append(float(np.linalg.norm(x_hat_plain - x[0]) / x_norm))
        else:
            plain_rhos.append(1.0)

        clipped, _ = clip_per_example_gradients(grad[None, :], clip_norm)
        noisy = clipped[0] + rng.normal(0.0, sigma * clip_norm, size=MLP_PARAM_COUNT)
        nW1 = noisy[: INPUT_DIM * HIDDEN_DIM].reshape(INPUT_DIM, HIDDEN_DIM)
        nb1 = noisy[INPUT_DIM * HIDDEN_DIM : INPUT_DIM * HIDDEN_DIM + HIDDEN_DIM]
        if abs(nb1[j]) > 1e-12:
            x_hat_dp = nW1[:, j] / nb1[j]
            dp_rhos.append(float(np.linalg.norm(x_hat_dp - x[0]) / x_norm))
        else:
            dp_rhos.append(10.0)

    return {
        "plain_median_rho": float(np.median(plain_rhos)),
        "dp_median_rho": float(np.median(dp_rhos)),
    }


def communication_cost_bytes(
    rounds: int = 40,
    channels: int = 10,
    samples_per_day: float = 1.0,
    days: int = 120,
) -> Dict[str, float]:
    """Compare federated model uplink bytes vs raw telemetry upload bytes per farm."""
    fed_bytes = float(rounds * MLP_BYTES_FLOAT32)
    raw_bytes = float(channels * 4 * samples_per_day * days)
    return {
        "federated_bytes": fed_bytes,
        "federated_kib": fed_bytes / 1024.0,
        "raw_bytes": raw_bytes,
        "raw_kib": raw_bytes / 1024.0,
        "savings_pct": ((raw_bytes - fed_bytes) / raw_bytes * 100.0) if raw_bytes > 0 else 0.0,
    }


def communication_curve(rounds: int = 40, channels: int = 10, days: int = 120) -> List[Dict[str, float]]:
    """Generate sampling-interval sweep for communication break-even analysis (~96 min)."""
    intervals_min = [5, 15, 30, 60, 96, 120, 240, 480, 1440]
    curve: List[Dict[str, float]] = []
    for interval in intervals_min:
        samples_per_day = 1440.0 / float(interval)
        cost = communication_cost_bytes(rounds=rounds, channels=channels, samples_per_day=samples_per_day, days=days)
        curve.append({
            "interval_minutes": interval,
            "samples_per_day": round(samples_per_day, 2),
            **cost,
        })
    return curve


def paired_ttest(a: Sequence[float], b: Sequence[float]) -> Dict[str, float]:
    """Compute two-sided paired t-test statistic and approximate p-value without SciPy."""
    diffs = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    n = len(diffs)
    mean_d = float(np.mean(diffs))
    std_d = float(np.std(diffs, ddof=1)) if n > 1 else 0.0
    if std_d < 1e-12:
        return {"mean_diff": mean_d, "t_stat": 0.0, "p_value": 1.0}

    t_stat = mean_d / (std_d / math.sqrt(n))
    df = n - 1
    # Regularized incomplete beta approximation via numerical Simpson integration for |t|
    x = df / (df + t_stat * t_stat)
    p_val = _incomplete_beta(0.5 * df, 0.5, x)
    return {"mean_diff": mean_d, "t_stat": float(t_stat), "p_value": float(min(1.0, max(0.0, p_val)))}


def _incomplete_beta(a: float, b: float, x: float, steps: int = 200) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_beta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    h = x / steps
    total = 0.0
    for i in range(steps + 1):
        t = i * h
        if t <= 0.0:
            val = 0.0
        elif t >= 1.0:
            val = 0.0
        else:
            val = math.exp((a - 1.0) * math.log(t) + (b - 1.0) * math.log(1.0 - t) - log_beta)
        weight = 1 if (i == 0 or i == steps) else (4 if i % 2 == 1 else 2)
        total += weight * val
    return (h / 3.0) * total
