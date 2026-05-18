# Forex Multi-Agent

A forex trading bot for Windows connected to MetaTrader 5 (MT5). For each symbol, it runs a LangGraph pipeline: live data, technical signals, risk checks, and optional order placement. You can run it from the console or the CustomTkinter dashboard.

## Features

- Live candles, bid/ask, and spread from MT5
- RSI, MACD, moving averages, Bollinger Bands, and ATR
- Risk checks with spread, margin, and position limits
- Multiple symbols in one cycle (default: EURUSD, GBPUSD, USDJPY, XAUUSD)
- Dark-theme GUI: account snapshot, per-symbol signals, and live logs

## Architecture

Each symbol is processed in this order:

```
Data Agent → Signal Agent → Risk Agent → Trade Agent
```

| Agent | Role |
| --- | --- |
| Data Agent | Loads candles and tick data from MT5 |
| Signal Agent | Builds signals from RSI, MACD, MA crossover, and Bollinger Bands |
| Risk Agent | Applies spread filter, signal voting, SL/TP, and lot sizing |
| Trade Agent | Places market orders on MT5 when rules allow |

## Requirements

- Windows (the MT5 Python API is supported on Windows only)
- [MetaTrader 5](https://www.metatrader5.com) installed and logged in
- Python 3.10+ recommended
- Strongly recommended: test on a demo account first

## Installation

```powershell
cd "C:\Users\Admin\OneDrive\Desktop\multi -agent"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Dependencies: `MetaTrader5`, `pandas`, `langgraph`, `numpy`, `customtkinter`, `python-dotenv`.

## Configuration

### MT5 credentials (`.env`)

```powershell
copy .env.example .env
```

Edit `.env` with your values:

```env
MT5_LOGIN=12345678
MT5_PASSWORD=your_password_here
MT5_SERVER=MetaQuotes-Demo
```

`.env` is gitignored. Only `.env.example` (placeholders) is committed.

### Trading settings

In `forex_multi_agent.py`, adjust:

- `TRADING_SYMBOLS`, `TIMEFRAME`, `CYCLE_SECONDS`
- `LOT_SIZE`, `LOT_SIZE_BY_SYMBOL`, `RISK_PERCENT`, `REWARD_PERCENT`
- `MAX_SPREAD_PIPS`, `MAX_SPREAD_PIPS_BY_SYMBOL`, `MAX_POSITIONS_PER_SYMBOL`

## Usage

### Dashboard (recommended)

```powershell
python forex_ui.py
```

**Start Bot** runs the trading loop in a background thread. **Stop Bot** stops the loop; closing the window also stops the bot.

### Console only

```powershell
python forex_multi_agent.py
```

Configured symbols are analyzed every `CYCLE_SECONDS`. Press `Ctrl+C` to stop.

## Important notes

- Live trading carries financial risk. Losses are possible; validate on a demo account first.
- The bot allows one open position per symbol (same magic number) unless you change the settings.
- The MT5 terminal must be open and connected; reconnect logic is built in.
- This is an educational/automation project; broker execution, slippage, and news events can change real results.

## Project layout

| File | Purpose |
| --- | --- |
| `forex_multi_agent.py` | MT5 connection, agents, LangGraph, trading loop |
| `forex_ui.py` | CustomTkinter dashboard |
| `requirements.txt` | Python dependencies |
