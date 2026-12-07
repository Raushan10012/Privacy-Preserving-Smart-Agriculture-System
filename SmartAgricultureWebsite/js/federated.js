// Federated Learning & Differential Privacy Results Controller

let flResultsData = null;

document.addEventListener("DOMContentLoaded", () => {
  loadFederatedResults();
});

async function loadFederatedResults() {
  const statusBadge = document.getElementById("fl-data-status");
  const isLocalHost = ["localhost", "127.0.0.1", ""].includes(window.location.hostname);
  const candidates = isLocalHost
    ? ["/api/results", "federated/results.json", "http://localhost:5000/api/federated/results"]
    : ["federated/results.json", "/api/results"];

  for (const url of candidates) {
    try {
      const res = await fetch(url);
      if (!res.ok) continue;
      const json = await res.json();
      flResultsData = json.results || json;
      if (flResultsData && flResultsData.summary_table) {
        if (statusBadge) {
          statusBadge.textContent = `Loaded ${flResultsData.metadata.seeds}-Seed Benchmark (${flResultsData.metadata.rounds} Rounds)`;
        }
        renderAllFederatedViews(flResultsData);
        return;
      }
    } catch (err) {}
  }

  if (statusBadge) {
    statusBadge.textContent = "Run federated/run_experiments.py to populate results.json";
    statusBadge.className = "px-3 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300";
  }
}

function renderAllFederatedViews(data) {
  renderKpiCards(data);
  renderSummaryTables(data);
  renderConvergenceSvg(data);
  renderLossAndCommPanels(data);
  renderPrivacyAttackTable(data);
  renderPersonalisationAndTests(data);
}

function findMethod(data, key) {
  return (data.summary_table || []).find(r => r.key === key) || null;
}

function renderKpiCards(data) {
  const cent = findMethod(data, "centralised");
  const fedavg = findMethod(data, "fedavg");
  const fedprox = findMethod(data, "fedprox");
  const dp2 = findMethod(data, "fedprox_dp_s2");

  const elCent = document.getElementById("fl-kpi-cent");
  const elFedProx = document.getElementById("fl-kpi-fedprox");
  const elDp = document.getElementById("fl-kpi-dp");
  const elPers = document.getElementById("fl-kpi-pers");

  if (elCent && cent) elCent.textContent = `${cent.accuracy.mean.toFixed(1)}%`;
  if (elFedProx && fedprox && fedavg) {
    elFedProx.textContent = `${fedprox.accuracy.mean.toFixed(1)}%`;
    const sub = document.getElementById("fl-kpi-fedprox-sub");
    if (sub) sub.textContent = `vs FedAvg ${fedavg.accuracy.mean.toFixed(1)}% (μ=0.5, 20% loss)`;
  }
  if (elDp && dp2) {
    elDp.textContent = `ε = ${dp2.epsilon_mean !== null ? dp2.epsilon_mean.toFixed(1) : "—"}`;
    const sub = document.getElementById("fl-kpi-dp-sub");
    if (sub) sub.textContent = `Acc ${dp2.accuracy.mean.toFixed(1)}% • F1 ${dp2.macro_f1.mean.toFixed(1)}% (σ=2, δ=10⁻⁵)`;
  }
  if (elPers && data.personalisation) {
    const ft = data.personalisation.fedprox_finetuned;
    const loc = data.personalisation.local_only_own;
    elPers.textContent = `${ft.mean.toFixed(1)}%`;
    const sub = document.getElementById("fl-kpi-pers-sub");
    if (sub) sub.textContent = `+${(ft.mean - loc.mean).toFixed(1)} pts over local-only (${loc.mean.toFixed(1)}%)`;
  }
}

function renderSummaryTables(data) {
  const tbody = document.getElementById("fl-method-table-body");
  if (tbody) {
    tbody.innerHTML = data.summary_table.map(row => `
      <tr class="border-b border-[#e7efe1] hover:bg-[#f7faf4] transition">
        <td class="py-2.5 px-3 font-semibold text-[#14291b]">${escapeHtml(row.method)}</td>
        <td class="py-2.5 px-3 text-emerald-700 font-bold font-mono">${row.accuracy.mean.toFixed(1)} ± ${row.accuracy.std.toFixed(1)}%</td>
        <td class="py-2.5 px-3 text-[#35523d] font-mono">${row.macro_f1.mean.toFixed(1)} ± ${row.macro_f1.std.toFixed(1)}%</td>
        <td class="py-2.5 px-3 text-[#526b58] font-mono">${row.worst_farm.mean.toFixed(1)} ± ${row.worst_farm.std.toFixed(1)}%</td>
        <td class="py-2.5 px-3 text-[#35523d] font-mono">${row.rounds_to_60 ?? "—"}</td>
        <td class="py-2.5 px-3 text-amber-700 font-semibold font-mono">${row.epsilon_mean !== null ? row.epsilon_mean.toFixed(1) : "—"}</td>
      </tr>
    `).join("");
  }

  const soilBody = document.getElementById("fl-soil-table-body");
  if (soilBody) {
    soilBody.innerHTML = data.summary_table.map(row => {
      if (row.iid && row.per_soil && row.per_soil.Mixed !== undefined) {
        return `
          <tr class="border-b border-[#e7efe1] hover:bg-[#f7faf4] transition">
            <td class="py-2.5 px-3 font-semibold text-[#14291b]">${escapeHtml(row.method)}</td>
            <td colspan="3" class="py-2.5 px-3 text-center text-[#526b58] font-mono">Pooled Mixed IID: ${Number(row.per_soil.Mixed).toFixed(1)}%</td>
          </tr>
        `;
      }
      return `
        <tr class="border-b border-[#e7efe1] hover:bg-[#f7faf4] transition">
          <td class="py-2.5 px-3 font-semibold text-[#14291b]">${escapeHtml(row.method)}</td>
          <td class="py-2.5 px-3 text-[#35523d] font-mono">${Number(row.per_soil.Clay || 0).toFixed(1)}%</td>
          <td class="py-2.5 px-3 text-[#35523d] font-mono">${Number(row.per_soil.Loam || 0).toFixed(1)}%</td>
          <td class="py-2.5 px-3 text-[#35523d] font-mono">${Number(row.per_soil.Sandy || 0).toFixed(1)}%</td>
        </tr>
      `;
    }).join("");
  }
}

function renderConvergenceSvg(data) {
  const svg = document.getElementById("fl-convergence-svg");
  if (!svg || !data.convergence) return;

  const seriesMeta = [
    { key: "centralised", color: "#0284c7", id: "line-cent" },
    { key: "fedprox", color: "#15803d", id: "line-fedprox" },
    { key: "fedavg", color: "#64748b", id: "line-fedavg" },
    { key: "fedprox_dp_s2", color: "#d97706", id: "line-dp" }
  ];

  // Map rounds 1..40 onto x=[20, 480], accuracy [25..85] onto y=[170, 15]
  seriesMeta.forEach(s => {
    const curve = data.convergence[s.key];
    const poly = document.getElementById(s.id);
    if (!curve || !poly || !curve.mean.length) return;
    const n = curve.mean.length;
    const pts = curve.mean.map((val, idx) => {
      const x = 20 + (idx / Math.max(1, n - 1)) * 460;
      const clamped = Math.max(25, Math.min(85, val));
      const y = 170 - ((clamped - 25) / 60) * 155;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    poly.setAttribute("points", pts.join(" "));
  });
}

function renderLossAndCommPanels(data) {
  const lossBody = document.getElementById("fl-loss-table-body");
  if (lossBody && data.uplink_loss_sweep) {
    const fa = data.uplink_loss_sweep.fedavg || [];
    const fp = data.uplink_loss_sweep.fedprox || [];
    const dp = data.uplink_loss_sweep.fedprox_dp_s2 || [];
    lossBody.innerHTML = fa.map((row, idx) => `
      <tr class="border-b border-[#e7efe1]">
        <td class="py-2 px-3 font-semibold text-[#14291b]">${Math.round(row.loss_prob * 100)}%</td>
        <td class="py-2 px-3 font-mono text-[#526b58]">${row.mean.toFixed(1)}%</td>
        <td class="py-2 px-3 font-mono text-emerald-700 font-semibold">${(fp[idx]?.mean ?? 0).toFixed(1)}%</td>
        <td class="py-2 px-3 font-mono text-amber-700 font-semibold">${(dp[idx]?.mean ?? 0).toFixed(1)}%</td>
      </tr>
    `).join("");
  }

  const commBody = document.getElementById("fl-comm-table-body");
  if (commBody && data.communication_curve) {
    commBody.innerHTML = data.communication_curve.map(row => {
      const savingsClass = row.savings_pct >= 0 ? "text-emerald-700 font-semibold" : "text-amber-700";
      const label = row.interval_minutes >= 60
        ? `${(row.interval_minutes / 60).toFixed(1).replace(/\.0$/, "")} hr`
        : `${row.interval_minutes} min`;
      return `
        <tr class="border-b border-[#e7efe1]">
          <td class="py-2 px-3 font-semibold text-[#14291b]">${label}</td>
          <td class="py-2 px-3 font-mono text-[#526b58]">${row.raw_kib.toFixed(1)} KiB</td>
          <td class="py-2 px-3 font-mono text-emerald-700">${row.federated_kib.toFixed(1)} KiB</td>
          <td class="py-2 px-3 font-mono ${savingsClass}">${row.savings_pct.toFixed(1)}%</td>
        </tr>
      `;
    }).join("");
  }
}

function renderPrivacyAttackTable(data) {
  const attackBody = document.getElementById("fl-attack-table-body");
  if (!attackBody || !data.privacy_attacks) return;
  attackBody.innerHTML = data.privacy_attacks.map(row => `
    <tr class="border-b border-[#e7efe1]">
      <td class="py-2 px-3 text-[#14291b]">${escapeHtml(row.test)}</td>
      <td class="py-2 px-3 text-[#526b58]">${escapeHtml(row.metric)}</td>
      <td class="py-2 px-3 font-mono font-bold text-emerald-700">${Number(row.value).toFixed(3)}</td>
    </tr>
  `).join("");
}

function renderPersonalisationAndTests(data) {
  const el = document.getElementById("fl-stats-summary");
  if (!el || !data.statistical_tests || !data.personalisation) return;
  const st = data.statistical_tests;
  const p = data.personalisation;
  const matchedOwn = p.local_only_matched_own
    ? `<div class="flex justify-between"><span class="text-[#526b58]">Local-only (105 ep., equal steps):</span><span class="font-mono text-[#14291b]">${p.local_only_matched_own.mean.toFixed(1)} ± ${p.local_only_matched_own.std.toFixed(1)}%</span></div>`
    : "";
  const iidRow = st.fedavg_iid_vs_noniid
    ? `<div class="flex justify-between"><span class="text-[#526b58]">FedAvg IID vs non-IID:</span><span class="font-mono text-[#14291b]">Δ=${st.fedavg_iid_vs_noniid.mean_diff.toFixed(2)} pts (p=${st.fedavg_iid_vs_noniid.p_value.toFixed(4)})</span></div>`
    : "";
  const matchedTestRow = st.finetuned_vs_local_matched
    ? `<div class="flex justify-between"><span class="text-[#526b58]">Fine-tuned vs Local (105 ep.):</span><span class="font-mono text-emerald-700">Δ=${st.finetuned_vs_local_matched.mean_diff.toFixed(2)} pts (p=${st.finetuned_vs_local_matched.p_value.toFixed(4)})</span></div>`
    : "";
  el.innerHTML = `
    <div class="p-3 rounded-xl bg-[#f7faf4] border border-[#dce8d4] space-y-1.5 text-xs">
      <div class="flex justify-between"><span class="text-[#526b58]">Local-only (40 ep., own test):</span><span class="font-mono text-[#14291b]">${p.local_only_own.mean.toFixed(1)} ± ${p.local_only_own.std.toFixed(1)}%</span></div>
      ${matchedOwn}
      <div class="flex justify-between"><span class="text-[#526b58]">Local-only (pooled test):</span><span class="font-mono text-[#526b58]">${p.local_only_pooled.mean.toFixed(1)} ± ${p.local_only_pooled.std.toFixed(1)}%</span></div>
      <div class="flex justify-between"><span class="text-[#526b58]">FedProx + 5 local epochs:</span><span class="font-mono text-emerald-700 font-bold">${p.fedprox_finetuned.mean.toFixed(1)} ± ${p.fedprox_finetuned.std.toFixed(1)}%</span></div>
      <div class="flex justify-between"><span class="text-[#526b58]">FedProx + DP (σ=2) + 5 epochs:</span><span class="font-mono text-amber-700 font-semibold">${p.fedprox_dp_s2_finetuned.mean.toFixed(1)} ± ${p.fedprox_dp_s2_finetuned.std.toFixed(1)}%</span></div>
    </div>
    <div class="p-3 rounded-xl bg-[#f7faf4] border border-[#dce8d4] space-y-1.5 text-[11px]">
      <p class="font-semibold text-[#14291b] mb-1">Paired t-tests across ${data.metadata.seeds} seeds:</p>
      ${iidRow}
      <div class="flex justify-between"><span class="text-[#526b58]">FedProx vs FedAvg:</span><span class="font-mono text-emerald-700">Δ=${st.fedprox_vs_fedavg.mean_diff.toFixed(2)} pts (p=${st.fedprox_vs_fedavg.p_value.toFixed(4)})</span></div>
      <div class="flex justify-between"><span class="text-[#526b58]">Centralised vs FedAvg:</span><span class="font-mono text-[#526b58]">Δ=${st.fedavg_vs_centralised.mean_diff.toFixed(2)} pts (p=${st.fedavg_vs_centralised.p_value.toFixed(4)})</span></div>
      <div class="flex justify-between"><span class="text-[#526b58]">Fine-tuned vs Local (40 ep.):</span><span class="font-mono text-emerald-700 font-semibold">Δ=${st.finetuned_vs_local_only.mean_diff.toFixed(2)} pts (p=${st.finetuned_vs_local_only.p_value.toFixed(4)})</span></div>
      ${matchedTestRow}
    </div>
  `;
}

function handleSoilPresetChange(soil) {
  const ecInput = document.getElementById("pred-ec");
  const moistInput = document.getElementById("pred-moisture");
  if (soil === "Clay") {
    if (ecInput) ecInput.value = "1.8";
    if (moistInput) moistInput.value = "0.28";
  } else if (soil === "Loam") {
    if (ecInput) ecInput.value = "1.1";
    if (moistInput) moistInput.value = "0.22";
  } else {
    if (ecInput) ecInput.value = "0.5";
    if (moistInput) moistInput.value = "0.12";
  }
}

async function runIrrigationPrediction(e) {
  e.preventDefault();
  const payload = {
    soil_moisture: parseFloat(document.getElementById("pred-moisture").value) || 0.22,
    moisture_trend_24h: parseFloat(document.getElementById("pred-trend").value) || -0.01,
    soil_temp: parseFloat(document.getElementById("pred-soil-temp").value) || 23.0,
    air_temp: parseFloat(document.getElementById("pred-air-temp").value) || 28.0,
    humidity: parseFloat(document.getElementById("pred-humidity").value) || 55.0,
    forecast_rain: parseFloat(document.getElementById("pred-rain").value) || 0.5,
    soil_ec: parseFloat(document.getElementById("pred-ec").value) || 1.1,
    solar_radiation: 19.0,
    et0: parseFloat(document.getElementById("pred-et0").value) || 4.8,
    nitrogen_index: 45.0
  };

  let result = null;
  const headers = { "Content-Type": "application/json" };
  const apiKey = typeof getApiKey === "function" ? getApiKey() : "";
  if (apiKey) headers["X-API-Key"] = apiKey;

  const isLocalHost = ["localhost", "127.0.0.1", ""].includes(window.location.hostname);
  const predictUrls = isLocalHost
    ? ["/api/federated/predict", "http://127.0.0.1:5000/api/federated/predict"]
    : ["/api/federated/predict"];

  for (const url of predictUrls) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers,
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        result = await res.json();
        break;
      }
    } catch (err) {}
  }

  if (!result && flResultsData && flResultsData.global_dp_model_weights) {
    result = predictLocalJsMlp(payload, flResultsData.global_dp_model_weights);
  }

  if (!result) {
    showToast("Model weights not loaded yet.", "warn");
    return;
  }

  renderPredictionOutput(result);
  if (typeof logUserActivity === "function") {
    logUserActivity(
      `FL Irrigation Inference: ${result.prediction}`,
      "irrigation",
      `Moisture ${(payload.soil_moisture * 100).toFixed(0)}% • EC ${payload.soil_ec} dS/m`
    );
  }
}

function predictLocalJsMlp(payload, weights) {
  const mean = [0.24, 0.0, 22.0, 27.0, 58.0, 4.0, 1.13, 18.0, 4.5, 50.0];
  const std = [0.11, 0.03, 5.0, 6.0, 16.0, 6.0, 0.60, 6.0, 1.8, 18.0];
  const raw = [
    payload.soil_moisture, payload.moisture_trend_24h, payload.soil_temp,
    payload.air_temp, payload.humidity, payload.forecast_rain,
    payload.soil_ec, payload.solar_radiation, payload.et0, payload.nitrogen_index
  ];
  const x = raw.map((v, i) => (v - mean[i]) / std[i]);

  // 10-32-3 MLP forward pass
  const h = new Array(32).fill(0);
  for (let j = 0; j < 32; j++) {
    let sum = weights[320 + j];
    for (let i = 0; i < 10; i++) sum += x[i] * weights[i * 32 + j];
    h[j] = Math.max(0, sum);
  }
  const logits = new Array(3).fill(0);
  for (let k = 0; k < 3; k++) {
    let sum = weights[320 + 32 + 96 + k];
    for (let j = 0; j < 32; j++) sum += h[j] * weights[320 + 32 + j * 3 + k];
    logits[k] = sum;
  }
  const maxL = Math.max(...logits);
  const exps = logits.map(v => Math.exp(v - maxL));
  const sumExp = exps.reduce((a, b) => a + b, 0);
  const probs = exps.map(e => Math.round((e / sumExp) * 1000) / 10);
  const labels = ["None", "Light", "Heavy"];
  const bestIdx = probs.indexOf(Math.max(...probs));

  return {
    prediction: labels[bestIdx],
    probabilities: { None: probs[0], Light: probs[1], Heavy: probs[2] }
  };
}

function renderPredictionOutput(res) {
  const box = document.getElementById("pred-output-box");
  if (!box) return;
  box.classList.remove("hidden");
  document.getElementById("pred-label").textContent = `${res.prediction} Irrigation`;
  const p = res.probabilities;
  document.getElementById("pred-prob-none").textContent = `${p.None}%`;
  document.getElementById("pred-prob-light").textContent = `${p.Light}%`;
  document.getElementById("pred-prob-heavy").textContent = `${p.Heavy}%`;
  document.getElementById("pred-bar-none").style.width = `${p.None}%`;
  document.getElementById("pred-bar-light").style.width = `${p.Light}%`;
  document.getElementById("pred-bar-heavy").style.width = `${p.Heavy}%`;
}
