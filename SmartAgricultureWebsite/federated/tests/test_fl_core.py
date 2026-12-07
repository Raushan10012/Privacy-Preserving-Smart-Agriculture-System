"""Unit test suite for federated/fl_core.py (11 tests: accountant, gradients, clipping, leakage, IID control)."""

import math
import os
import sys
import unittest

import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from federated.fl_core import (
    MLP_BYTES_FLOAT32,
    MLP_PARAM_COUNT,
    IrrigationMLP,
    clip_per_example_gradients,
    communication_cost_bytes,
    compute_privacy_budget,
    gradient_leakage_test,
    make_federation,
    rdp_sampled_gaussian,
    rdp_to_dp,
    roc_auc_score_binary,
    train_federated,
)


class TestFederatedCore(unittest.TestCase):
    def test_01_federation_determinism_and_shape(self):
        f1 = make_federation(seed=42)
        f2 = make_federation(seed=42)
        self.assertEqual(len(f1), 30)
        self.assertEqual([f.soil_type for f in f1].count("Clay"), 10)
        self.assertEqual([f.soil_type for f in f1].count("Loam"), 10)
        self.assertEqual([f.soil_type for f in f1].count("Sandy"), 10)
        for a, b in zip(f1, f2):
            self.assertTrue(120 <= len(a.y_train) <= 299)
            self.assertEqual(len(a.y_test), 100)
            self.assertEqual(a.X_train.shape[1], 10)
            np.testing.assert_array_equal(a.X_train, b.X_train)
            np.testing.assert_array_equal(a.y_train, b.y_train)

    def test_02_mlp_architecture_param_count(self):
        model = IrrigationMLP(seed=0)
        weights = model.get_weights()
        self.assertEqual(MLP_PARAM_COUNT, 451)
        self.assertEqual(MLP_BYTES_FLOAT32, 1804)
        self.assertEqual(weights.shape, (451,))

    def test_03_analytical_gradients_match_finite_difference(self):
        rng = np.random.default_rng(7)
        model = IrrigationMLP(seed=3)
        X = rng.normal(size=(8, 10))
        y = rng.integers(0, 3, size=8)
        ref = model.get_weights() + rng.normal(0.0, 0.05, size=MLP_PARAM_COUNT)

        analytic = model.batch_gradient(X, y, ref_weights=ref, mu=0.5)
        eps = 1e-5
        base_w = model.get_weights()
        numeric = np.zeros_like(base_w)
        for i in range(MLP_PARAM_COUNT):
            w_plus = base_w.copy()
            w_plus[i] += eps
            model.set_weights(w_plus)
            l_plus = model.loss(X, y, ref_weights=ref, mu=0.5)

            w_minus = base_w.copy()
            w_minus[i] -= eps
            model.set_weights(w_minus)
            l_minus = model.loss(X, y, ref_weights=ref, mu=0.5)
            numeric[i] = (l_plus - l_minus) / (2.0 * eps)

        model.set_weights(base_w)
        np.testing.assert_allclose(analytic, numeric, rtol=1e-4, atol=1e-5)

    def test_04_per_example_gradients_and_clipping(self):
        rng = np.random.default_rng(11)
        model = IrrigationMLP(seed=1)
        X = rng.normal(size=(6, 10))
        y = rng.integers(0, 3, size=6)
        per_ex = model.per_example_gradients(X, y)
        self.assertEqual(per_ex.shape, (6, MLP_PARAM_COUNT))
        np.testing.assert_allclose(np.mean(per_ex, axis=0), model.batch_gradient(X, y), rtol=1e-6, atol=1e-7)

        clipped, _ = clip_per_example_gradients(per_ex, max_norm=1.0)
        clipped_norms = np.linalg.norm(clipped, axis=1)
        self.assertTrue(np.all(clipped_norms <= 1.0 + 1e-9))
        fast_sum = model.clipped_summed_gradient(X, y, max_norm=1.0)
        np.testing.assert_allclose(fast_sum, np.sum(clipped, axis=0), rtol=1e-6, atol=1e-7)

    def test_05_rdp_accountant_monotonicity(self):
        eps_s1 = compute_privacy_budget(q=0.15, sigma=1.0, steps=120, delta=1e-5)
        eps_s2 = compute_privacy_budget(q=0.15, sigma=2.0, steps=120, delta=1e-5)
        eps_s4 = compute_privacy_budget(q=0.15, sigma=4.0, steps=120, delta=1e-5)
        self.assertGreater(eps_s1, eps_s2)
        self.assertGreater(eps_s2, eps_s4)

        eps_more_steps = compute_privacy_budget(q=0.15, sigma=2.0, steps=240, delta=1e-5)
        self.assertGreater(eps_more_steps, eps_s2)

    def test_06_federated_aggregation_with_full_drop_stability(self):
        farms = make_federation(seed=0)[:6]
        res = train_federated(farms, seed=0, rounds=3, loss_prob=1.0)
        init_weights = IrrigationMLP(seed=0).get_weights()
        np.testing.assert_allclose(res["model"].get_weights(), init_weights)

    def test_07_communication_byte_accounting(self):
        cost = communication_cost_bytes(rounds=40, channels=10, samples_per_day=1.0, days=120)
        self.assertEqual(cost["federated_bytes"], 40 * 1804)
        self.assertAlmostEqual(cost["federated_kib"], 70.46875, places=4)
        cost_5min = communication_cost_bytes(rounds=40, channels=10, samples_per_day=288.0, days=120)
        self.assertGreater(cost_5min["savings_pct"], 90.0)

    def test_08_gradient_leakage_plain_vs_dp(self):
        farms = make_federation(seed=0)[:5]
        leak = gradient_leakage_test(farms, seed=0, trials=40, clip_norm=1.0, sigma=2.0)
        self.assertLess(leak["plain_median_rho"], 1e-6)
        self.assertGreater(leak["dp_median_rho"], 1.0)

    def test_09_membership_auc_bounds(self):
        y = np.array([1, 1, 0, 0])
        perfect_scores = np.array([0.9, 0.8, 0.2, 0.1])
        self.assertAlmostEqual(roc_auc_score_binary(y, perfect_scores), 1.0)
        inv_scores = np.array([0.1, 0.2, 0.8, 0.9])
        self.assertAlmostEqual(roc_auc_score_binary(y, inv_scores), 0.0)

    def test_10_rdp_analytical_closed_forms(self):
        # q = 0 -> zero privacy loss
        self.assertEqual(rdp_sampled_gaussian(0.0, sigma=2.0, alpha=4), 0.0)

        # q = 1 -> standard Gaussian mechanism RDP: alpha / (2 * sigma^2)
        for sigma in (1.0, 2.0, 4.0):
            for alpha in (2, 4, 16):
                expected = alpha / (2.0 * sigma * sigma)
                self.assertAlmostEqual(
                    rdp_sampled_gaussian(1.0, sigma=sigma, alpha=alpha),
                    expected,
                    places=12,
                )

        # alpha = 2 exact closed form for Poisson-sampled Gaussian:
        # log(1 + q^2 * (exp(1 / sigma^2) - 1))
        for q in (0.05, 0.15, 0.5):
            for sigma in (1.0, 2.0, 4.0):
                expected_a2 = math.log(1.0 + q * q * (math.exp(1.0 / (sigma * sigma)) - 1.0))
                self.assertAlmostEqual(
                    rdp_sampled_gaussian(q=q, sigma=sigma, alpha=2),
                    expected_a2,
                    places=12,
                )

        # Exact rdp_to_dp conversion at fixed order and optimality over multiple orders
        eps_single, opt_a = rdp_to_dp([0.5], [4], delta=1e-5)
        self.assertEqual(opt_a, 4)
        self.assertAlmostEqual(eps_single, 0.5 + math.log(1e5) / 3.0, places=12)

        # Compare compute_privacy_budget with explicit single-order bound at q=1
        eps_q1 = compute_privacy_budget(q=1.0, sigma=2.0, steps=10, delta=1e-5, orders=[4])
        self.assertAlmostEqual(eps_q1, 10.0 * (4.0 / 8.0) + math.log(1e5) / 3.0, places=10)

    def test_11_iid_federation_control(self):
        iid_farms = make_federation(seed=0, iid=True)
        non_iid_farms = make_federation(seed=0, iid=False)
        self.assertEqual(len(iid_farms), 30)
        self.assertTrue(all(f.soil_type == "Mixed" for f in iid_farms))
        # Exact same total training samples and global label distribution
        self.assertEqual(
            [len(f.y_train) for f in iid_farms],
            [len(f.y_train) for f in non_iid_farms],
        )
        np.testing.assert_array_equal(
            np.bincount(np.concatenate([f.y_train for f in iid_farms])),
            np.bincount(np.concatenate([f.y_train for f in non_iid_farms])),
        )
        # Non-IID Clay (farm 0) vs Sandy (farm 20) differ sharply in mean moisture;
        # IID mixing eliminates that inter-farm moisture gap
        non_iid_gap = abs(
            float(np.mean(non_iid_farms[0].raw_train[:, 0]))
            - float(np.mean(non_iid_farms[20].raw_train[:, 0]))
        )
        iid_gap = abs(
            float(np.mean(iid_farms[0].raw_train[:, 0]))
            - float(np.mean(iid_farms[20].raw_train[:, 0]))
        )
        self.assertGreater(non_iid_gap, 0.15)
        self.assertLess(iid_gap, 0.03)


if __name__ == "__main__":
    unittest.main()
