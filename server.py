"""Aegis Sol - HTTP Server for Autonomous Agent Console, Trade Firewall, Sentinel & Solana Blinks."""

from __future__ import annotations

import json
import os
import urllib.parse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from aegis_tools import (
    build_solana_memo_transaction,
    load_env_file,
    run_trade_firewall,
    run_treasury_audit,
    safe_float,
    solana_rpc,
)
from agent_core import SentinelMonitor, run_agent_mission

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
SENTINEL = SentinelMonitor(interval_sec=120)


class AegisSolHandler(SimpleHTTPRequestHandler):
    """HTTP handler for Aegis Sol API, static UI, and Solana Actions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept")
        self.send_header("X-Action-Version", "2.1.3")
        self.send_header("X-Blockchain-Ids", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        return json.loads(raw)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/actions.json":
            self._send_json({"rules": [{"pathPattern": "/api/actions/**", "apiPath": "/api/actions/**"}]})
            return

        if path == "/api/health":
            self._send_json({"ok": True, "service": "aegis-sol", "sentinel_scans": SENTINEL.status()["scan_count"]})
            return

        if path == "/api/firewall":
            in_tok = (qs.get("input") or ["SOL"])[0]
            out_tok = (qs.get("output") or ["JUP"])[0]
            amt = safe_float((qs.get("amount") or ["10"])[0], 10.0)
            max_bps = safe_float((qs.get("maxDeviationBps") or ["150"])[0], 150.0)
            try:
                res = run_trade_firewall(in_tok, out_tok, amt, max_deviation_bps=max_bps)
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/treasury-audit":
            wallet = (qs.get("wallet") or ["EXJHiMkj6NRFDfhWBMKccHNwdSpCT7tdvQeRf87yHm6T"])[0]
            max_single = safe_float((qs.get("maxSinglePct") or ["40"])[0], 40.0)
            min_stable = safe_float((qs.get("minStablePct") or ["20"])[0], 20.0)
            min_pool = safe_float((qs.get("minPoolUsd") or ["50000"])[0], 50000.0)
            try:
                res = run_treasury_audit(wallet, max_single, min_stable, min_pool)
                self._send_json(res)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/sentinel":
            self._send_json(SENTINEL.status())
            return

        if path == "/api/actions/firewall":
            verdict = (qs.get("verdict") or ["ALLOW"])[0]
            pair = (qs.get("pair") or ["SOL-JUP"])[0]
            self._send_json({
                "type": "action",
                "icon": "https://coin-images.coingecko.com/coins/images/4128/large/solana.png",
                "title": "Aegis Sol — Guardrail & Policy Attestation",
                "description": f"Sign a Solana SPL Memo attesting Aegis Sol decision ({verdict}) for {pair}.",
                "label": f"Attest {verdict} on Solana",
                "links": {
                    "actions": [
                        {
                            "type": "transaction",
                            "label": f"Attest {pair} ({verdict})",
                            "href": f"/api/actions/firewall?verdict={urllib.parse.quote(verdict)}&pair={urllib.parse.quote(pair)}",
                        }
                    ]
                },
            })
            return

        if path == "/":
            target = STATIC_DIR / "index.html"
            raw = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        super().do_GET()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/agent/run":
            try:
                body = self._read_json_body()
                mission = (body.get("mission") or "").strip()
                if not mission:
                    self._send_json({"error": "Missing mission prompt."}, status=HTTPStatus.BAD_REQUEST)
                    return
                res = run_agent_mission(mission)
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/sentinel/scan":
            try:
                self._send_json(SENTINEL.scan_once())
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/actions/firewall":
            try:
                body = self._read_json_body()
                account = (body.get("account") or "").strip()
                if not account:
                    self._send_json({"error": "Missing Solana account public key."}, status=HTTPStatus.BAD_REQUEST)
                    return
                verdict = (body.get("verdict") or (qs.get("verdict") or ["ALLOW"])[0]).strip()
                pair = (body.get("pair") or (qs.get("pair") or ["SOL-JUP"])[0]).strip()
                memo = f"AegisSol|Firewall:{verdict}|Pair:{pair}"
                bh = ((solana_rpc("getLatestBlockhash", [{"commitment": "confirmed"}]) or {}).get("value") or {}).get("blockhash")
                if not bh:
                    raise RuntimeError("Failed to fetch Solana blockhash.")
                tx_b64 = build_solana_memo_transaction(account, bh, memo)
                self._send_json({
                    "type": "transaction",
                    "transaction": tx_b64,
                    "message": f"SPL Memo transaction prepared for {pair} ({verdict}).",
                })
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_GATEWAY)
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def run_server(port: int = 8770) -> None:
    """Start Aegis Sol HTTP server and background Sentinel loop."""
    load_env_file()
    SENTINEL.interval_sec = int(os.environ.get("SENTINEL_INTERVAL_SEC", "120"))
    SENTINEL.start_background()
    actual_port = int(os.environ.get("PORT", str(port)))
    server = ThreadingHTTPServer(("127.0.0.1", actual_port), AegisSolHandler)
    print(f"Aegis Sol running at http://127.0.0.1:{actual_port}")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
