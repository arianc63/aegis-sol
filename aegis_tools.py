"""Grounded data tools, policy evaluators, Jupiter/CoinGecko firewall, and Solana transaction builder for Aegis Sol."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
WSOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT_MINT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
JUP_MINT = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
RAY_MINT = "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R"
PYTH_MINT = "HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3"

STABLE_MINTS = {
    USDC_MINT,
    USDT_MINT,
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",  # PYUSD
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",   # USDS
}

KNOWN_TOKENS = {
    "SOL": {"mint": WSOL_MINT, "decimals": 9, "cg_id": "solana"},
    "USDC": {"mint": USDC_MINT, "decimals": 6, "cg_id": "usd-coin"},
    "USDT": {"mint": USDT_MINT, "decimals": 6, "cg_id": "tether"},
    "JUP": {"mint": JUP_MINT, "decimals": 6, "cg_id": "jupiter-exchange-solana"},
    "BONK": {"mint": BONK_MINT, "decimals": 5, "cg_id": "bonk"},
    "RAY": {"mint": RAY_MINT, "decimals": 6, "cg_id": "raydium"},
    "PYTH": {"mint": PYTH_MINT, "decimals": 6, "cg_id": "pyth-network"},
}

SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
SPL_TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
MEMO_PROGRAM_ID = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_INDEX = {c: i for i, c in enumerate(_B58_ALPHABET)}


def load_env_file() -> None:
    """Load key=value pairs from .env without overriding existing environment variables."""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def safe_float(val: Any, default: float = 0.0) -> float:
    """Convert numeric input safely into a finite float."""
    try:
        if val is None or val == "":
            return default
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    """Convert integer input safely."""
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (TypeError, ValueError):
        return default


def b58decode(text: str) -> bytes:
    """Decode a Base58 string into raw bytes."""
    num = 0
    for ch in text.strip():
        if ch not in _B58_INDEX:
            raise ValueError(f"Invalid base58 character: {ch}")
        num = num * 58 + _B58_INDEX[ch]
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num > 0 else b""
    leading_zeros = len(text) - len(text.lstrip("1"))
    return (b"\x00" * leading_zeros) + raw


def _encode_short_vec(length: int) -> bytes:
    """Encode an integer in Solana compact-u16 short_vec format."""
    out = bytearray()
    val = length
    while True:
        elem = val & 0x7F
        val >>= 7
        if val == 0:
            out.append(elem)
            break
        out.append(elem | 0x80)
    return bytes(out)


def build_solana_memo_transaction(payer_pubkey: str, recent_blockhash: str, memo_text: str) -> str:
    """Serialize an unsigned Solana legacy transaction invoking SPL Memo."""
    payer_bytes = b58decode(payer_pubkey)
    memo_prog_bytes = b58decode(MEMO_PROGRAM_ID)
    bh_bytes = b58decode(recent_blockhash)
    if len(payer_bytes) != 32 or len(bh_bytes) != 32:
        raise ValueError("Invalid Solana public key or blockhash length.")
    memo_bytes = memo_text.encode("utf-8")[:240]
    header = bytes([1, 0, 1])
    account_keys = _encode_short_vec(2) + payer_bytes + memo_prog_bytes
    instruction = bytes([1]) + _encode_short_vec(1) + bytes([0]) + _encode_short_vec(len(memo_bytes)) + memo_bytes
    msg = header + account_keys + bh_bytes + _encode_short_vec(1) + instruction
    tx = _encode_short_vec(1) + (b"\x00" * 64) + msg
    return base64.b64encode(tx).decode("ascii")


def cg_config() -> tuple[str, str, dict[str, str]]:
    """Return CoinGecko core base, onchain base, and auth headers."""
    api_key = os.environ.get("COINGECKO_API_KEY", "").strip()
    tier = os.environ.get("COINGECKO_API_TIER", "pro").strip().lower()
    headers = {"Accept": "application/json", "User-Agent": "AegisSolAgent/1.0"}
    if api_key and tier == "pro":
        headers["x-cg-pro-api-key"] = api_key
        return "https://pro-api.coingecko.com/api/v3", "https://pro-api.coingecko.com/api/v3/onchain", headers
    if api_key:
        headers["x-cg-demo-api-key"] = api_key
        return "https://api.coingecko.com/api/v3", "https://api.coingecko.com/api/v3/onchain", headers
    return "https://api.coingecko.com/api/v3", "https://api.geckoterminal.com/api/v2", headers


def fetch_json(url: str, headers: dict[str, str] | None = None, payload: dict | None = None, timeout: int = 16) -> Any:
    """Perform HTTP GET/POST JSON request."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json", "User-Agent": "AegisSolAgent/1.0"}
    if headers:
        req_headers.update(headers)
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST" if payload else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def safe_fetch(url: str, headers: dict[str, str] | None = None, default: Any = None) -> Any:
    """Fetch JSON safely, returning default on error."""
    try:
        return fetch_json(url, headers=headers)
    except Exception:
        return default


def solana_rpc(method: str, params: list[Any]) -> Any:
    """Call Solana Mainnet JSON-RPC."""
    rpc_url = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com").strip()
    res = fetch_json(rpc_url, payload={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=16)
    if "error" in res:
        raise RuntimeError(res["error"].get("message") or str(res["error"]))
    return res.get("result")


def resolve_mint_and_decimals(symbol_or_mint: str) -> tuple[str, int, str]:
    """Resolve a token symbol (e.g. SOL, JUP) or Solana mint address to (mint, decimals, symbol)."""
    cleaned = symbol_or_mint.strip()
    upper = cleaned.upper()
    if upper in KNOWN_TOKENS:
        info = KNOWN_TOKENS[upper]
        return info["mint"], info["decimals"], upper

    _, onchain_base, headers = cg_config()
    enc = urllib.parse.quote(cleaned, safe="")
    info_resp = safe_fetch(f"{onchain_base}/networks/solana/tokens/{enc}/info", headers=headers, default={}) or {}
    attrs = (info_resp.get("data") or {}).get("attributes") or {}
    decimals = safe_int(attrs.get("decimals"), -1)
    symbol = (attrs.get("symbol") or cleaned[:6]).upper()
    if decimals >= 0:
        return cleaned, decimals, symbol

    # Fallback: query Solana Mainnet RPC getTokenSupply for mint decimals
    supply = solana_rpc("getTokenSupply", [cleaned])
    dec = safe_int(((supply or {}).get("value") or {}).get("decimals"), 6)
    return cleaned, dec, symbol


def evaluate_trade_firewall(
    input_symbol: str,
    output_symbol: str,
    amount_ui: float,
    cg_in_price: float,
    cg_out_price: float,
    jup_quote: dict[str, Any],
    in_decimals: int,
    out_decimals: int,
    out_pool_reserve_usd: float,
    out_top10_pct: float,
    max_deviation_bps: float = 150.0,
) -> dict[str, Any]:
    """Pure firewall evaluation comparing Jupiter execution quote vs. CoinGecko spot oracle & pool risk."""
    in_raw = safe_float(jup_quote.get("inAmount"))
    out_raw = safe_float(jup_quote.get("outAmount"))
    in_human = in_raw / (10 ** in_decimals) if in_raw > 0 else amount_ui
    out_human = out_raw / (10 ** out_decimals) if out_raw > 0 else 0.0

    jup_exec_rate = (out_human / in_human) if in_human > 0 else 0.0
    cg_expected_rate = (cg_in_price / cg_out_price) if (cg_in_price > 0 and cg_out_price > 0) else 0.0
    deviation_bps = (
        ((jup_exec_rate - cg_expected_rate) / cg_expected_rate) * 10000.0
        if cg_expected_rate > 0 and jup_exec_rate > 0
        else 0.0
    )

    trade_usd = safe_float(jup_quote.get("swapUsdValue")) or (in_human * cg_in_price)
    price_impact_pct = abs(safe_float(jup_quote.get("priceImpactPct")) * 100.0)
    depth_ratio_pct = (trade_usd / out_pool_reserve_usd * 100.0) if out_pool_reserve_usd > 0 else 100.0

    route_labels = [
        ((step.get("swapInfo") or {}).get("label") or "Unknown")
        for step in (jup_quote.get("routePlan") or [])
    ]

    reasons: list[str] = []
    decision = "ALLOW"

    if abs(deviation_bps) > max_deviation_bps:
        decision = "BLOCK"
        reasons.append(
            f"Oracle deviation {deviation_bps:+.1f} bps exceeds policy threshold ±{max_deviation_bps:.0f} bps."
        )
    elif abs(deviation_bps) > max_deviation_bps * 0.6:
        decision = "WARN"
        reasons.append(f"Moderate oracle spread ({deviation_bps:+.1f} bps vs CoinGecko spot).")

    if out_pool_reserve_usd < 10000:
        decision = "BLOCK"
        reasons.append(f"Destination pool liquidity (${out_pool_reserve_usd:,.0f}) is below $10,000 safety floor.")
    elif depth_ratio_pct > 5.0:
        if decision != "BLOCK":
            decision = "WARN"
        reasons.append(f"Trade size consumes {depth_ratio_pct:.2f}% of top pool liquidity (slippage risk).")

    if price_impact_pct > 2.0:
        decision = "BLOCK"
        reasons.append(f"Jupiter price impact {price_impact_pct:.2f}% exceeds 2.0% ceiling.")

    if out_top10_pct > 80.0:
        if decision == "ALLOW":
            decision = "WARN"
        reasons.append(f"Top-10 holder concentration is elevated ({out_top10_pct:.1f}%).")

    if not reasons:
        reasons.append(
            f"Execution aligns within {deviation_bps:+.1f} bps of CoinGecko spot with ${out_pool_reserve_usd:,.0f} pool depth."
        )

    return {
        "decision": decision,
        "reasons": reasons,
        "input_symbol": input_symbol,
        "output_symbol": output_symbol,
        "amount_in": round(in_human, 6),
        "estimated_out": round(out_human, 6),
        "trade_usd": round(trade_usd, 2),
        "cg_in_price_usd": cg_in_price,
        "cg_out_price_usd": cg_out_price,
        "jup_exec_rate": round(jup_exec_rate, 6),
        "cg_expected_rate": round(cg_expected_rate, 6),
        "oracle_deviation_bps": round(deviation_bps, 2),
        "price_impact_pct": round(price_impact_pct, 4),
        "pool_depth_ratio_pct": round(depth_ratio_pct, 3),
        "out_pool_reserve_usd": round(out_pool_reserve_usd, 2),
        "out_top10_concentration_pct": round(out_top10_pct, 2),
        "route_labels": route_labels,
    }


def run_trade_firewall(
    input_token: str,
    output_token: str,
    amount_ui: float,
    max_deviation_bps: float = 150.0,
) -> dict[str, Any]:
    """Execute live Jupiter quote + CoinGecko spot/pool/holder verification."""
    t0 = time.time()
    in_mint, in_dec, in_sym = resolve_mint_and_decimals(input_token)
    out_mint, out_dec, out_sym = resolve_mint_and_decimals(output_token)
    raw_amount = max(1, int(round(amount_ui * (10 ** in_dec))))

    _, onchain_base, headers = cg_config()
    jup_base = os.environ.get("JUPITER_QUOTE_URL", "https://lite-api.jup.ag/swap/v1/quote").strip()
    jup_url = f"{jup_base}?inputMint={in_mint}&outputMint={out_mint}&amount={raw_amount}&slippageBps=50"
    mints_q = urllib.parse.quote(f"{in_mint},{out_mint}", safe=",")

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_jup = pool.submit(fetch_json, jup_url)
        f_multi = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/multi/{mints_q}", headers, {})
        f_pools = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{out_mint}/pools", headers, {})
        f_top = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{out_mint}/top_holders", headers, {})
        jup_quote = f_jup.result()
        multi_p = f_multi.result() or {}
        pools_p = f_pools.result() or {}
        top_p = f_top.result() or {}

    token_map = {
        ((it.get("attributes") or {}).get("address") or ""): (it.get("attributes") or {})
        for it in (multi_p.get("data") or [])
    }
    cg_in_px = safe_float((token_map.get(in_mint) or {}).get("price_usd"))
    cg_out_px = safe_float((token_map.get(out_mint) or {}).get("price_usd"))

    pools_list = pools_p.get("data") or []
    top_reserve = max((safe_float((p.get("attributes") or {}).get("reserve_in_usd")) for p in pools_list), default=0.0)
    holders_list = (((top_p.get("data") or {}).get("attributes") or {}).get("holders") or [])
    top10_pct = sum(safe_float(h.get("percentage")) for h in holders_list[:10])

    verdict = evaluate_trade_firewall(
        in_sym,
        out_sym,
        amount_ui,
        cg_in_px,
        cg_out_px,
        jup_quote,
        in_dec,
        out_dec,
        top_reserve,
        top10_pct,
        max_deviation_bps=max_deviation_bps,
    )
    verdict["input_mint"] = in_mint
    verdict["output_mint"] = out_mint
    verdict["checked_at"] = datetime.now(timezone.utc).isoformat()
    verdict["latency_ms"] = round((time.time() - t0) * 1000, 1)
    verdict["sources"] = [
        "Jupiter Quote v1 (lite-api.jup.ag/swap/v1/quote)",
        "CoinGecko Onchain Multi-Token Oracle (/tokens/multi)",
        "CoinGecko Onchain Pools & Top Holders (/pools, /top_holders)",
    ]
    return verdict


def evaluate_treasury_policy(
    wallet: str,
    holdings: list[dict[str, Any]],
    max_single_token_pct: float = 40.0,
    min_stable_pct: float = 20.0,
    min_pool_usd: float = 50000.0,
) -> dict[str, Any]:
    """Pure DAO/Squads treasury policy evaluator & rebalance calculator."""
    total_usd = sum(p["value_usd"] for p in holdings)
    stable_usd = sum(p["value_usd"] for p in holdings if p["mint"] in STABLE_MINTS)
    stable_pct = (stable_usd / total_usd * 100.0) if total_usd > 0 else 0.0

    violations: list[dict[str, Any]] = []
    rebalance_actions: list[dict[str, Any]] = []

    if stable_pct < min_stable_pct and total_usd > 0:
        deficit_usd = (min_stable_pct / 100.0) * total_usd - stable_usd
        violations.append({
            "rule": "MIN_STABLE_RUNWAY",
            "severity": "HIGH",
            "detail": f"Stablecoin share is {stable_pct:.1f}%, below {min_stable_pct:.0f}% policy floor (shortfall ${deficit_usd:,.2f}).",
        })

    for pos in holdings:
        weight = (pos["value_usd"] / total_usd * 100.0) if total_usd > 0 else 0.0
        pos["weight_pct"] = round(weight, 2)
        if pos["mint"] not in STABLE_MINTS and weight > max_single_token_pct:
            excess_usd = ((weight - max_single_token_pct) / 100.0) * total_usd
            excess_units = (excess_usd / pos["price_usd"]) if pos["price_usd"] > 0 else 0.0
            violations.append({
                "rule": "MAX_SINGLE_TOKEN_CAP",
                "severity": "HIGH",
                "detail": f"{pos['symbol']} represents {weight:.1f}% of treasury (> {max_single_token_pct:.0f}% cap). Excess: ${excess_usd:,.2f}.",
            })
            rebalance_actions.append({
                "action": "SWAP_TO_USDC",
                "from_symbol": pos["symbol"],
                "from_mint": pos["mint"],
                "to_symbol": "USDC",
                "to_mint": USDC_MINT,
                "amount_tokens": round(excess_units, 4),
                "amount_usd": round(excess_usd, 2),
                "reason": f"Trim {pos['symbol']} from {weight:.1f}% down to {max_single_token_pct:.0f}% policy limit.",
            })
        if pos["mint"] != WSOL_MINT and pos["mint"] not in STABLE_MINTS and pos["value_usd"] >= 10.0 and pos["reserve_usd"] < min_pool_usd:
            violations.append({
                "rule": "MIN_POOL_LIQUIDITY",
                "severity": "MEDIUM",
                "detail": f"{pos['symbol']} (${pos['value_usd']:,.2f}) sits in a pool with ${pos['reserve_usd']:,.0f} liquidity (< ${min_pool_usd:,.0f}).",
            })

    status = "COMPLIANT" if not violations else ("ACTION_REQUIRED" if any(v["severity"] == "HIGH" for v in violations) else "WARNING")
    squads_proposal = {
        "protocol": "Squads v4 Treasury Policy Proposal",
        "vault": wallet,
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "proposed_swaps": rebalance_actions,
    }

    return {
        "wallet": wallet,
        "policy_status": status,
        "total_usd": round(total_usd, 2),
        "stable_usd": round(stable_usd, 2),
        "stable_pct": round(stable_pct, 2),
        "violations": violations,
        "rebalance_actions": rebalance_actions,
        "squads_proposal": squads_proposal,
        "holdings": holdings,
    }


def run_treasury_audit(
    wallet: str,
    max_single_token_pct: float = 40.0,
    min_stable_pct: float = 20.0,
    min_pool_usd: float = 50000.0,
) -> dict[str, Any]:
    """Audit a live Solana wallet/Squads vault against policy guardrails and check rebalance quotes."""
    addr = wallet.strip()
    if len(addr) < 32 or len(addr) > 44:
        raise ValueError("Invalid Solana wallet or Squads vault address.")

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_bal = pool.submit(solana_rpc, "getBalance", [addr, {"commitment": "confirmed"}])
        f_spl = pool.submit(solana_rpc, "getTokenAccountsByOwner", [addr, {"programId": SPL_TOKEN_PROGRAM}, {"encoding": "jsonParsed"}])
        f_spl22 = pool.submit(solana_rpc, "getTokenAccountsByOwner", [addr, {"programId": SPL_TOKEN_2022_PROGRAM}, {"encoding": "jsonParsed"}])
        lamports = (f_bal.result() or {}).get("value", 0)
        accs = ((f_spl.result() or {}).get("value") or []) + ((f_spl22.result() or {}).get("value") or [])

    sol_qty = lamports / 1e9
    spl_balances: dict[str, float] = {}
    for acc in accs:
        info = (((acc.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
        mint = info.get("mint")
        amt = safe_float((info.get("tokenAmount") or {}).get("uiAmount"))
        if mint and amt > 0:
            spl_balances[mint] = spl_balances.get(mint, 0.0) + amt

    _, onchain_base, headers = cg_config()
    mints = [WSOL_MINT] + [m for m in spl_balances if m != WSOL_MINT][:29]
    joined = urllib.parse.quote(",".join(mints), safe=",")
    multi = safe_fetch(f"{onchain_base}/networks/solana/tokens/multi/{joined}", headers=headers, default={}) or {}
    meta = {((it.get("attributes") or {}).get("address") or ""): (it.get("attributes") or {}) for it in (multi.get("data") or [])}

    sol_px = safe_float((meta.get(WSOL_MINT) or {}).get("price_usd"))
    holdings: list[dict[str, Any]] = [
        {
            "symbol": "SOL",
            "name": "Solana Native",
            "mint": WSOL_MINT,
            "balance": round(sol_qty, 4),
            "price_usd": sol_px,
            "value_usd": round(sol_qty * sol_px, 2),
            "reserve_usd": safe_float((meta.get(WSOL_MINT) or {}).get("total_reserve_in_usd")),
        }
    ]
    for mint, qty in spl_balances.items():
        at = meta.get(mint) or {}
        px = safe_float(at.get("price_usd"))
        holdings.append({
            "symbol": (at.get("symbol") or mint[:6]).upper(),
            "name": at.get("name") or "SPL Token",
            "mint": mint,
            "balance": round(qty, 4),
            "price_usd": px,
            "value_usd": round(qty * px, 2),
            "reserve_usd": safe_float(at.get("total_reserve_in_usd")),
        })

    holdings.sort(key=lambda h: h["value_usd"], reverse=True)
    valued = [h for h in holdings if h["value_usd"] > 0.05][:15]
    report = evaluate_treasury_policy(
        addr,
        valued,
        max_single_token_pct=max_single_token_pct,
        min_stable_pct=min_stable_pct,
        min_pool_usd=min_pool_usd,
    )

    # Verify top rebalance swap through the Jupiter vs. CoinGecko Trade Firewall
    if report["rebalance_actions"]:
        first_act = report["rebalance_actions"][0]
        try:
            fw = run_trade_firewall(first_act["from_mint"], USDC_MINT, min(first_act["amount_tokens"], 50000.0))
            first_act["firewall_check"] = {
                "decision": fw["decision"],
                "oracle_deviation_bps": fw["oracle_deviation_bps"],
                "price_impact_pct": fw["price_impact_pct"],
                "route": fw["route_labels"],
            }
        except Exception as exc:
            first_act["firewall_check"] = {"decision": "WARN", "error": str(exc)}

    report["sources"] = [
        "Solana Mainnet RPC (getBalance, getTokenAccountsByOwner)",
        "CoinGecko Onchain Token Oracle (/tokens/multi)",
        "Jupiter Quote v1 (rebalance verification)",
    ]
    return report


def investigate_token_move(mint_or_symbol: str) -> dict[str, Any]:
    """Explain why a Solana token moved using live CoinGecko pools, trades, OHLCV, and holder growth."""
    mint, _, sym = resolve_mint_and_decimals(mint_or_symbol)
    _, onchain_base, headers = cg_config()
    enc = urllib.parse.quote(mint, safe="")

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_info = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{enc}/info", headers, {})
        f_pools = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{enc}/pools", headers, {})
        f_holders = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{enc}/holders_chart?days=14", headers, {})
        f_top = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/tokens/{enc}/top_holders", headers, {})
        info_p = f_info.result() or {}
        pools_p = f_pools.result() or {}
        holders_p = f_holders.result() or {}
        top_p = f_top.result() or {}

    pools = pools_p.get("data") or []
    if not pools:
        raise ValueError(f"No Solana DEX pools found for '{mint_or_symbol}'.")

    top_pool = pools[0]
    p_attrs = top_pool.get("attributes") or {}
    p_addr = p_attrs.get("address") or ""
    trades_p = safe_fetch(f"{onchain_base}/networks/solana/pools/{p_addr}/trades", headers=headers, default={}) or {}
    trades_raw = (trades_p.get("data") or [])[:15]

    buy_vol = sum(safe_float((t.get("attributes") or {}).get("volume_in_usd")) for t in trades_raw if (t.get("attributes") or {}).get("kind") == "buy")
    sell_vol = sum(safe_float((t.get("attributes") or {}).get("volume_in_usd")) for t in trades_raw if (t.get("attributes") or {}).get("kind") == "sell")
    largest_trade = max((safe_float((t.get("attributes") or {}).get("volume_in_usd")) for t in trades_raw), default=0.0)

    h_list = ((holders_p.get("data") or {}).get("attributes") or {}).get("token_holders_list") or []
    h_delta_pct = (
        round((safe_float(h_list[-1][1]) / safe_float(h_list[0][1]) - 1.0) * 100.0, 2)
        if len(h_list) >= 2 and safe_float(h_list[0][1]) > 0
        else None
    )

    top_holders = (((top_p.get("data") or {}).get("attributes") or {}).get("holders") or [])
    top10 = round(sum(safe_float(h.get("percentage")) for h in top_holders[:10]), 2)

    px = safe_float(p_attrs.get("base_token_price_usd"))
    chg24 = safe_float((p_attrs.get("price_change_percentage") or {}).get("h24"))
    vol24 = safe_float((p_attrs.get("volume_usd") or {}).get("h24"))
    res_usd = safe_float(p_attrs.get("reserve_in_usd"))
    tx24 = (p_attrs.get("transactions") or {}).get("h24") or {}

    info_attrs = (info_p.get("data") or {}).get("attributes") or {}
    return {
        "symbol": (info_attrs.get("symbol") or sym).upper(),
        "name": info_attrs.get("name") or sym,
        "mint": mint,
        "price_usd": px,
        "change_24h_pct": chg24,
        "volume_24h_usd": round(vol24, 2),
        "top_pool_address": p_addr,
        "top_pool_reserve_usd": round(res_usd, 2),
        "buyers_24h": safe_int(tx24.get("buyers")),
        "sellers_24h": safe_int(tx24.get("sellers")),
        "recent_tape_buy_usd": round(buy_vol, 2),
        "recent_tape_sell_usd": round(sell_vol, 2),
        "largest_recent_trade_usd": round(largest_trade, 2),
        "holder_growth_14d_pct": h_delta_pct,
        "top10_concentration_pct": top10,
        "sources": [
            f"CoinGecko Pool & Trades (/pools/{p_addr}/trades)",
            "CoinGecko Holders Chart & Top Holders (/holders_chart, /top_holders)",
        ],
    }


def scout_new_solana_pools(min_reserve_usd: float = 10000.0, max_turnover: float = 15.0) -> dict[str, Any]:
    """Screen newest Solana pools and trending pools against liquidity and churn guardrails."""
    _, onchain_base, headers = cg_config()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_new = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/new_pools?page=1", headers, {})
        f_tr = pool.submit(safe_fetch, f"{onchain_base}/networks/solana/trending_pools?page=1", headers, {})
        new_p = (f_new.result() or {}).get("data") or []
        tr_p = (f_tr.result() or {}).get("data") or []

    passed: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for p in new_p[:20]:
        at = p.get("attributes") or {}
        res = safe_float(at.get("reserve_in_usd"))
        vol = safe_float((at.get("volume_usd") or {}).get("h24"))
        turnover = (vol / res) if res > 0 else 999.0
        rec = {
            "name": at.get("name") or "Unknown",
            "address": at.get("address") or "",
            "reserve_usd": round(res, 2),
            "volume_24h_usd": round(vol, 2),
            "turnover": round(turnover, 2),
            "change_24h_pct": round(safe_float((at.get("price_change_percentage") or {}).get("h24")), 2),
        }
        if res >= min_reserve_usd and turnover <= max_turnover:
            rec["reason"] = "Cleared liquidity & turnover guardrails"
            passed.append(rec)
        else:
            rec["reason"] = "Thin liquidity" if res < min_reserve_usd else "Excessive turnover churn"
            rejected.append(rec)

    trending = []
    for p in tr_p[:8]:
        at = p.get("attributes") or {}
        trending.append({
            "name": at.get("name") or "Unknown",
            "address": at.get("address") or "",
            "reserve_usd": round(safe_float(at.get("reserve_in_usd")), 2),
            "volume_24h_usd": round(safe_float((at.get("volume_usd") or {}).get("h24")), 2),
            "change_24h_pct": round(safe_float((at.get("price_change_percentage") or {}).get("h24")), 2),
        })

    return {
        "screened_new_pools": len(new_p[:20]),
        "passed_count": len(passed),
        "rejected_count": len(rejected),
        "passed": passed[:10],
        "rejected": rejected[:10],
        "trending_pools": trending,
        "sources": ["CoinGecko Onchain New Pools & Trending Pools"],
    }


def snapshot_hash(payload: Any) -> str:
    """Compute a deterministic short verification hash for an agent result."""
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]
