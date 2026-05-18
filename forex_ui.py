from __future__ import annotations

import queue
import re
import threading
from datetime import datetime

import customtkinter as ctk

import forex_multi_agent as bot


class ForexDashboard(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Forex Multi-Agent")
        self.geometry("1180x760")
        self.minsize(980, 640)

        self._log_queue: queue.Queue[str] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._symbol_rows: dict[str, dict[str, ctk.CTkLabel]] = {}
        self._last_results: dict[str, dict] = {}
        self._log_line_count = 0
        self._max_log_lines = 500

        self._build_layout()
        bot.set_log_callback(self._enqueue_log)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(120, self._drain_log_queue)
        self.after(1000, self._refresh_account_panel)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, corner_radius=12)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            header,
            text="Forex Multi-Agent",
            font=ctk.CTkFont(size=24, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=16, pady=14)

        self.status_label = ctk.CTkLabel(
            header,
            text="MT5: Disconnected",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#f87171",
        )
        self.status_label.grid(row=0, column=1, sticky="e", padx=16, pady=14)

        controls = ctk.CTkFrame(self, corner_radius=12)
        controls.grid(row=1, column=0, sticky="ew", padx=16, pady=8)
        controls.grid_columnconfigure(4, weight=1)

        self.start_button = ctk.CTkButton(
            controls,
            text="Start Bot",
            width=140,
            command=self._start_bot,
        )
        self.start_button.grid(row=0, column=0, padx=12, pady=12)

        self.stop_button = ctk.CTkButton(
            controls,
            text="Stop Bot",
            width=140,
            fg_color="#7f1d1d",
            hover_color="#991b1b",
            command=self._stop_bot,
            state="disabled",
        )
        self.stop_button.grid(row=0, column=1, padx=12, pady=12)

        self.cycle_label = ctk.CTkLabel(
            controls,
            text=f"Cycle: every {bot.CYCLE_SECONDS // 60} min",
            font=ctk.CTkFont(size=13),
        )
        self.cycle_label.grid(row=0, column=2, padx=12, pady=12, sticky="w")

        self.symbols_label = ctk.CTkLabel(
            controls,
            text=f"Symbols: {', '.join(bot.TRADING_SYMBOLS)}",
            font=ctk.CTkFont(size=13),
        )
        self.symbols_label.grid(row=0, column=3, padx=12, pady=12, sticky="w")

        self.last_cycle_label = ctk.CTkLabel(
            controls,
            text="Last cycle: —",
            font=ctk.CTkFont(size=13),
        )
        self.last_cycle_label.grid(row=0, column=4, padx=12, pady=12, sticky="e")

        body = ctk.CTkFrame(self, corner_radius=12)
        body.grid(row=2, column=0, sticky="nsew", padx=16, pady=8)
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(1, weight=1)

        account_card = ctk.CTkFrame(body, corner_radius=10)
        account_card.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(12, 8))
        for column in range(4):
            account_card.grid_columnconfigure(column, weight=1)

        self.account_labels = {
            "login": self._metric_label(account_card, "Account", "—", 0),
            "server": self._metric_label(account_card, "Broker", "—", 1),
            "balance": self._metric_label(account_card, "Balance", "—", 2),
            "equity": self._metric_label(account_card, "Equity", "—", 3),
        }

        market_card = ctk.CTkFrame(body, corner_radius=10)
        market_card.grid(row=1, column=0, sticky="nsew", padx=(12, 6), pady=(0, 12))
        market_card.grid_columnconfigure(0, weight=1)
        market_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            market_card,
            text="Market Signals",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 6))

        self.market_scroll = ctk.CTkScrollableFrame(market_card, corner_radius=8)
        self.market_scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.market_scroll.grid_columnconfigure(0, weight=1)

        for symbol in bot.TRADING_SYMBOLS:
            self._create_symbol_row(symbol)

        log_card = ctk.CTkFrame(body, corner_radius=10)
        log_card.grid(row=1, column=1, sticky="nsew", padx=(6, 12), pady=(0, 12))
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)

        log_header = ctk.CTkFrame(log_card, fg_color="transparent")
        log_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        log_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            log_header,
            text="Activity Log",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).grid(row=0, column=0, sticky="w")

        self.clear_log_button = ctk.CTkButton(
            log_header,
            text="Clear",
            width=72,
            height=28,
            fg_color="#334155",
            hover_color="#475569",
            command=self._clear_log,
        )
        self.clear_log_button.grid(row=0, column=1, sticky="e")

        self.log_box = ctk.CTkTextbox(
            log_card,
            wrap="word",
            font=ctk.CTkFont(family="Consolas", size=12),
            activate_scrollbars=True,
        )
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.log_box.configure(state="disabled")
        self._configure_log_tags()

    def _metric_label(
        self,
        parent: ctk.CTkFrame,
        title: str,
        value: str,
        column: int,
    ) -> ctk.CTkLabel:
        ctk.CTkLabel(
            parent,
            text=title,
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        ).grid(row=0, column=column, padx=12, pady=(12, 0), sticky="w")
        value_label = ctk.CTkLabel(
            parent,
            text=value,
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        value_label.grid(row=1, column=column, padx=12, pady=(0, 12), sticky="w")
        return value_label

    def _create_symbol_row(self, symbol: str) -> None:
        row = ctk.CTkFrame(self.market_scroll, corner_radius=8)
        row.grid(sticky="ew", padx=4, pady=6)
        row.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            row,
            text=symbol,
            font=ctk.CTkFont(size=15, weight="bold"),
            width=90,
            anchor="w",
        )
        title.grid(row=0, column=0, rowspan=2, padx=12, pady=10, sticky="nw")

        fields = {
            "quote": self._field_label(row, "Bid / Ask: —", 0, 1),
            "spread": self._field_label(row, "Spread: —", 1, 1),
            "rsi": self._field_label(row, "RSI: —", 0, 2),
            "macd": self._field_label(row, "MACD: —", 1, 2),
            "ma": self._field_label(row, "MA: —", 0, 3),
            "bb": self._field_label(row, "BB: —", 1, 3),
            "signal": self._field_label(row, "Signal: —", 0, 4),
            "decision": self._field_label(row, "Trade: —", 1, 4),
        }
        self._symbol_rows[symbol] = fields

    def _field_label(
        self,
        parent: ctk.CTkFrame,
        text: str,
        row: int,
        column: int,
    ) -> ctk.CTkLabel:
        label = ctk.CTkLabel(
            parent,
            text=text,
            font=ctk.CTkFont(size=12),
            anchor="w",
            justify="left",
        )
        label.grid(row=row, column=column, padx=10, pady=4, sticky="w")
        return label

    def _enqueue_log(self, message: str) -> None:
        self._log_queue.put(message)

    def _log_widget(self):
        return self.log_box._textbox

    def _configure_log_tags(self) -> None:
        textbox = self._log_widget()
        title_font = ("Consolas", 12, "bold")
        section_font = ("Consolas", 12, "bold")

        textbox.tag_config("time", foreground="#64748b")
        textbox.tag_config("body", foreground="#e2e8f0")
        textbox.tag_config("detail", foreground="#cbd5e1", lmargin1=18, lmargin2=18)
        textbox.tag_config("title", foreground="#f8fafc", font=title_font, spacing1=8)
        textbox.tag_config("section", foreground="#93c5fd", font=section_font, spacing1=10)
        textbox.tag_config("symbol", foreground="#38bdf8", font=title_font, spacing1=6)
        textbox.tag_config("agent", foreground="#c4b5fd", font=title_font, spacing1=6)
        textbox.tag_config("summary", foreground="#fbbf24", font=title_font, spacing1=8)
        textbox.tag_config("success", foreground="#4ade80")
        textbox.tag_config("error", foreground="#f87171")
        textbox.tag_config("warning", foreground="#fbbf24")
        textbox.tag_config("hold", foreground="#94a3b8")
        textbox.tag_config("divider", foreground="#475569", spacing1=6, spacing3=4)
        textbox.tag_config("meta", foreground="#94a3b8")

    def _classify_log_line(self, body: str) -> tuple[str, str]:
        stripped = body.lstrip("\n")
        if not stripped:
            return "body", ""

        if set(stripped) == {"="}:
            return "divider", "─" * 42

        if stripped.startswith("   "):
            return "detail", stripped[3:].rstrip()

        lowered = stripped.lower()
        if "analyzing:" in lowered:
            return "symbol", stripped.replace("📌", "").strip()

        if "agent" in lowered and "—" in stripped:
            return "agent", stripped

        if "cycle summary" in lowered:
            return "summary", stripped

        if stripped.startswith("📋 Final:"):
            return "title", stripped.replace("📋", "").strip()

        if "❌" in stripped:
            return "error", stripped

        if "⚠️" in stripped:
            return "warning", stripped

        if "✅" in stripped or "order placed" in lowered:
            return "success", stripped

        if "hold" in lowered and ("trade" in lowered or "no trade" in lowered):
            return "hold", stripped

        if stripped.startswith("⏰"):
            return "meta", stripped

        if any(token in stripped for token in ("Account", "Balance", "Equity", "Broker")):
            return "detail", stripped

        return "body", stripped

    def _parse_log_message(self, message: str) -> tuple[str | None, str]:
        match = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*(.*)$", message, re.DOTALL)
        if not match:
            return None, message
        return match.group(1), match.group(2)

    def _insert_log_segment(self, text: str, tag: str) -> None:
        if not text:
            return
        self._log_widget().insert("end", text, tag)

    def _append_log(self, message: str) -> None:
        timestamp, body = self._parse_log_message(message)
        tag, display_text = self._classify_log_line(body)
        if not display_text and tag != "divider":
            return

        self.log_box.configure(state="normal")

        if body.startswith("\n") and int(self._log_widget().index("end-1c").split(".")[0]) > 1:
            self._insert_log_segment("\n", "body")

        if timestamp:
            self._insert_log_segment(f"{timestamp}  ", "time")

        self._insert_log_segment(display_text + "\n", tag)
        self._log_line_count += 1
        self._trim_log_if_needed()
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _trim_log_if_needed(self) -> None:
        if self._log_line_count <= self._max_log_lines:
            return

        textbox = self._log_widget()
        textbox.delete("1.0", f"{self._log_line_count - self._max_log_lines + 1}.0")
        self._log_line_count = self._max_log_lines

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self._log_widget().delete("1.0", "end")
        self._log_line_count = 0
        self.log_box.configure(state="disabled")

    def _drain_log_queue(self) -> None:
        while True:
            try:
                message = self._log_queue.get_nowait()
            except queue.Empty:
                break
            self._append_log(message)
        self.after(120, self._drain_log_queue)

    def _set_connection_status(self, connected: bool) -> None:
        if connected:
            self.status_label.configure(text="MT5: Connected", text_color="#4ade80")
        else:
            self.status_label.configure(text="MT5: Disconnected", text_color="#f87171")

    def _refresh_account_panel(self) -> None:
        snapshot = bot.get_account_snapshot()
        if snapshot is None:
            self.account_labels["login"].configure(text="—")
            self.account_labels["server"].configure(text="—")
            self.account_labels["balance"].configure(text="—")
            self.account_labels["equity"].configure(text="—")
        else:
            self.account_labels["login"].configure(text=str(snapshot["login"]))
            self.account_labels["server"].configure(text=str(snapshot["server"]))
            self.account_labels["balance"].configure(text=f"${snapshot['balance']:.2f}")
            self.account_labels["equity"].configure(text=f"${snapshot['equity']:.2f}")
        self.after(1000, self._refresh_account_panel)

    def _signal_color(self, signal: str) -> str:
        if signal == "BUY":
            return "#4ade80"
        if signal == "SELL":
            return "#f87171"
        return "#e2e8f0"

    def _update_symbol_rows(self, results: list[bot.ForexState]) -> None:
        for result in results:
            symbol = result["symbol"]
            rows = self._symbol_rows.get(symbol)
            if rows is None:
                continue

            bid = result.get("bid", 0.0)
            ask = result.get("ask", 0.0)
            spread = result.get("spread_pips", 0.0)
            final_signal = result.get("final_signal") or "HOLD"
            decision = result.get("trade_decision") or "—"

            rows["quote"].configure(text=f"Bid / Ask: {bid} / {ask}")
            rows["spread"].configure(text=f"Spread: {spread} pips")
            rows["rsi"].configure(text=f"RSI: {result.get('rsi', 0.0)}")
            rows["macd"].configure(text=f"MACD: {result.get('macd_signal', '—')}")
            rows["ma"].configure(text=f"MA: {result.get('ma_signal', '—')}")
            rows["bb"].configure(text=f"BB: {result.get('bb_signal', '—')}")
            rows["signal"].configure(
                text=f"Signal: {final_signal}",
                text_color=self._signal_color(final_signal),
            )
            rows["decision"].configure(text=f"Trade: {decision}")

            self._last_results[symbol] = {
                "final_signal": final_signal,
                "trade_decision": decision,
                "spread_pips": spread,
            }

        timestamp = datetime.now().strftime("%H:%M:%S")
        self.last_cycle_label.configure(text=f"Last cycle: {timestamp}")

    def _on_cycle_complete(self, results: list[bot.ForexState]) -> None:
        self.after(0, lambda: self._update_symbol_rows(results))

    def _on_connected(self, connected: bool) -> None:
        self.after(0, lambda: self._set_connection_status(connected))

    def _start_bot(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return

        self._stop_event.clear()
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self._append_log("Starting bot...")

        self._worker = threading.Thread(
            target=bot.run_trading_loop,
            args=(self._stop_event, self._on_cycle_complete, self._on_connected),
            daemon=True,
        )
        self._worker.start()

    def _stop_bot(self) -> None:
        if self._worker is None:
            return

        self._append_log("Stopping bot...")
        self._stop_event.set()
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self._set_connection_status(False)

    def _on_close(self) -> None:
        self._stop_event.set()
        self.destroy()


def main() -> None:
    app = ForexDashboard()
    app.mainloop()


if __name__ == "__main__":
    main()
