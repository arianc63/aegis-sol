"""Automated unit tests for Aegis Sol firewall, treasury watchdog, Solana Memo tx, and MCP server."""

import base64
import unittest

from aegis_tools import (
    JUP_MINT,
    MEMO_PROGRAM_ID,
    USDC_MINT,
    WSOL_MINT,
    b58decode,
    build_solana_memo_transaction,
    evaluate_trade_firewall,
    evaluate_treasury_policy,
)
from mcp_server import handle_rpc_message


class TestAegisSol(unittest.TestCase):
    """Verify Aegis Sol policy math, MCP protocol, and Solana serialization."""

    def test_firewall_allow_and_block(self) -> None:
        jup_quote_ok = {
            "inAmount": "10000000000",  # 10 SOL
            "outAmount": "3000000000",  # 3000 JUP (300 JUP/SOL)
            "priceImpactPct": "0.001",
            "swapUsdValue": "630.0",
            "routePlan": [{"swapInfo": {"label": "Whirlpool"}}],
        }
        res_ok = evaluate_trade_firewall(
            "SOL", "JUP", 10.0, 63.0, 0.21, jup_quote_ok, 9, 6, 3000000.0, 50.0, max_deviation_bps=150.0
        )
        self.assertEqual(res_ok["decision"], "ALLOW")
        self.assertEqual(res_ok["oracle_deviation_bps"], 0.0)

        # Bad quote: 20% worse rate (-2000 bps) & thin pool
        jup_quote_bad = {
            "inAmount": "10000000000",
            "outAmount": "2400000000",
            "priceImpactPct": "0.035",
            "swapUsdValue": "630.0",
            "routePlan": [{"swapInfo": {"label": "ThinAMM"}}],
        }
        res_bad = evaluate_trade_firewall(
            "SOL", "JUP", 10.0, 63.0, 0.21, jup_quote_bad, 9, 6, 5000.0, 88.0, max_deviation_bps=150.0
        )
        self.assertEqual(res_bad["decision"], "BLOCK")
        self.assertTrue(len(res_bad["reasons"]) >= 3)

    def test_treasury_policy_violations_and_compliant(self) -> None:
        holdings = [
            {"symbol": "JUP", "mint": JUP_MINT, "balance": 1000, "price_usd": 0.8, "value_usd": 800.0, "reserve_usd": 3000000.0},
            {"symbol": "USDC", "mint": USDC_MINT, "balance": 100, "price_usd": 1.0, "value_usd": 100.0, "reserve_usd": 50000000.0},
            {"symbol": "SOL", "mint": WSOL_MINT, "balance": 1.0, "price_usd": 100.0, "value_usd": 100.0, "reserve_usd": 50000000.0},
        ]
        res = evaluate_treasury_policy("Vault111", holdings, max_single_token_pct=40.0, min_stable_pct=20.0)
        self.assertEqual(res["policy_status"], "ACTION_REQUIRED")
        self.assertEqual(res["rebalance_actions"][0]["from_symbol"], "JUP")
        self.assertEqual(res["rebalance_actions"][0]["amount_usd"], 400.0)

        healthy = [
            {"symbol": "SOL", "mint": WSOL_MINT, "balance": 3.0, "price_usd": 100.0, "value_usd": 300.0, "reserve_usd": 50000000.0},
            {"symbol": "JUP", "mint": JUP_MINT, "balance": 300.0, "price_usd": 1.0, "value_usd": 300.0, "reserve_usd": 3000000.0},
            {"symbol": "USDC", "mint": USDC_MINT, "balance": 400.0, "price_usd": 1.0, "value_usd": 400.0, "reserve_usd": 50000000.0},
        ]
        res_ok = evaluate_treasury_policy("Vault111", healthy, max_single_token_pct=40.0, min_stable_pct=20.0)
        self.assertEqual(res_ok["policy_status"], "COMPLIANT")
        self.assertEqual(len(res_ok["violations"]), 0)

    def test_mcp_protocol_and_solana_memo(self) -> None:
        init_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "aegis-sol")
        tools_resp = handle_rpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        self.assertEqual(len(tools_resp["result"]["tools"]), 6)

        payer = "EXJHiMkj6NRFDfhWBMKccHNwdSpCT7tdvQeRf87yHm6T"
        tx_b64 = build_solana_memo_transaction(payer, "11111111111111111111111111111111", "AegisSol|ALLOW")
        raw = base64.b64decode(tx_b64)
        self.assertIn(b58decode(MEMO_PROGRAM_ID), raw)


if __name__ == "__main__":
    unittest.main()
