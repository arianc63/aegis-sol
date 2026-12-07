"""Autonomous ReAct mission orchestrator and 24/7 Sentinel Watchdog for Aegis Sol."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any

from aegis_tools import (
    KNOWN_TOKENS,
    cg_config,
    investigate_token_move,
    run_trade_firewall,
    run_treasury_audit,
    safe_fetch,
    safe_float,
    scout_new_solana_pools,
    snapshot_hash,
)


def _optional_llm_summary(mission: str, trace_data: dict[str, Any]) -> str | None:
    """Optionally synthesize a grounded summary with an OpenAI-compatible model if configured."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip()
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are Aegis Sol, a grounded Solana AI agent. Summarize the mission using ONLY numbers "
                    "present in the JSON tool observations. Cite the exact decision, deviations, or policy breaches."
                ),
            },
            {"role": "user", "content": f"Mission: {mission}\n\nTool Observations:\n{json.dumps(trace_data)[:6000]}"},
        ],
    }
    try:
        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            return (((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip() or None
    except Exception:
        return None


def _extract_solana_pubkey(text: str) -> str | None:
    """Extract a plausible base58 Solana public key or mint from a prompt."""
    matches = re.findall(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b", text)
    return matches[0] if matches else None


def _extract_symbols(text: str) -> list[str]:
    """Extract known token tickers mentioned in a user prompt."""
    upper_words = re.findall(r"\b[A-Za-z]{2,8}\b", text)
    found: list[str] = []
    for w in upper_words:
        u = w.upper()
        if u in KNOWN_TOKENS and u not in found:
            found.append(u)
    return found


def run_agent_mission(mission: str) -> dict[str, Any]:
    """Plan and execute a grounded multi-step Solana AI agent mission with full tool telemetry."""
    t_start = time.time()
    prompt = (mission or "").strip()
    lower = prompt.lower()
    steps: list[dict[str, Any]] = []
    outputs: dict[str, Any] = {}

    def record_step(tool_name: str, args: dict[str, Any], fn) -> Any:
        t0 = time.time()
        res = fn()
        steps.append({
            "step": len(steps) + 1,
            "tool": tool_name,
            "arguments": args,
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "sources": res.get("sources", []) if isinstance(res, dict) else [],
            "status": "ok",
        })
        return res

    pubkey = _extract_solana_pubkey(prompt)
    symbols = _extract_symbols(prompt)

    # Route 1: Swap / Trade Firewall mission
    if any(k in lower for k in ["swap", "firewall", "trade", "buy", "sell", "quote", "price check"]):
        amt_m = re.search(r"(\d+(?:\.\d+)?)", prompt)
        amount = float(amt_m.group(1)) if amt_m else 10.0
        in_tok = symbols[0] if len(symbols) >= 1 else "SOL"
        out_tok = symbols[1] if len(symbols) >= 2 else (pubkey if pubkey else "JUP")
        if in_tok == out_tok:
            out_tok = "USDC" if in_tok != "USDC" else "SOL"

        fw = record_step(
            "solana_trade_firewall",
            {"input_token": in_tok, "output_token": out_tok, "amount": amount},
            lambda: run_trade_firewall(in_tok, out_tok, amount),
        )
        outputs["trade_firewall"] = fw

        inv = record_step(
            "investigate_token_move",
            {"token": out_tok},
            lambda: investigate_token_move(out_tok),
        )
        outputs["token_investigation"] = inv

        h_pct = inv["holder_growth_14d_pct"]
        holders_str = f"{h_pct:+.2f}%" if h_pct is not None else "N/A"
        verdict = fw["decision"]
        summary = (
            f"Trade Firewall Decision: **{verdict}** for swapping **{fw['amount_in']} {fw['input_symbol']}** "
            f"-> **{fw['estimated_out']:,.4f} {fw['output_symbol']}** (~${fw['trade_usd']:,.2f}).\n"
            f"• Oracle Spread vs CoinGecko: **{fw['oracle_deviation_bps']:+.2f} bps** | Price Impact: **{fw['price_impact_pct']:.4f}%**\n"
            f"• Destination Pool Liquidity: **${fw['out_pool_reserve_usd']:,.0f}** | Top-10 Holders: **{fw['out_top10_concentration_pct']:.1f}%**\n"
            f"• Route: **{' -> '.join(fw['route_labels'])}**\n"
            f"• Recent Tape ({inv['symbol']}): ${inv['recent_tape_buy_usd']:,.0f} buys vs ${inv['recent_tape_sell_usd']:,.0f} sells (14d holders: {holders_str})\n"
            f"• Guardrail Reasons: {'; '.join(fw['reasons'])}"
        )

    # Route 2: Treasury / Wallet Policy Audit mission
    elif any(k in lower for k in ["treasury", "audit", "wallet", "squads", "rebalance", "policy", "dao"]):
        target_wallet = pubkey or "EXJHiMkj6NRFDfhWBMKccHNwdSpCT7tdvQeRf87yHm6T"
        tr = record_step(
            "audit_treasury_policy",
            {"wallet": target_wallet, "max_single_token_pct": 40.0, "min_stable_pct": 20.0},
            lambda: run_treasury_audit(target_wallet),
        )
        outputs["treasury_audit"] = tr
        verdict = tr["policy_status"]
        v_text = "; ".join(v["detail"] for v in tr["violations"]) if tr["violations"] else "All treasury guardrails passed."
        reb_text = (
            f"Proposed {len(tr['rebalance_actions'])} rebalance trade(s) checked against Jupiter/CoinGecko."
            if tr["rebalance_actions"]
            else "No rebalance swaps required."
        )
        summary = (
            f"Treasury Policy Verdict: **{verdict}** for `{tr['wallet']}`.\n"
            f"• Total Valued Balance: **${tr['total_usd']:,.2f}** | Stablecoin Runway: **{tr['stable_pct']:.1f}%** (${tr['stable_usd']:,.2f})\n"
            f"• Policy Checks: {v_text}\n"
            f"• Action Plan: {reb_text}"
        )

    # Route 3: New Pool Scout / Launchpad Risk Screening
    elif any(k in lower for k in ["scout", "new pool", "launchpad", "screen", "rug", "trending"]):
        sc = record_step(
            "scout_new_solana_pools",
            {"min_reserve_usd": 10000.0, "max_turnover": 15.0},
            lambda: scout_new_solana_pools(10000.0, 15.0),
        )
        outputs["pool_scout"] = sc
        verdict = f"{sc['passed_count']}/{sc['screened_new_pools']} PASSED"
        top_pass = ", ".join(f"{p['name']} (${p['reserve_usd']:,.0f})" for p in sc["passed"][:3]) or "None"
        summary = (
            f"New-Pool Sentinel Verdict: **{verdict}** liquidity & churn guardrails.\n"
            f"• Passed (>= $10k reserve & <=15x turnover): **{top_pass}**\n"
            f"• Auto-Rejected ({sc['rejected_count']}): Flagged for thin liquidity or wash-churn turnover.\n"
            f"• Top Trending Pool: **{sc['trending_pools'][0]['name'] if sc['trending_pools'] else '-'}** "
            f"(${sc['trending_pools'][0]['volume_24h_usd']:,.0f} 24h vol)" if sc["trending_pools"] else ""
        )

    # Route 4: "Why did it move?" / Token Deep Investigation (default)
    else:
        target_tok = pubkey or (symbols[0] if symbols else "JUP")
        inv = record_step(
            "investigate_token_move",
            {"token": target_tok},
            lambda: investigate_token_move(target_tok),
        )
        outputs["token_investigation"] = inv
        sc = record_step(
            "scout_new_solana_pools",
            {"min_reserve_usd": 10000.0, "max_turnover": 15.0},
            lambda: scout_new_solana_pools(10000.0, 15.0),
        )
        outputs["pool_scout"] = sc
        h_pct = inv["holder_growth_14d_pct"]
        holders_str = f"{h_pct:+.2f}%" if h_pct is not None else "N/A"
        flow_bias = "Buy-side dominant" if inv["recent_tape_buy_usd"] >= inv["recent_tape_sell_usd"] else "Sell-side pressure"
        verdict = flow_bias.upper()
        summary = (
            f"Grounded Investigation for **{inv['name']} ({inv['symbol']})**: **{verdict}**.\n"
            f"• Spot Price: **${inv['price_usd']:.6g}** ({inv['change_24h_pct']:+.2f}% 24h) | Pool Depth: **${inv['top_pool_reserve_usd']:,.0f}**\n"
            f"• 24h Flow: **${inv['volume_24h_usd']:,.0f}** volume across **{inv['buyers_24h']} buyers / {inv['sellers_24h']} sellers**\n"
            f"• Recent DEX Tape (last 15 trades): **${inv['recent_tape_buy_usd']:,.0f} buys** vs **${inv['recent_tape_sell_usd']:,.0f} sells** (largest ticket: ${inv['largest_recent_trade_usd']:,.0f})\n"
            f"• 14d Holder Delta: **{holders_str}** | Top-10 Holder Share: **{inv['top10_concentration_pct']}%**"
        )

    llm_note = _optional_llm_summary(prompt, outputs)
    if llm_note:
        summary = llm_note

    snap_id = snapshot_hash({"mission": prompt, "outputs": outputs})
    return {
        "mission": prompt,
        "snapshot_hash": snap_id,
        "verdict": verdict,
        "summary": summary,
        "steps": steps,
        "outputs": outputs,
        "total_latency_ms": round((time.time() - t_start) * 1000, 1),
        "llm_enhanced": bool(llm_note),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "attribution": "Grounded in CoinGecko API, Jupiter Quote v1, and Solana Mainnet RPC",
    }


class SentinelMonitor:
    """Background 24/7 autonomous market watchdog scanning Solana trending & new pools."""

    def __init__(self, interval_sec: int = 120) -> None:
        self.interval_sec = max(30, interval_sec)
        self._lock = threading.RLock()
        self._alerts: list[dict[str, Any]] = []
        self._seen_keys: set[str] = set()
        self._last_scan: str | None = None
        self._scan_count = 0
        self._running = False
        self._thread: threading.Thread | None = None

    def scan_once(self) -> dict[str, Any]:
        """Run one grounded market watchdog sweep across trending pools and new pools."""
        scout = scout_new_solana_pools(min_reserve_usd=10000.0, max_turnover=15.0)
        core_base, _, headers = cg_config()
        gainers = safe_fetch(f"{core_base}/coins/top_gainers_losers?vs_currency=usd&duration=24h", headers, {}) or {}
        top_gainer = ((gainers.get("top_gainers") or [{}])[0])

        new_alerts: list[dict[str, Any]] = []
        ts = datetime.now(timezone.utc).isoformat()

        for pool in scout.get("trending_pools", [])[:5]:
            res = pool["reserve_usd"]
            vol = pool["volume_24h_usd"]
            turnover = (vol / res) if res > 0 else 999.0
            severity = "WARN" if (turnover > 15.0 or res < 25000) else "INFO"
            tag = "HIGH_CHURN_ALERT" if turnover > 15.0 else "TRENDING_VERIFIED"
            key = f"{tag}:{pool['address']}"
            if key not in self._seen_keys:
                self._seen_keys.add(key)
                new_alerts.append({
                    "id": snapshot_hash(key)[:8],
                    "timestamp": ts,
                    "severity": severity,
                    "tag": tag,
                    "title": f"{pool['name']} ({pool['change_24h_pct']:+.1f}% 24h)",
                    "detail": f"24h Vol ${vol:,.0f} on ${res:,.0f} liquidity ({turnover:.1f}x turnover).",
                    "pool_address": pool["address"],
                })

        if scout.get("rejected_count", 0) > 0:
            key = f"NEW_POOL_SWEEP:{scout['rejected_count']}:{scout['passed_count']}"
            if key not in self._seen_keys:
                self._seen_keys.add(key)
                new_alerts.append({
                    "id": snapshot_hash(key)[:8],
                    "timestamp": ts,
                    "severity": "INFO",
                    "tag": "LAUNCHPAD_SWEEP",
                    "title": f"New Pool Cohort: {scout['passed_count']}/{scout['screened_new_pools']} Cleared Guardrails",
                    "detail": f"Auto-rejected {scout['rejected_count']} newly created pools (<$10k reserve or >15x churn).",
                    "pool_address": "",
                })

        if top_gainer.get("symbol"):
            key = f"GAINER:{top_gainer.get('id')}:{round(safe_float(top_gainer.get('usd_24h_change')), 1)}"
            if key not in self._seen_keys:
                self._seen_keys.add(key)
                new_alerts.append({
                    "id": snapshot_hash(key)[:8],
                    "timestamp": ts,
                    "severity": "INFO",
                    "tag": "MARKET_MOVER",
                    "title": f"24h Leader: {top_gainer.get('name')} ({str(top_gainer.get('symbol')).upper()})",
                    "detail": f"{safe_float(top_gainer.get('usd_24h_change')):+.1f}% 24h at ${safe_float(top_gainer.get('usd')):.4g}.",
                    "pool_address": "",
                })

        with self._lock:
            self._alerts = (new_alerts + self._alerts)[:40]
            self._last_scan = ts
            self._scan_count += 1
            return self.status()

    def status(self) -> dict[str, Any]:
        """Return current Sentinel state and latest alerts."""
        with self._lock:
            return {
                "running": self._running,
                "interval_sec": self.interval_sec,
                "scan_count": self._scan_count,
                "last_scan": self._last_scan,
                "alerts": list(self._alerts),
            }

    def start_background(self) -> None:
        """Start daemon thread for autonomous background market monitoring."""
        if self._running:
            return
        self._running = True

        def _loop() -> None:
            while self._running:
                try:
                    self.scan_once()
                except Exception:
                    pass
                time.sleep(self.interval_sec)

        self._thread = threading.Thread(target=_loop, daemon=True, name="AegisSentinel")
        self._thread.start()
