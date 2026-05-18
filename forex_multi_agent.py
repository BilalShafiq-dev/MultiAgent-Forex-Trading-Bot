# ============================================
#   FOREX MULTI-AGENT — MT5 LIVE CONNECTED
#   Apne PC pe chalao (Windows only)
# ============================================
# PEHLE YE KARO:
# 1. MT5 download karo: https://www.metatrader5.com
# 2. Demo account banao
# 3. pip install MetaTrader5 pandas langgraph numpy

from __future__ import annotations

import MetaTrader5 as mt5
from langgraph.graph import StateGraph, END
from typing import TypedDict, Annotated
import operator
import math
import os
import pandas as pd
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Missing {name}. Copy .env.example to .env and set your MT5 credentials."
        )
    return value


def _env_int(name: str) -> int:
    raw = _require_env(name)
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer, got: {raw!r}") from exc


# ============================================
# MT5 CREDENTIALS (.env file se)
# ============================================
MT5_LOGIN = _env_int("MT5_LOGIN")
MT5_PASSWORD = _require_env("MT5_PASSWORD")
MT5_SERVER = _require_env("MT5_SERVER")

# ============================================
# TRADING SETTINGS
# ============================================
TRADING_SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]
TIMEFRAME = mt5.TIMEFRAME_M1
CANDLE_COUNT = 100
CYCLE_SECONDS = 60
LOT_SIZE = 1.0
LOT_SIZE_BY_SYMBOL = {
    "XAUUSD": 0.10,
}
RISK_PERCENT = 1.0
REWARD_PERCENT = 1.0
MAGIC_NUMBER = 234000
MIN_SIGNALS = 2
MAX_SPREAD_PIPS = 3.0
MAX_SPREAD_PIPS_BY_SYMBOL = {
    "XAUUSD": 30.0,
}
MAX_POSITIONS_PER_SYMBOL = 1
ORDER_COMMENT = "MultiAgent Bot"
MAX_MARGIN_USAGE = 0.95

# ============================================
# SHARED STATE
# ============================================
class ForexState(TypedDict):
    symbol: str
    price_data: list
    current_price: float
    bid: float
    ask: float
    spread_pips: float
    rsi: float
    macd_signal: str
    ma_signal: str
    bb_signal: str
    atr: float
    final_signal: str
    risk: dict
    trade_decision: str
    trade_placed: bool
    data_ok: bool
    messages: Annotated[list, operator.add]


# ============================================
# MT5 HELPERS
# ============================================
_CONSOLE_CONFIGURED = False
_LOG_CALLBACK: Callable[[str], None] | None = None


def set_log_callback(callback: Callable[[str], None] | None) -> None:
    global _LOG_CALLBACK
    _LOG_CALLBACK = callback


def log(message: str) -> None:
    global _CONSOLE_CONFIGURED
    if not _CONSOLE_CONFIGURED and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
        _CONSOLE_CONFIGURED = True

    timestamp = datetime.now().strftime("%H:%M:%S")
    line = f"[{timestamp}] {message}"
    if _LOG_CALLBACK is not None:
        _LOG_CALLBACK(line)
    else:
        print(line, flush=True)


def connect_mt5() -> bool:
    if not mt5.initialize():
        log("❌ Failed to initialize MT5!")
        return False

    authorized = mt5.login(
        login=MT5_LOGIN,
        password=MT5_PASSWORD,
        server=MT5_SERVER,
    )

    if not authorized:
        log(f"❌ Login fail: {mt5.last_error()}")
        return False

    info = mt5.account_info()
    log("✅ MT5 Connected!")
    log(f"   Account  : {info.login}")
    log(f"   Balance  : ${info.balance:.2f}")
    log(f"   Equity   : ${info.equity:.2f}")
    log(f"   Broker   : {info.server}")
    return True


def ensure_mt5_connected() -> bool:
    if mt5.terminal_info() is not None and mt5.account_info() is not None:
        return True
    log("⚠️  Reconnecting to MT5...")
    return connect_mt5()


def ensure_symbol(symbol: str) -> bool:
    info = mt5.symbol_info(symbol)
    if info is None:
        log(f"❌ Symbol missing: {symbol} | {mt5.last_error()}")
        return False

    if not info.visible and not mt5.symbol_select(symbol, True):
        log(f"❌ Symbol select fail: {symbol} | {mt5.last_error()}")
        return False

    return True


def pip_size(symbol: str) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        return 0.0001
    if info.digits in (3, 5):
        return info.point * 10
    return info.point


def normalize_price(symbol: str, price: float) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        return round(price, 5)
    return round(price, info.digits)


def max_spread_for_symbol(symbol: str) -> float:
    return MAX_SPREAD_PIPS_BY_SYMBOL.get(symbol, MAX_SPREAD_PIPS)


def lot_size_for_symbol(symbol: str) -> float:
    return LOT_SIZE_BY_SYMBOL.get(symbol, LOT_SIZE)


def symbol_volume_bounds(symbol: str) -> tuple[float, float, float]:
    info = mt5.symbol_info(symbol)
    if info is None:
        return 0.01, 100.0, 0.01
    return info.volume_min, info.volume_max, info.volume_step


def volume_format_decimals(symbol: str) -> int:
    _, _, vstep = symbol_volume_bounds(symbol)
    if vstep <= 0:
        return 2

    step = f"{vstep:.10f}".rstrip("0").rstrip(".")
    if "." not in step:
        return 0
    return len(step.split(".", 1)[1])


def format_volume(symbol: str, volume: float) -> str:
    digits = volume_format_decimals(symbol)
    return f"{volume:.{digits}f}"


def normalize_volume(symbol: str, volume: float, *, round_down: bool = False) -> float:
    vmin, vmax, vstep = symbol_volume_bounds(symbol)
    if volume <= 0:
        return 0.0

    volume = min(volume, vmax)
    if vstep > 0:
        if round_down:
            volume = math.floor(volume / vstep + 1e-12) * vstep
        else:
            volume = round(round(volume / vstep) * vstep, 10)

    if volume < vmin:
        return 0.0 if round_down else vmin
    return volume


def free_margin_available() -> float:
    account = mt5.account_info()
    if account is None:
        return 0.0
    return max(0.0, account.margin_free)


def margin_for_order(symbol: str, order_type: int, volume: float, price: float) -> float | None:
    margin = mt5.order_calc_margin(order_type, symbol, volume, price)
    if margin is None:
        return None
    return max(0.0, float(margin))


def resolve_trade_volume(
    symbol: str,
    order_type: int,
    price: float,
    requested: float | None = None,
) -> tuple[float, str]:
    requested = normalize_volume(symbol, requested or lot_size_for_symbol(symbol))
    if requested <= 0:
        return 0.0, "Volume invalid"

    free = free_margin_available()
    max_usable = free * MAX_MARGIN_USAGE
    margin_needed = margin_for_order(symbol, order_type, requested, price)
    if margin_needed is None or margin_needed <= 0:
        return 0.0, "Could not calculate margin"

    if margin_needed <= max_usable:
        return requested, ""

    affordable = requested * (max_usable / margin_needed)
    affordable = normalize_volume(symbol, affordable, round_down=True)
    if affordable <= 0:
        vmin, _, _ = symbol_volume_bounds(symbol)
        min_margin = margin_for_order(symbol, order_type, vmin, price) or 0.0
        return 0.0, (
            f"Insufficient margin — lot {format_volume(symbol, requested)} needs "
            f"${margin_needed:.2f}, free ${free:.2f} "
            f"(minimum {format_volume(symbol, vmin)} ≈ ${min_margin:.2f})"
        )

    return affordable, (
        f"Adjusted lot from {format_volume(symbol, requested)} to "
        f"{format_volume(symbol, affordable)} based on free margin"
    )


def spread_in_pips(symbol: str, bid: float, ask: float) -> float:
    pip = pip_size(symbol)
    if pip <= 0:
        return 0.0
    return round((ask - bid) / pip, 2)


def order_filling_mode(symbol: str) -> int:
    info = mt5.symbol_info(symbol)
    if info is None:
        return mt5.ORDER_FILLING_RETURN

    filling_mode = info.filling_mode
    if filling_mode & 2:
        return mt5.ORDER_FILLING_IOC
    if filling_mode & 1:
        return mt5.ORDER_FILLING_FOK
    if filling_mode & 4:
        return mt5.ORDER_FILLING_RETURN
    return mt5.ORDER_FILLING_RETURN


def account_risk_amounts() -> tuple[float, float]:
    account = mt5.account_info()
    if account is None:
        return 0.0, 0.0

    balance = account.balance
    risk_amount = balance * (RISK_PERCENT / 100)
    reward_amount = balance * (REWARD_PERCENT / 100)
    return risk_amount, reward_amount


def find_price_for_profit(
    symbol: str,
    order_type: int,
    volume: float,
    entry: float,
    target_profit: float,
    search_sl: bool,
) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        return 0.0

    pip = pip_size(symbol)
    stop_level = max(info.trade_stops_level * info.point, pip)
    max_distance = pip * 500

    if order_type == mt5.ORDER_TYPE_BUY:
        if search_sl:
            low_price = entry - max_distance
            high_price = entry - stop_level
        else:
            low_price = entry + stop_level
            high_price = entry + max_distance
    elif search_sl:
        low_price = entry + stop_level
        high_price = entry + max_distance
    else:
        low_price = entry - max_distance
        high_price = entry - stop_level

    for _ in range(64):
        mid = (low_price + high_price) / 2
        profit = mt5.order_calc_profit(order_type, symbol, volume, entry, mid)
        if profit is None:
            return 0.0

        if search_sl:
            wanted = -abs(target_profit)
            if profit > wanted:
                high_price = mid
            else:
                low_price = mid
        elif profit > target_profit:
            high_price = mid
        else:
            low_price = mid

    return normalize_price(symbol, (low_price + high_price) / 2)


def build_risk_levels(
    symbol: str,
    signal: str,
    entry: float,
    volume: float,
) -> tuple[float, float, float, float]:
    risk_amount, reward_amount = account_risk_amounts()
    if risk_amount <= 0 or reward_amount <= 0:
        return 0.0, 0.0, risk_amount, reward_amount

    order_type = mt5.ORDER_TYPE_BUY if signal == "BUY" else mt5.ORDER_TYPE_SELL
    sl = find_price_for_profit(symbol, order_type, volume, entry, risk_amount, True)
    tp = find_price_for_profit(symbol, order_type, volume, entry, reward_amount, False)
    return sl, tp, risk_amount, reward_amount


def open_bot_positions(symbol: str) -> list:
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return []
    return [position for position in positions if position.magic == MAGIC_NUMBER]


def calculate_atr(price_data: list, period: int = 14) -> float:
    if len(price_data) < period + 1:
        return 0.0

    frame = pd.DataFrame(price_data)
    high = frame["high"]
    low = frame["low"]
    close = frame["close"]
    prev_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = true_range.rolling(period).mean().iloc[-1]
    if pd.isna(atr):
        return 0.0
    return float(atr)


# ============================================
# AGENT 1: LIVE DATA AGENT
# ============================================
def data_agent(state: ForexState) -> ForexState:
    symbol = state["symbol"]
    log(f"\n📊 Data Agent — Fetching LIVE data for {symbol}...")

    if not ensure_symbol(symbol):
        return {
            **state,
            "data_ok": False,
            "messages": [f"Data Agent: {symbol} unavailable"],
        }

    rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 0, CANDLE_COUNT)
    if rates is None or len(rates) == 0:
        log(f"❌ No data received: {mt5.last_error()}")
        return {
            **state,
            "data_ok": False,
            "messages": [f"Data Agent: {symbol} data missing"],
        }

    frame = pd.DataFrame(rates)
    frame["time"] = pd.to_datetime(frame["time"], unit="s")

    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        log(f"❌ No tick received: {mt5.last_error()}")
        return {
            **state,
            "data_ok": False,
            "messages": [f"Data Agent: {symbol} tick missing"],
        }

    bid = tick.bid
    ask = tick.ask
    spread_pips = spread_in_pips(symbol, bid, ask)
    price_data = frame[["open", "high", "low", "close", "tick_volume"]].to_dict("records")

    log(f"   ✅ Loaded {len(price_data)} candles")
    log(f"   💹 Bid / Ask    : {bid} / {ask}")
    log(f"   ↔️  Spread       : {spread_pips} pips")
    log(f"   📅 Last Candle  : {frame['time'].iloc[-1]}")

    return {
        **state,
        "price_data": price_data,
        "current_price": bid,
        "bid": bid,
        "ask": ask,
        "spread_pips": spread_pips,
        "data_ok": True,
        "messages": [f"Data Agent: {symbol} @ {bid} | spread {spread_pips} pips"],
    }


# ============================================
# AGENT 2: SIGNAL AGENT
# ============================================
def signal_agent(state: ForexState) -> ForexState:
    log("\n🧠 Signal Agent — Calculating indicators...")

    if not state.get("data_ok") or not state["price_data"]:
        return {
            **state,
            "messages": ["Signal Agent: skipped, no market data"],
        }

    closes = pd.Series([candle["close"] for candle in state["price_data"]])

    delta = closes.diff()
    gain = delta.where(delta > 0, 0).rolling(14).mean()
    loss = -delta.where(delta < 0, 0).rolling(14).mean()
    loss_value = loss.iloc[-1]
    if loss_value == 0 or pd.isna(loss_value):
        rsi = 50.0
    else:
        rs = gain.iloc[-1] / loss_value
        rsi = round(100 - (100 / (1 + rs)), 2)

    ema12 = closes.ewm(span=12).mean()
    ema26 = closes.ewm(span=26).mean()
    macd = ema12 - ema26
    signal_line = macd.ewm(span=9).mean()
    macd_signal = "BULLISH" if macd.iloc[-1] > signal_line.iloc[-1] else "BEARISH"

    ma20 = closes.rolling(20).mean().iloc[-1]
    ma50 = closes.rolling(50).mean().iloc[-1]
    ma_signal = "BULLISH" if ma20 > ma50 else "BEARISH"

    bb_mid = closes.rolling(20).mean()
    bb_std = closes.rolling(20).std()
    bb_upper = bb_mid + (2 * bb_std)
    bb_lower = bb_mid - (2 * bb_std)
    current = closes.iloc[-1]
    bb_signal = (
        "OVERSOLD"
        if current < bb_lower.iloc[-1]
        else "OVERBOUGHT"
        if current > bb_upper.iloc[-1]
        else "NORMAL"
    )

    atr = round(calculate_atr(state["price_data"]), 5)

    log(
        f"   📈 RSI            : {rsi} "
        f"{'🟢 Oversold' if rsi < 30 else '🔴 Overbought' if rsi > 70 else '⚪ Neutral'}"
    )
    log(f"   📉 MACD           : {macd_signal}")
    log(f"   📊 MA 20/50       : {ma_signal}")
    log(f"   📐 Bollinger Band : {bb_signal}")
    log(f"   📏 ATR(14)        : {atr}")

    return {
        **state,
        "rsi": rsi,
        "macd_signal": macd_signal,
        "ma_signal": ma_signal,
        "bb_signal": bb_signal,
        "atr": atr,
        "messages": [
            f"Signal Agent: RSI={rsi}, MACD={macd_signal}, MA={ma_signal}, BB={bb_signal}"
        ],
    }


# ============================================
# AGENT 3: RISK AGENT
# ============================================
def risk_agent(state: ForexState) -> ForexState:
    log("\n⚠️  Risk Agent — Calculating risk...")

    if not state.get("data_ok"):
        return {
            **state,
            "final_signal": "HOLD",
            "risk": {"sl": 0, "tp": 0, "confidence": "No data"},
            "messages": ["Risk Agent: HOLD | no data"],
        }

    symbol = state["symbol"]
    buy_signals = 0
    sell_signals = 0

    if state["spread_pips"] > max_spread_for_symbol(symbol):
        max_spread = max_spread_for_symbol(symbol)
        log(f"   🚫 Spread too wide: {state['spread_pips']} pips (max {max_spread})")
        return {
            **state,
            "final_signal": "HOLD",
            "risk": {
                "sl": 0,
                "tp": 0,
                "confidence": f"Spread {state['spread_pips']} pips too wide",
            },
            "messages": [f"Risk Agent: HOLD | spread {state['spread_pips']} pips"],
        }

    if state["rsi"] < 35:
        buy_signals += 1
    elif state["rsi"] > 65:
        sell_signals += 1

    if state["macd_signal"] == "BULLISH":
        buy_signals += 1
    else:
        sell_signals += 1

    if state["ma_signal"] == "BULLISH":
        buy_signals += 1
    else:
        sell_signals += 1

    if state["bb_signal"] == "OVERSOLD":
        buy_signals += 1
    elif state["bb_signal"] == "OVERBOUGHT":
        sell_signals += 1

    if buy_signals >= MIN_SIGNALS and buy_signals > sell_signals:
        final_signal = "BUY"
        entry = state["ask"]
        confidence = f"{buy_signals}/4 signals BUY"
    elif sell_signals >= MIN_SIGNALS and sell_signals > buy_signals:
        final_signal = "SELL"
        entry = state["bid"]
        confidence = f"{sell_signals}/4 signals SELL"
    else:
        final_signal = "HOLD"
        entry = 0.0
        sl = tp = 0.0
        risk_amount = reward_amount = 0.0
        volume = 0.0
        margin_note = ""
        confidence = "Mixed signals"

    if final_signal != "HOLD":
        order_type = mt5.ORDER_TYPE_BUY if final_signal == "BUY" else mt5.ORDER_TYPE_SELL
        volume, margin_note = resolve_trade_volume(symbol, order_type, entry)
        if volume <= 0:
            final_signal = "HOLD"
            confidence = margin_note or "Insufficient margin"
            sl = tp = 0.0
            risk_amount = reward_amount = 0.0
            margin_note = ""
        else:
            sl, tp, risk_amount, reward_amount = build_risk_levels(
                symbol,
                final_signal,
                entry,
                volume,
            )

    if final_signal != "HOLD" and (sl <= 0 or tp <= 0):
        final_signal = "HOLD"
        sl = tp = 0.0
        volume = 0.0
        confidence = "Could not calculate risk levels"

    log(f"   🎯 Signal     : {final_signal}")
    log(f"   📊 Confidence : {confidence}")
    if final_signal != "HOLD":
        if margin_note:
            log(f"   ℹ️  {margin_note}")
        log(f"   📦 Lot        : {format_volume(symbol, volume)}")
        log(f"   💵 Risk {RISK_PERCENT:.0f}%    : ${risk_amount:.2f}")
        log(f"   💵 Reward {REWARD_PERCENT:.0f}% : ${reward_amount:.2f}")
    log(f"   🛑 Stop Loss  : {sl}")
    log(f"   ✅ Take Profit: {tp}")

    return {
        **state,
        "final_signal": final_signal,
        "risk": {
            "sl": sl,
            "tp": tp,
            "confidence": confidence,
            "risk_amount": risk_amount,
            "reward_amount": reward_amount,
            "volume": volume,
        },
        "messages": [f"Risk Agent: {final_signal} | {confidence}"],
    }


# ============================================
# AGENT 4: TRADE AGENT — LIVE ORDER
# ============================================
def trade_agent(state: ForexState) -> ForexState:
    log("\n💰 Trade Agent — Placing order...")

    signal = state["final_signal"]
    symbol = state["symbol"]
    risk = state["risk"]

    if not state.get("data_ok"):
        return {
            **state,
            "trade_placed": False,
            "trade_decision": "HOLD",
            "messages": ["Trade Agent: skipped, no data"],
        }

    if signal == "HOLD":
        log("   ⏸️  HOLD — No trade")
        return {
            **state,
            "trade_placed": False,
            "trade_decision": "HOLD",
            "messages": ["Trade Agent: HOLD - No trade"],
        }

    existing_positions = open_bot_positions(symbol)
    if len(existing_positions) >= MAX_POSITIONS_PER_SYMBOL:
        decision = f"⏭️  Skip — bot position already open for {symbol}"
        log(f"   {decision}")
        return {
            **state,
            "trade_placed": False,
            "trade_decision": decision,
            "messages": [f"Trade Agent: {decision}"],
        }

    order_type = mt5.ORDER_TYPE_BUY if signal == "BUY" else mt5.ORDER_TYPE_SELL
    price = state["ask"] if signal == "BUY" else state["bid"]
    volume = float(risk.get("volume") or 0.0)
    if volume <= 0:
        volume, margin_note = resolve_trade_volume(symbol, order_type, price)
        if margin_note:
            log(f"   ℹ️  {margin_note}")
    if volume <= 0:
        decision = "⏸️  HOLD — Insufficient margin"
        log(f"   {decision}")
        return {
            **state,
            "trade_placed": False,
            "trade_decision": decision,
            "messages": [f"Trade Agent: {decision}"],
        }

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "price": price,
        "sl": risk["sl"],
        "tp": risk["tp"],
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": ORDER_COMMENT,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": order_filling_mode(symbol),
    }

    result = mt5.order_send(request)
    if result is None:
        decision = f"❌ Order fail: {mt5.last_error()}"
        placed = False
    elif result.retcode == mt5.TRADE_RETCODE_DONE:
        decision = f"✅ {signal} ORDER PLACED! Ticket: {result.order}"
        placed = True
    else:
        decision = f"❌ Order fail: {result.comment} ({result.retcode})"
        placed = False

    log(f"   {decision}")

    return {
        **state,
        "trade_placed": placed,
        "trade_decision": decision,
        "messages": [f"Trade Agent: {decision}"],
    }


# ============================================
# GRAPH
# ============================================
def create_forex_graph():
    graph = StateGraph(ForexState)

    graph.add_node("data", data_agent)
    graph.add_node("signal", signal_agent)
    graph.add_node("risk", risk_agent)
    graph.add_node("trade", trade_agent)

    graph.set_entry_point("data")
    graph.add_edge("data", "signal")
    graph.add_edge("signal", "risk")
    graph.add_edge("risk", "trade")
    graph.add_edge("trade", END)

    return graph.compile()


def initial_state(symbol: str) -> ForexState:
    return {
        "symbol": symbol,
        "price_data": [],
        "current_price": 0.0,
        "bid": 0.0,
        "ask": 0.0,
        "spread_pips": 0.0,
        "rsi": 0.0,
        "macd_signal": "",
        "ma_signal": "",
        "bb_signal": "",
        "atr": 0.0,
        "final_signal": "",
        "risk": {},
        "trade_decision": "",
        "trade_placed": False,
        "data_ok": False,
        "messages": [],
    }


def print_cycle_summary(results: list[ForexState]) -> None:
    log("\n📋 Cycle Summary")
    for result in results:
        log(
            f"   {result['symbol']}: {result['final_signal']} | "
            f"{result['trade_decision']} | spread {result.get('spread_pips', 0)} pips"
        )

    account = mt5.account_info()
    if account is not None:
        log(f"   Balance: ${account.balance:.2f} | Equity: ${account.equity:.2f}")


def get_account_snapshot() -> dict | None:
    account = mt5.account_info()
    if account is None:
        return None
    return {
        "login": account.login,
        "balance": account.balance,
        "equity": account.equity,
        "server": account.server,
    }


def run_trading_cycle(
    app,
    symbols: list[str] | None = None,
) -> list[ForexState]:
    symbols = symbols or TRADING_SYMBOLS
    cycle_results: list[ForexState] = []
    for pair in symbols:
        log(f"\n{'=' * 45}")
        log(f"📌 Analyzing: {pair}")
        log(f"{'=' * 45}")

        result = app.invoke(initial_state(pair))
        cycle_results.append(result)
        log(f"\n📋 Final: {result['trade_decision']}")

    print_cycle_summary(cycle_results)
    return cycle_results


def run_trading_loop(
    stop_event: threading.Event,
    on_cycle_complete: Callable[[list[ForexState]], None] | None = None,
    on_connected: Callable[[bool], None] | None = None,
) -> None:
    if not connect_mt5():
        log("Could not connect to MT5. Install and launch MT5 first!")
        if on_connected is not None:
            on_connected(False)
        return

    if on_connected is not None:
        on_connected(True)

    app = create_forex_graph()
    log(f"\n🔄 Analyzing every {CYCLE_SECONDS // 60} minute(s): {TRADING_SYMBOLS}")

    try:
        while not stop_event.is_set():
            if not ensure_mt5_connected():
                log("❌ MT5 reconnect failed. Retrying in 30 seconds...")
                if on_connected is not None:
                    on_connected(False)
                if stop_event.wait(30):
                    break
                continue

            if on_connected is not None:
                on_connected(True)

            cycle_results = run_trading_cycle(app)
            if on_cycle_complete is not None:
                on_cycle_complete(cycle_results)

            log(f"\n⏰ Next run in {CYCLE_SECONDS // 60} minute(s)...")
            if stop_event.wait(CYCLE_SECONDS):
                break
    finally:
        mt5.shutdown()
        log("MT5 disconnected.")


# ============================================
# MAIN — AUTO RUN EVERY MINUTE
# ============================================
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    log("🚀 FOREX MULTI-AGENT LIVE TRADING SYSTEM")
    log("=" * 45)

    stop = threading.Event()
    try:
        run_trading_loop(stop)
    except KeyboardInterrupt:
        stop.set()
        log("\nStopped by user.")
