# Aegis Sol — Autonomous Solana Treasury & Trade Firewall Agent

**Aegis Sol** is a grounded autonomous AI agent, execution firewall, DAO treasury policy watchdog, and native **Model Context Protocol (MCP) server** for Solana. Instead of trusting unverified LLM outputs or blindly routing swaps into thin pools, Aegis Sol forces every agent decision through deterministic **CoinGecko API**, **Jupiter Swap v1**, and **Solana Mainnet RPC** verification—complete with step-by-step tool telemetry, **Squads v4** rebalance drafts, a 24/7 market Sentinel daemon, and **Solana Action / Blink** SPL Memo attestations.

Built for the **Superteam × CoinGecko Long Tail Hackathon** (*AI Agents* track).

---

## Core Capabilities

1. **Autonomous Multi-Tool Mission Engine (`agent_core.py`)**
   - Plans and executes grounded multi-step investigations (`Swap Firewall`, `DAO Treasury Policy Audit`, `Why Did It Move?`, `New-Pool Scout`) with full latency, endpoint, and citation traces.
   - Works 100% deterministically out-of-the-box with zero fabricated numbers, and supports optional OpenAI-compatible LLM narrative synthesis over verified tool outputs (`OPENAI_API_KEY`).

2. **Jupiter vs. CoinGecko Agent Trade Firewall (`aegis_tools.py`)**
   - Compares live **Jupiter Quote v1** (`lite-api.jup.ag/swap/v1/quote`) execution rates against **CoinGecko Onchain Token Oracle** spot prices (`/tokens/multi`), pool reserve depth (`/pools`), and top-10 whale concentration (`/top_holders`).
   - Automatically returns **`ALLOW`**, **`WARN`**, or **`BLOCK`** when oracle deviation exceeds basis-point policy limits, pool liquidity is below safety floors, or price impact spikes.

3. **DAO & Squads Treasury Watchdog (`run_treasury_audit`)**
   - Audits any Solana wallet or Squads multisig vault via **Solana Mainnet RPC** (`getBalance`, `getTokenAccountsByOwner` across SPL Token & Token-2022).
   - Evaluates configurable guardrails (*Max Single-Token Weight %*, *Min Stablecoin Runway %*, *Min Pool Depth $*), computes exact trim sizes, verifies rebalance swaps against Jupiter/CoinGecko, and outputs a ready-to-execute **Squads v4 Proposal JSON**.

4. **24/7 Autonomous Market Sentinel & Native MCP Server (`mcp_server.py`)**
   - Background Sentinel daemon (`SentinelMonitor`) continuously scans CoinGecko `trending_pools`, `new_pools`, and `top_gainers_losers` to flag high-churn traps (>15x turnover) and newly launched pools.
   - Exposes **6 MCP tools** over JSON-RPC 2.0 stdio (`solana_trade_firewall`, `audit_treasury_policy`, `investigate_token_move`, `scout_new_solana_pools`, `sentinel_market_scan`, `build_solana_attestation_memo`) for Claude Code, Cursor, or any MCP client.

5. **Solana Actions / Blinks Research Attestation (`/actions.json`, `/api/actions/firewall`)**
   - Generates valid unsigned base64 legacy transactions invoking the **SPL Memo Program** (`MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`) to attest firewall verdicts on Solana Mainnet.

---

## Screenshots

| Agent Mission Control & Tool Trace | Jupiter vs. CoinGecko Trade Firewall & Blink |
|---|---|
| ![Agent Mission Control](docs/screenshots/01-agent-mission-control.png) | ![Trade Firewall and Blink](docs/screenshots/02-trade-firewall-blink.png) |

| DAO Treasury & Squads Rebalance Guard | 24/7 Sentinel Feed & MCP Server |
|---|---|
| ![Treasury and Squads Guard](docs/screenshots/03-treasury-squads-guard.png) | ![Sentinel and MCP Server](docs/screenshots/04-sentinel-mcp-server.png) |

---

## How CoinGecko API is Used

Aegis Sol uses CoinGecko Pro/Analyst API endpoints across all agent tools and autonomous sweeps, with clear CoinGecko attribution in the UI footer and outputs:

- `GET /api/v3/onchain/networks/solana/tokens/multi/{mints}` — Spot USD oracle reference for Jupiter quote deviation checks and live SPL wallet valuation.
- `GET /api/v3/onchain/networks/solana/tokens/{mint}/info`, `/pools`, `/top_holders`, `/holders_chart` — Token decimals, pool reserve depth, 14-day holder growth, and whale concentration checks.
- `GET /api/v3/onchain/networks/solana/pools/{pool}/trades` — Recent DEX buy/sell tape and ticket sizes for `"Why did it move?"` investigations.
- `GET /api/v3/onchain/networks/solana/new_pools`, `/trending_pools`, and `/api/v3/coins/top_gainers_losers` — 24/7 Sentinel screening against thin liquidity and turnover churn.

---

## How Solana is Used

- **Solana Mainnet JSON-RPC (`aegis_tools.py`):** Queries `getBalance`, `getTokenAccountsByOwner` (SPL Token + Token-2022), `getTokenSupply`, and `getLatestBlockhash`.
- **Jupiter Swap v1 Integration:** Fetches real multi-hop AMM routes and `priceImpactPct` from `lite-api.jup.ag/swap/v1/quote` for pre-trade verification and treasury rebalance sizing.
- **Solana Actions / Blinks (`server.py`):** Serves `/actions.json` and `/api/actions/firewall` (Solana Actions v2.1.3) to serialize unsigned base64 SPL Memo attestation transactions.

---

## Quick Start

### 1. Setup
```bash
git clone https://github.com/arianc63/aegis-sol.git
cd aegis-sol
cp .env.example .env
```

Edit `.env` (never commit `.env`):
```env
COINGECKO_API_KEY=your_coingecko_api_key_here
COINGECKO_API_TIER=pro
SOLANA_RPC_URL=https://api.mainnet-beta.solana.com
PORT=8770
```

### 2. Run the Agent Console & 24/7 Sentinel
```bash
python server.py
```
Open **http://127.0.0.1:8770**.

### 3. Use as an MCP Server (Claude Code / Cursor)
Add to your MCP config (`mcpServers`):
```json
{
  "mcpServers": {
    "aegis-sol": {
      "command": "python",
      "args": ["mcp_server.py"],
      "env": {
        "COINGECKO_API_KEY": "your_coingecko_api_key_here",
        "COINGECKO_API_TIER": "pro"
      }
    }
  }
}
```

### 4. Run Automated Tests
```bash
python -m unittest test_aegis.py -v
```

---

## Attribution

Market & onchain data powered by **[CoinGecko API](https://www.coingecko.com/en/api)**. Execution quotes via Jupiter v1. Onchain state via Solana Mainnet RPC.
