"""Model Context Protocol (MCP) JSON-RPC 2.0 stdio server exposing Aegis Sol grounded tools."""

from __future__ import annotations

import json
import sys
from typing import Any

from aegis_tools import (
    build_solana_memo_transaction,
    investigate_token_move,
    load_env_file,
    run_trade_firewall,
    run_treasury_audit,
    scout_new_solana_pools,
    solana_rpc,
)
from agent_core import SentinelMonitor

MCP_TOOLS = [
    {
        "name": "solana_trade_firewall",
        "description": "Compare a live Jupiter Swap v1 quote against CoinGecko spot prices, pool depth, and top-holder concentration. Returns ALLOW, WARN, or BLOCK.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_token": {"type": "string", "description": "Input token symbol (SOL, USDC) or mint address"},
                "output_token": {"type": "string", "description": "Output token symbol (JUP, BONK, RAY) or mint address"},
                "amount": {"type": "number", "description": "Human-readable input amount"},
                "max_deviation_bps": {"type": "number", "description": "Max oracle spread in basis points (default 150)"},
            },
            "required": ["input_token", "output_token", "amount"],
        },
    },
    {
        "name": "audit_treasury_policy",
        "description": "Audit a Solana wallet or Squads multisig vault via Mainnet RPC & CoinGecko prices, flagging policy breaches and drafting rebalance swaps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wallet": {"type": "string", "description": "Solana public key or Squads vault address"},
                "max_single_token_pct": {"type": "number", "description": "Max weight % for any single non-stable token (default 40)"},
                "min_stable_pct": {"type": "number", "description": "Min stablecoin runway % (default 20)"},
                "min_pool_usd": {"type": "number", "description": "Min DEX pool reserve USD (default 50000)"},
            },
            "required": ["wallet"],
        },
    },
    {
        "name": "investigate_token_move",
        "description": "Investigate why a Solana token moved using CoinGecko pool depth, last 15 DEX trades, 14d holder growth, and whale concentration.",
        "inputSchema": {
            "type": "object",
            "properties": {"token": {"type": "string", "description": "Token symbol (JUP, BONK) or Solana mint address"}},
            "required": ["token"],
        },
    },
    {
        "name": "scout_new_solana_pools",
        "description": "Screen newest Solana DEX pools and trending pools against minimum liquidity and turnover churn guardrails.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "min_reserve_usd": {"type": "number", "description": "Minimum liquidity USD (default 10000)"},
                "max_turnover": {"type": "number", "description": "Max 24h Volume/Reserve ratio (default 15)"},
            },
        },
    },
    {
        "name": "sentinel_market_scan",
        "description": "Run an autonomous Sentinel watchdog sweep across trending pools, new pools, and 24h market gainers.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "build_solana_attestation_memo",
        "description": "Build an unsigned base64 Solana SPL Memo transaction attesting an Aegis Sol check on Mainnet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "payer": {"type": "string", "description": "Solana fee-payer public key"},
                "memo": {"type": "string", "description": "Memo string to embed onchain"},
            },
            "required": ["payer", "memo"],
        },
    },
]


def dispatch_mcp_tool(name: str, args: dict[str, Any]) -> Any:
    """Execute one named MCP tool with grounded live data."""
    if name == "solana_trade_firewall":
        return run_trade_firewall(
            args["input_token"],
            args["output_token"],
            float(args["amount"]),
            float(args.get("max_deviation_bps", 150.0)),
        )
    if name == "audit_treasury_policy":
        return run_treasury_audit(
            args["wallet"],
            float(args.get("max_single_token_pct", 40.0)),
            float(args.get("min_stable_pct", 20.0)),
            float(args.get("min_pool_usd", 50000.0)),
        )
    if name == "investigate_token_move":
        return investigate_token_move(args["token"])
    if name == "scout_new_solana_pools":
        return scout_new_solana_pools(
            float(args.get("min_reserve_usd", 10000.0)),
            float(args.get("max_turnover", 15.0)),
        )
    if name == "sentinel_market_scan":
        return SentinelMonitor().scan_once()
    if name == "build_solana_attestation_memo":
        bh = ((solana_rpc("getLatestBlockhash", [{"commitment": "confirmed"}]) or {}).get("value") or {}).get("blockhash")
        if not bh:
            raise RuntimeError("Failed to fetch Solana blockhash.")
        tx_b64 = build_solana_memo_transaction(args["payer"], bh, args["memo"])
        return {"transaction": tx_b64, "blockhash": bh, "memo": args["memo"]}
    raise ValueError(f"Unknown MCP tool: {name}")


def handle_rpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "aegis-sol", "version": "1.0.0"},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        t_name = params.get("name") or ""
        t_args = params.get("arguments") or {}
        try:
            out = dispatch_mcp_tool(t_name, t_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(out, indent=2)}], "isError": False},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    """Run JSON-RPC 2.0 stdio loop for MCP clients."""
    load_env_file()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            resp = handle_rpc_message(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
