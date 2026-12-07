/* Frontend controller for Aegis Sol Agent Console */

(() => {
  const $ = (id) => document.getElementById(id);
  let lastFirewall = null;

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function badgeCls(status) {
    if (/ALLOW|COMPLIANT|PASSED|BUY-SIDE/i.test(status)) return "badge-green";
    if (/WARN|SELL-SIDE/i.test(status)) return "badge-amber";
    if (/BLOCK|ACTION_REQUIRED|HIGH/i.test(status)) return "badge-rose";
    return "badge-cyan";
  }

  function switchTab(name) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${name}`));
  }

  async function runMission(promptText) {
    $("mission-verdict").textContent = "RUNNING...";
    $("mission-summary").textContent = "Executing grounded CoinGecko + Jupiter + Solana RPC tools...";
    try {
      const res = await fetch("/api/agent/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mission: promptText }),
      });
      const data = await res.json();
      if (data.error) throw new Error(data.error);

      $("mission-snap").textContent = `Snapshot #${data.snapshot_hash}`;
      $("mission-latency").textContent = `${data.total_latency_ms} ms`;
      $("mission-verdict").textContent = data.verdict;
      $("mission-verdict").className = `badge ${badgeCls(data.verdict)}`;
      $("mission-summary").textContent = data.summary.replace(/\*\*/g, "");
      $("mission-json").textContent = JSON.stringify(data.outputs, null, 2);

      $("mission-steps").innerHTML = (data.steps || [])
        .map(
          (s) => `<div class="trace-step">
            <div class="trace-head">
              <span>Step ${s.step}: <span class="mono">${esc(s.tool)}</span></span>
              <span class="badge badge-green">${s.latency_ms} ms</span>
            </div>
            <div class="mono" style="color:var(--muted);">args: ${esc(JSON.stringify(s.arguments))}</div>
            <div style="font-size:12px; color:#cbd5e1; margin-top:4px;">${esc((s.sources || []).join(" • "))}</div>
          </div>`
        )
        .join("");
    } catch (err) {
      $("mission-verdict").textContent = "ERROR";
      $("mission-verdict").className = "badge badge-rose";
      $("mission-summary").textContent = err.message;
    }
  }

  async function runFirewall() {
    const inp = $("fw-in").value;
    const out = $("fw-out").value;
    const amt = $("fw-amount").value;
    const bps = $("fw-bps").value;
    $("fw-decision").textContent = "...";
    try {
      const res = await fetch(`/api/firewall?input=${encodeURIComponent(inp)}&output=${encodeURIComponent(out)}&amount=${encodeURIComponent(amt)}&maxDeviationBps=${encodeURIComponent(bps)}`);
      const d = await res.json();
      if (d.error) throw new Error(d.error);
      lastFirewall = d;
      $("fw-decision").textContent = d.decision;
      $("fw-decision").style.color = d.decision === "ALLOW" ? "var(--green)" : d.decision === "WARN" ? "var(--amber)" : "var(--rose)";
      $("fw-route").textContent = (d.route_labels || []).join(" → ") || "Direct";
      $("fw-reasons").textContent = (d.reasons || []).join("\n");
      $("fw-metrics").innerHTML = [
        ["Swap Estimate", `${d.amount_in} ${d.input_symbol} → ${Number(d.estimated_out).toLocaleString()} ${d.output_symbol} ($${Number(d.trade_usd).toLocaleString()})`],
        ["Oracle Deviation", `${d.oracle_deviation_bps >= 0 ? "+" : ""}${d.oracle_deviation_bps} bps vs CoinGecko spot`],
        ["Jupiter Price Impact", `${d.price_impact_pct}%`],
        ["Pool Depth Share", `${d.pool_depth_ratio_pct}% of $${Number(d.out_pool_reserve_usd).toLocaleString()} pool`],
        ["Top-10 Holder Share", `${d.out_top10_concentration_pct}%`],
        ["Check Latency", `${d.latency_ms} ms`],
      ]
        .map(([k, v]) => `<tr><td style="color:var(--muted);">${esc(k)}</td><td class="mono"><strong>${esc(v)}</strong></td></tr>`)
        .join("");
    } catch (err) {
      $("fw-decision").textContent = "ERROR";
      $("fw-reasons").textContent = err.message;
    }
  }

  async function buildFirewallBlink() {
    const verdict = (lastFirewall && lastFirewall.decision) || "ALLOW";
    const pair = lastFirewall ? `${lastFirewall.input_symbol}-${lastFirewall.output_symbol}` : `${$("fw-in").value}-${$("fw-out").value}`;
    const res = await fetch("/api/actions/firewall", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account: ($("tr-wallet").value || "EXJHiMkj6NRFDfhWBMKccHNwdSpCT7tdvQeRf87yHm6T").trim(),
        verdict,
        pair,
      }),
    });
    const d = await res.json();
    $("fw-blink-box").textContent = JSON.stringify(d, null, 2);
  }

  async function runTreasury() {
    const w = $("tr-wallet").value.trim();
    const maxTok = $("tr-max-tok").value;
    const minStb = $("tr-min-stb").value;
    $("tr-status").textContent = "AUDITING...";
    try {
      const res = await fetch(`/api/treasury-audit?wallet=${encodeURIComponent(w)}&maxSinglePct=${encodeURIComponent(maxTok)}&minStablePct=${encodeURIComponent(minStb)}`);
      const d = await res.json();
      if (d.error) throw new Error(d.error);
      $("tr-status").textContent = d.policy_status;
      $("tr-status").className = `badge ${badgeCls(d.policy_status)}`;
      $("tr-totals").textContent = `Total: $${Number(d.total_usd).toLocaleString()} • Stablecoin Runway: ${d.stable_pct}% ($${Number(d.stable_usd).toLocaleString()})`;
      $("tr-violations").innerHTML = (d.violations || []).length
        ? d.violations.map((v) => `<div class="trace-step" style="border-left-color:var(--rose);"><div class="trace-head"><span>${esc(v.rule)}</span><span class="badge badge-rose">${esc(v.severity)}</span></div><div style="font-size:12.5px;">${esc(v.detail)}</div></div>`).join("")
        : `<div class="trace-step" style="border-left-color:var(--green);">All treasury policies passed.</div>`;
      $("tr-holdings").innerHTML = (d.holdings || [])
        .map((h) => `<tr><td><strong>${esc(h.symbol)}</strong></td><td>${Number(h.balance).toLocaleString()}</td><td>$${Number(h.value_usd).toLocaleString()}</td><td>${h.weight_pct}%</td><td>$${Number(h.reserve_usd).toLocaleString()}</td></tr>`)
        .join("");
      $("tr-squads-json").textContent = JSON.stringify(d.squads_proposal, null, 2);
    } catch (err) {
      $("tr-status").textContent = "ERROR";
      $("tr-squads-json").textContent = err.message;
    }
  }

  async function loadSentinel(force = false) {
    const res = await fetch(force ? "/api/sentinel/scan" : "/api/sentinel", { method: force ? "POST" : "GET" });
    const s = await res.json();
    $("sentinel-badge").textContent = `Sentinel: ${s.scan_count} scans`;
    $("sentinel-meta").textContent = `Last sweep: ${s.last_scan || "pending"} • Interval: ${s.interval_sec}s`;
    $("sentinel-alerts").innerHTML = (s.alerts || []).length
      ? s.alerts
          .map(
            (a) => `<div class="trace-step" style="border-left-color:${a.severity === "WARN" ? "var(--amber)" : "var(--green)"};">
              <div class="trace-head"><span>${esc(a.title)}</span><span class="badge ${a.severity === "WARN" ? "badge-amber" : "badge-green"}">${esc(a.tag)}</span></div>
              <div style="font-size:12.5px; color:#cbd5e1;">${esc(a.detail)}</div>
            </div>`
          )
          .join("")
      : `<div class="trace-step">Waiting for first Sentinel sweep...</div>`;
  }

  document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("btn-run-mission").addEventListener("click", () => runMission($("input-mission").value));
  document.querySelectorAll(".mission-preset").forEach((p) => {
    p.addEventListener("click", () => {
      $("input-mission").value = p.dataset.q;
      runMission(p.dataset.q);
    });
  });
  $("btn-run-firewall").addEventListener("click", runFirewall);
  $("btn-blink-firewall").addEventListener("click", buildFirewallBlink);
  $("btn-run-treasury").addEventListener("click", runTreasury);
  $("btn-copy-squads").addEventListener("click", () => navigator.clipboard?.writeText($("tr-squads-json").textContent));
  $("btn-sentinel-scan").addEventListener("click", () => loadSentinel(true));

  // Initial load
  runMission($("input-mission").value);
  runFirewall();
  runTreasury();
  loadSentinel(false);
})();
