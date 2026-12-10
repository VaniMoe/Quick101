#!/usr/bin/env python3
"""
Kuro-inspired Playtime Tracker & Activity/Stats Dashboard for Quick101 Beta.
"""

import calendar
import datetime
import json
import os
import threading
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

try:
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton,
        QScrollArea, QSizePolicy, QToolTip, QGridLayout,
    )
    from PyQt6.QtCore import Qt, QRectF, QSize, pyqtSignal
    from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont
    PYQT_VER = 6
except ImportError:
    from PyQt5.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton,
        QScrollArea, QSizePolicy, QToolTip, QGridLayout,
    )
    from PyQt5.QtCore import Qt, QRectF, QSize, pyqtSignal
    from PyQt5.QtGui import QPainter, QColor, QPen, QBrush, QFont
    PYQT_VER = 5


KURO_PALETTES: Dict[str, Dict] = {
    "sage": {
        "label": "Sage",
        "primary": "#8FD1AD",
        "secondary": "#C9E8D3",
        "accent": "#56A07B",
        "heat": ["#18181D", "#1F4B38", "#2F6B4F", "#56A07B", "#96DBB6"],
    },
    "mono": {
        "label": "Mono",
        "primary": "#FFFFFF",
        "secondary": "#D4D4D8",
        "accent": "#A1A1AA",
        "heat": ["#18181D", "#2E2E35", "#52525B", "#A1A1AA", "#F4F4F5"],
    },
    "ocean": {
        "label": "Ocean",
        "primary": "#56A3D9",
        "secondary": "#9CD3F8",
        "accent": "#38BDF8",
        "heat": ["#18181D", "#1D4E73", "#2B73A8", "#56A3D9", "#9CD3F8"],
    },
    "amber": {
        "label": "Amber",
        "primary": "#F6C96C",
        "secondary": "#FDE68A",
        "accent": "#D69429",
        "heat": ["#18181D", "#5C3D0E", "#9C6818", "#D69429", "#F6C96C"],
    },
}


def format_duration(minutes: float) -> str:
    """Format minutes into Kuro-style human duration (e.g. '18h 15m', '42m', '0m')."""
    total_mins = int(round(max(0.0, minutes)))
    if total_mins == 0 and minutes > 0.05:
        return "<1m"
    hours, mins = divmod(total_mins, 60)
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


class PlaytimeTracker:
    """Thread-safe Wizard101 playtime & session analytics persisted to APPDATA."""

    def __init__(self, stats_file: str):
        self.stats_file = stats_file
        self._lock = threading.Lock()
        self.data = {
            "sessions": [],         # list of {account, category, server, steam, start_ts, end_ts, duration_mins, date}
            "daily_totals": {},     # {"YYYY-MM-DD": float_minutes}
            "account_totals": {},   # {"Nick": {"minutes": float, "sessions": int, "last_played": float}}
        }
        # active[nick] = {"account", "category", "server", "steam", "start_ts", "last_tick_ts", "accum_mins"}
        self.active_sessions: Dict[str, Dict] = {}
        self._load()

    def _load(self):
        if not os.path.isfile(self.stats_file):
            return
        try:
            with open(self.stats_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data["sessions"] = loaded.get("sessions", []) or []
                self.data["daily_totals"] = loaded.get("daily_totals", {}) or {}
                self.data["account_totals"] = loaded.get("account_totals", {}) or {}
        except Exception:
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.stats_file), exist_ok=True)
            tmp = self.stats_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.stats_file)
        except Exception:
            pass

    def start_session(self, account: str, category: str = "", server: str = "US", is_steam: bool = False):
        now = time.time()
        with self._lock:
            if account in self.active_sessions:
                return
            self.active_sessions[account] = {
                "account": account,
                "category": category or "General",
                "server": server or "US",
                "steam": bool(is_steam),
                "start_ts": now,
                "last_tick_ts": now,
                "accum_mins": 0.0,
            }
            acc = self.data["account_totals"].setdefault(
                account, {"minutes": 0.0, "sessions": 0, "last_played": now}
            )
            acc["sessions"] = int(acc.get("sessions", 0)) + 1
            acc["last_played"] = now
            self._save()

    def _apply_elapsed_locked(self, sess: Dict, now: float):
        delta_mins = max(0.0, (now - sess["last_tick_ts"]) / 60.0)
        if delta_mins <= 0.0:
            return
        sess["last_tick_ts"] = now
        sess["accum_mins"] += delta_mins

        ymd = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        self.data["daily_totals"][ymd] = round(float(self.data["daily_totals"].get(ymd, 0.0)) + delta_mins, 3)

        acc = self.data["account_totals"].setdefault(
            sess["account"], {"minutes": 0.0, "sessions": 1, "last_played": now}
        )
        acc["minutes"] = round(float(acc.get("minutes", 0.0)) + delta_mins, 3)
        acc["last_played"] = now

    def end_session(self, account: str):
        now = time.time()
        with self._lock:
            sess = self.active_sessions.pop(account, None)
            if not sess:
                return
            self._apply_elapsed_locked(sess, now)
            duration = round(sess["accum_mins"], 2)
            if duration >= 0.05:
                self.data["sessions"].append({
                    "account": sess["account"],
                    "category": sess["category"],
                    "server": sess["server"],
                    "steam": sess["steam"],
                    "start_ts": sess["start_ts"],
                    "end_ts": now,
                    "duration_mins": duration,
                    "date": datetime.datetime.fromtimestamp(sess["start_ts"]).strftime("%Y-%m-%d"),
                })
                # Keep last 2000 sessions
                if len(self.data["sessions"]) > 2000:
                    self.data["sessions"] = self.data["sessions"][-2000:]
            self._save()

    def sync_active_instances(self, active_instances: Dict):
        """Tick all running sessions and finalize any whose Wizard101 process exited."""
        now = time.time()
        ended = []
        changed = False
        with self._lock:
            for nick, sess in list(self.active_sessions.items()):
                proc = active_instances.get(nick)
                running = proc is not None and proc.poll() is None
                self._apply_elapsed_locked(sess, now)
                changed = True
                if not running:
                    ended.append(nick)
            if changed and not ended:
                self._save()
        for nick in ended:
            self.end_session(nick)

    def flush_all(self):
        """Finalize all active sessions cleanly on launcher exit."""
        with self._lock:
            nicks = list(self.active_sessions.keys())
        for nick in nicks:
            self.end_session(nick)

    def get_active_count(self) -> int:
        with self._lock:
            return len(self.active_sessions)

    def get_active_names(self) -> List[str]:
        with self._lock:
            return list(self.active_sessions.keys())

    def get_snapshot(self) -> Dict:
        """Return a thread-safe copy of analytics data including live active minutes."""
        now = time.time()
        with self._lock:
            daily = dict(self.data["daily_totals"])
            accounts = {k: dict(v) for k, v in self.data["account_totals"].items()}
            sessions = list(self.data["sessions"])
            active = list(self.active_sessions.values())

        today_ymd = datetime.date.today().strftime("%Y-%m-%d")
        for sess in active:
            extra = max(0.0, (now - sess["last_tick_ts"]) / 60.0)
            if extra > 0:
                daily[today_ymd] = daily.get(today_ymd, 0.0) + extra
                acc = accounts.setdefault(sess["account"], {"minutes": 0.0, "sessions": 1, "last_played": now})
                acc["minutes"] = acc.get("minutes", 0.0) + extra
            live_dur = sess["accum_mins"] + extra
            sessions.append({
                "account": sess["account"],
                "category": sess["category"],
                "server": sess["server"],
                "steam": sess["steam"],
                "start_ts": sess["start_ts"],
                "end_ts": now,
                "duration_mins": round(live_dur, 2),
                "date": datetime.datetime.fromtimestamp(sess["start_ts"]).strftime("%Y-%m-%d"),
                "live": True,
            })

        return {
            "daily_totals": daily,
            "account_totals": accounts,
            "sessions": sessions,
            "active_count": len(active),
        }

    def get_kpis(self) -> Dict:
        snap = self.get_snapshot()
        daily = snap["daily_totals"]
        today = datetime.date.today()

        series_7 = []
        labels_7 = []
        for i in range(6, -1, -1):
            d = today - datetime.timedelta(days=i)
            series_7.append(float(daily.get(d.strftime("%Y-%m-%d"), 0.0)))
            labels_7.append(d.strftime("%a"))

        today_mins = series_7[-1]
        week_mins = sum(series_7)
        prev_week_mins = sum(
            float(daily.get((today - datetime.timedelta(days=i)).strftime("%Y-%m-%d"), 0.0))
            for i in range(7, 14)
        )
        avg_daily_7 = week_mins / 7.0
        today_delta = ((today_mins - avg_daily_7) / avg_daily_7 * 100.0) if avg_daily_7 > 0 else None
        week_delta = ((week_mins - prev_week_mins) / prev_week_mins * 100.0) if prev_week_mins > 0 else None

        active_30 = 0
        mins_30 = 0.0
        for i in range(30):
            v = float(daily.get((today - datetime.timedelta(days=i)).strftime("%Y-%m-%d"), 0.0))
            if v > 0:
                active_30 += 1
                mins_30 += v

        total_mins = sum(float(v.get("minutes", 0.0)) for v in snap["account_totals"].values())
        total_sessions = sum(int(v.get("sessions", 0)) for v in snap["account_totals"].values())

        return {
            "today_mins": today_mins,
            "today_delta": today_delta,
            "week_mins": week_mins,
            "week_delta": week_delta,
            "series_7": series_7,
            "labels_7": labels_7,
            "active_30": active_30,
            "mins_30": mins_30,
            "total_mins": total_mins,
            "total_sessions": total_sessions,
            "tracked_accounts": len(snap["account_totals"]),
            "active_count": snap["active_count"],
        }

    def get_monthly_recap(self, month_offset: int = 0) -> Dict:
        """Compute Kuro-style Monthly Recap (0 = This Month, -1 = Last Month)."""
        snap = self.get_snapshot()
        today = datetime.date.today()

        year = today.year
        month = today.month + month_offset
        while month <= 0:
            month += 12
            year -= 1
        while month > 12:
            month -= 12
            year += 1

        prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
        ym_prefix = f"{year:04d}-{month:02d}-"
        prev_ym_prefix = f"{prev_year:04d}-{prev_month:02d}-"

        daily = snap["daily_totals"]
        month_daily = {k: float(v) for k, v in daily.items() if k.startswith(ym_prefix) and float(v) > 0}
        prev_total = sum(float(v) for k, v in daily.items() if k.startswith(prev_ym_prefix))
        total_mins = sum(month_daily.values())
        delta_pct = ((total_mins - prev_total) / prev_total * 100.0) if prev_total > 0 else None

        # Max streak within month
        days_in_month = calendar.monthrange(year, month)[1]
        max_streak = 0
        cur_streak = 0
        for day_num in range(1, days_in_month + 1):
            ymd = f"{year:04d}-{month:02d}-{day_num:02d}"
            if ymd in month_daily:
                cur_streak += 1
                if cur_streak > max_streak:
                    max_streak = cur_streak
            else:
                cur_streak = 0

        # Account breakdown, longest session, favorite slot
        acc_mins: Dict[str, float] = defaultdict(float)
        longest_session: Tuple[str, float] = ("—", 0.0)
        slot_counts: Dict[str, float] = defaultdict(float)

        for s in snap["sessions"]:
            if not str(s.get("date", "")).startswith(ym_prefix):
                continue
            dur = float(s.get("duration_mins", 0.0))
            acc_name = str(s.get("account", "Unknown"))
            acc_mins[acc_name] += dur
            if dur > longest_session[1]:
                longest_session = (acc_name, dur)
            try:
                dt = datetime.datetime.fromtimestamp(float(s.get("start_ts", 0)))
                day_name = dt.strftime("%A")
                hr = dt.hour
                if 5 <= hr < 12:
                    period = "Morning"
                elif 12 <= hr < 17:
                    period = "Afternoon"
                elif 17 <= hr < 22:
                    period = "Evening"
                else:
                    period = "Night"
                slot_counts[f"{day_name} · {period}"] += max(dur, 1.0)
            except Exception:
                pass

        # Ensure total_mins reflects sessions if daily map lags
        if total_mins == 0 and acc_mins:
            total_mins = sum(acc_mins.values())

        ranked = sorted(acc_mins.items(), key=lambda x: x[1], reverse=True)
        top_accounts = []
        for name, mins in ranked[:3]:
            pct = (mins / total_mins * 100.0) if total_mins > 0 else 0.0
            top_accounts.append((name, mins, pct))

        favorite_slot = max(slot_counts.items(), key=lambda x: x[1])[0] if slot_counts else "—"

        return {
            "month_label": f"{calendar.month_name[month]} {year}",
            "total_mins": total_mins,
            "delta_pct": delta_pct,
            "active_days": len(month_daily),
            "max_streak": max_streak,
            "favorite_slot": favorite_slot,
            "top_accounts": top_accounts,
            "longest_session": longest_session,
        }

    def get_heatmap_data(self, weeks: int = 52) -> Dict:
        """Build 52-week x 7-day activity calendar data."""
        snap = self.get_snapshot()
        daily = snap["daily_totals"]
        today = datetime.date.today()

        # Align end to the end of the current week (Sunday)
        days_since_monday = today.weekday()  # Mon=0 .. Sun=6
        this_monday = today - datetime.timedelta(days=days_since_monday)
        start_monday = this_monday - datetime.timedelta(weeks=weeks - 1)

        grid = []  # list of columns (weeks), each column has 7 (date, mins)
        total_mins = 0.0
        active_days = 0
        max_day = 0.0

        for w in range(weeks):
            col = []
            for d_idx in range(7):
                day = start_monday + datetime.timedelta(days=w * 7 + d_idx)
                if day > today:
                    col.append((day, -1.0))
                else:
                    val = float(daily.get(day.strftime("%Y-%m-%d"), 0.0))
                    col.append((day, val))
                    if val > 0:
                        total_mins += val
                        active_days += 1
                        if val > max_day:
                            max_day = val
            grid.append(col)

        # Streaks across entire history
        best_streak = 0
        run = 0
        cur_day = start_monday
        while cur_day <= today:
            if float(daily.get(cur_day.strftime("%Y-%m-%d"), 0.0)) > 0:
                run += 1
                if run > best_streak:
                    best_streak = run
            else:
                run = 0
            cur_day += datetime.timedelta(days=1)

        current_streak = 0
        check = today
        if float(daily.get(check.strftime("%Y-%m-%d"), 0.0)) <= 0:
            check = today - datetime.timedelta(days=1)
        while float(daily.get(check.strftime("%Y-%m-%d"), 0.0)) > 0:
            current_streak += 1
            check -= datetime.timedelta(days=1)

        return {
            "grid": grid,
            "total_mins": total_mins,
            "active_days": active_days,
            "current_streak": current_streak,
            "best_streak": best_streak,
            "max_day": max_day,
        }


class KuroMiniBarChart(QWidget):
    """Sleek 7-day rounded vertical bar chart for Kuro KPI cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values: List[float] = [0.0] * 7
        self.labels: List[str] = ["M", "T", "W", "T", "F", "S", "S"]
        self.accent_color = QColor("#8FD1AD")
        self.setMinimumHeight(46)
        self.setMaximumHeight(52)

    def set_data(self, values: List[float], labels: List[str], accent_hex: str):
        self.values = values or [0.0] * 7
        self.labels = labels or [""] * len(self.values)
        self.accent_color = QColor(accent_hex)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing if PYQT_VER == 6 else QPainter.Antialiasing
        )
        w = self.width()
        h = self.height()
        n = max(1, len(self.values))
        max_v = max(1.0, max(self.values))
        gap = 6
        bar_w = max(6.0, (w - gap * (n - 1)) / n)
        chart_h = h - 14

        font = QFont("Segoe UI", 7)
        painter.setFont(font)

        for i, v in enumerate(self.values):
            x = i * (bar_w + gap)
            # Track background
            painter.setPen(Qt.PenStyle.NoPen if PYQT_VER == 6 else Qt.NoPen)
            painter.setBrush(QBrush(QColor(255, 255, 255, 14)))
            painter.drawRoundedRect(QRectF(x, 0, bar_w, chart_h), 3, 3)

            # Value bar
            if v > 0:
                bh = max(4.0, (v / max_v) * chart_h)
                c = QColor(self.accent_color)
                c.setAlpha(235 if i == n - 1 else 165)
                painter.setBrush(QBrush(c))
                painter.drawRoundedRect(QRectF(x, chart_h - bh, bar_w, bh), 3, 3)

            # Day initial label
            lbl = self.labels[i][:2] if i < len(self.labels) else ""
            painter.setPen(QColor("#A1A1AA" if i == n - 1 else "#63636B"))
            painter.drawText(
                QRectF(x - 2, chart_h + 1, bar_w + 4, 13),
                Qt.AlignmentFlag.AlignCenter if PYQT_VER == 6 else Qt.AlignCenter,
                lbl,
            )


class KuroHeatmapWidget(QWidget):
    """Kuro-style 52-week x 7-day Activity Heatmap Calendar with hover tooltips."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid: List[List[Tuple[datetime.date, float]]] = []
        self.max_day = 60.0
        self.heat_colors = [QColor(c) for c in KURO_PALETTES["sage"]["heat"]]
        self.cell_rects: List[Tuple[QRectF, datetime.date, float]] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(138)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding if PYQT_VER == 6 else QSizePolicy.Expanding,
            QSizePolicy.Policy.Fixed if PYQT_VER == 6 else QSizePolicy.Fixed,
        )

    def set_data(self, heatmap_data: Dict, palette_key: str = "sage"):
        self.grid = heatmap_data.get("grid", [])
        self.max_day = max(30.0, float(heatmap_data.get("max_day", 60.0)))
        pal = KURO_PALETTES.get(palette_key, KURO_PALETTES["sage"])
        self.heat_colors = [QColor(c) for c in pal["heat"]]
        self.update()

    def _level_color(self, mins: float) -> QColor:
        if mins <= 0:
            return self.heat_colors[0]
        ratio = mins / self.max_day
        if ratio < 0.25:
            return self.heat_colors[1]
        if ratio < 0.50:
            return self.heat_colors[2]
        if ratio < 0.78:
            return self.heat_colors[3]
        return self.heat_colors[4]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing if PYQT_VER == 6 else QPainter.Antialiasing
        )
        self.cell_rects.clear()
        if not self.grid:
            return

        left_margin = 34
        top_margin = 20
        weeks = len(self.grid)
        avail_w = max(200, self.width() - left_margin - 6)
        gap = 3
        cell = max(7.0, min(14.0, (avail_w - gap * (weeks - 1)) / weeks))

        font = QFont("Segoe UI", 8)
        painter.setFont(font)

        # Weekday labels (Mon, Wed, Fri)
        day_labels = {0: "Mon", 2: "Wed", 4: "Fri"}
        painter.setPen(QColor("#6E6E77"))
        for row_idx, label in day_labels.items():
            y = top_margin + row_idx * (cell + gap)
            painter.drawText(
                QRectF(0, y - 1, left_margin - 6, cell + 2),
                (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if PYQT_VER == 6
                else (Qt.AlignRight | Qt.AlignVCenter),
                label,
            )

        # Month headers + cells
        last_month = None
        for w_idx, col in enumerate(self.grid):
            x = left_margin + w_idx * (cell + gap)
            first_day = col[0][0]
            if first_day.month != last_month and (w_idx == 0 or first_day.day <= 7):
                last_month = first_day.month
                painter.setPen(QColor("#787882"))
                painter.drawText(
                    QRectF(x, 0, 38, top_margin - 3),
                    Qt.AlignmentFlag.AlignLeft if PYQT_VER == 6 else Qt.AlignLeft,
                    first_day.strftime("%b").lower(),
                )

            painter.setPen(Qt.PenStyle.NoPen if PYQT_VER == 6 else Qt.NoPen)
            for d_idx, (day, mins) in enumerate(col):
                if mins < 0:
                    continue
                y = top_margin + d_idx * (cell + gap)
                rect = QRectF(x, y, cell, cell)
                painter.setBrush(QBrush(self._level_color(mins)))
                painter.drawRoundedRect(rect, 2.5, 2.5)
                self.cell_rects.append((rect, day, mins))

    def mouseMoveEvent(self, event):
        pos = event.position() if PYQT_VER == 6 else event.pos()
        for rect, day, mins in self.cell_rects:
            if rect.contains(pos):
                tip = f"{day.strftime('%a, %d %b %Y')} — {format_duration(mins)}"
                gpos = event.globalPosition().toPoint() if PYQT_VER == 6 else event.globalPos()
                QToolTip.showText(gpos, tip, self)
                return
        QToolTip.hideText()


class KuroActivityView(QWidget):
    """Full Kuro-Launcher-inspired Activity & Stats Dashboard for Quick101."""

    palette_changed = pyqtSignal(str)

    def __init__(self, tracker: PlaytimeTracker, initial_palette: str = "sage", parent=None):
        super().__init__(parent)
        self.tracker = tracker
        self.palette_key = initial_palette if initial_palette in KURO_PALETTES else "sage"
        self.month_offset = 0  # 0 = This Month, -1 = Last Month
        self._setup_ui()
        self.refresh()

    def _card_style(self, radius: int = 16) -> str:
        return f"""
            QFrame {{
                background-color: #111114;
                border: 1px solid #222228;
                border-radius: {radius}px;
            }}
        """

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame if PYQT_VER == 6 else QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        self.root_layout = QVBoxLayout(container)
        self.root_layout.setContentsMargins(18, 12, 18, 22)
        self.root_layout.setSpacing(14)

        # --- Top Bar: Title + Live Session Pill + Accent Palette Pills ---
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        h1 = QLabel("Activity & Stats")
        h1.setStyleSheet("font-size: 20px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        sub = QLabel("Playtime analytics, monthly recap & 52-week Wizard101 activity calendar")
        sub.setStyleSheet("font-size: 11px; color: #7C7C86; background: transparent; border: none;")
        title_col.addWidget(h1)
        title_col.addWidget(sub)
        top_bar.addLayout(title_col)
        top_bar.addStretch()

        self.live_pill = QLabel("● Idle")
        self.live_pill.setStyleSheet(
            "background-color: #16161B; color: #8A8A95; border: 1px solid #26262E; "
            "border-radius: 13px; padding: 5px 12px; font-size: 11px; font-weight: 600;"
        )
        top_bar.addWidget(self.live_pill)

        # Palette switcher pills
        pal_wrap = QFrame()
        pal_wrap.setStyleSheet(
            "QFrame { background-color: #141418; border: 1px solid #23232A; border-radius: 16px; }"
        )
        pal_layout = QHBoxLayout(pal_wrap)
        pal_layout.setContentsMargins(4, 4, 4, 4)
        pal_layout.setSpacing(3)
        self.palette_btns: Dict[str, QPushButton] = {}
        for key, info in KURO_PALETTES.items():
            btn = QPushButton(info["label"])
            btn.setCursor(Qt.CursorShape.PointingHandCursor if PYQT_VER == 6 else Qt.PointingHandCursor)
            btn.setFixedHeight(24)
            btn.clicked.connect(lambda _=False, k=key: self.set_palette(k))
            pal_layout.addWidget(btn)
            self.palette_btns[key] = btn
        top_bar.addWidget(pal_wrap)

        self.root_layout.addLayout(top_bar)

        # --- Row 1: 4 Kuro KPI Cards ---
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        self.kpi_today_val, self.kpi_today_badge, self.kpi_today_sub, card1 = self._make_kpi_card("TODAY")
        kpi_row.addWidget(card1, 1)

        self.kpi_week_val, self.kpi_week_badge, self.kpi_week_sub, card2 = self._make_kpi_card("LAST 7 DAYS", with_chart=True)
        kpi_row.addWidget(card2, 1)

        self.kpi_month_val, self.kpi_month_badge, self.kpi_month_sub, card3 = self._make_kpi_card("30-DAY RHYTHM")
        kpi_row.addWidget(card3, 1)

        self.kpi_total_val, self.kpi_total_badge, self.kpi_total_sub, card4 = self._make_kpi_card("ALL-TIME")
        kpi_row.addWidget(card4, 1)

        self.root_layout.addLayout(kpi_row)

        # --- Row 2: Monthly Recap / Wrapped Card (Kuro style) ---
        recap_card = QFrame()
        recap_card.setStyleSheet(self._card_style(18))
        recap_v = QVBoxLayout(recap_card)
        recap_v.setContentsMargins(20, 18, 20, 18)
        recap_v.setSpacing(14)

        recap_hdr = QHBoxLayout()
        recap_title_box = QVBoxLayout()
        recap_title_box.setSpacing(2)
        self.recap_title = QLabel("✦ Monthly Recap")
        self.recap_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        recap_sub = QLabel("Your Wizard101 highlights and personal records for the month")
        recap_sub.setStyleSheet("font-size: 11px; color: #7C7C86; background: transparent; border: none;")
        recap_title_box.addWidget(self.recap_title)
        recap_title_box.addWidget(recap_sub)
        recap_hdr.addLayout(recap_title_box)
        recap_hdr.addStretch()

        toggle_frame = QFrame()
        toggle_frame.setStyleSheet("QFrame { background-color: #17171C; border: 1px solid #26262F; border-radius: 16px; }")
        toggle_h = QHBoxLayout(toggle_frame)
        toggle_h.setContentsMargins(4, 4, 4, 4)
        toggle_h.setSpacing(4)

        self.btn_this_month = QPushButton("This Month")
        self.btn_this_month.setCursor(Qt.CursorShape.PointingHandCursor if PYQT_VER == 6 else Qt.PointingHandCursor)
        self.btn_this_month.setFixedHeight(26)
        self.btn_this_month.clicked.connect(lambda: self.set_month_offset(0))
        toggle_h.addWidget(self.btn_this_month)

        self.btn_last_month = QPushButton("Last Month")
        self.btn_last_month.setCursor(Qt.CursorShape.PointingHandCursor if PYQT_VER == 6 else Qt.PointingHandCursor)
        self.btn_last_month.setFixedHeight(26)
        self.btn_last_month.clicked.connect(lambda: self.set_month_offset(-1))
        toggle_h.addWidget(self.btn_last_month)

        recap_hdr.addWidget(toggle_frame)
        recap_v.addLayout(recap_hdr)

        # Recap body: Left (Hero playtime + #1 Account + 3 mini stats) | Right (Top 3 Podium + Longest Session)
        recap_body = QHBoxLayout()
        recap_body.setSpacing(24)

        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        left_top = QHBoxLayout()
        self.recap_total_lbl = QLabel("0m")
        self.recap_total_lbl.setStyleSheet("font-size: 32px; font-weight: 800; color: #FFFFFF; background: transparent; border: none;")
        left_top.addWidget(self.recap_total_lbl)
        left_top.addStretch()
        self.recap_delta_lbl = QLabel("Live")
        left_top.addWidget(self.recap_delta_lbl)
        left_col.addLayout(left_top)

        # #1 Account highlight card
        top1_frame = QFrame()
        top1_frame.setStyleSheet("QFrame { background-color: #16161B; border: 1px solid #24242C; border-radius: 12px; }")
        top1_v = QVBoxLayout(top1_frame)
        top1_v.setContentsMargins(14, 12, 14, 12)
        top1_v.setSpacing(6)
        top1_tag = QLabel("🏆 #1 ACCOUNT OF THE MONTH")
        top1_tag.setStyleSheet("font-size: 10px; font-weight: 700; color: #F6C96C; letter-spacing: 0.8px; background: transparent; border: none;")
        self.top1_name_lbl = QLabel("No sessions yet")
        self.top1_name_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #FFFFFF; background: transparent; border: none;")
        self.top1_meta_lbl = QLabel("Launch an account via Quick101 to start tracking")
        self.top1_meta_lbl.setStyleSheet("font-size: 11px; color: #8C8C96; background: transparent; border: none;")
        self.top1_bar_bg = QFrame()
        self.top1_bar_bg.setFixedHeight(5)
        self.top1_bar_bg.setStyleSheet("background-color: #24242D; border-radius: 2px; border: none;")
        self.top1_bar_fill = QFrame(self.top1_bar_bg)
        self.top1_bar_fill.setFixedHeight(5)
        top1_v.addWidget(top1_tag)
        top1_v.addWidget(self.top1_name_lbl)
        top1_v.addWidget(self.top1_meta_lbl)
        top1_v.addWidget(self.top1_bar_bg)
        left_col.addWidget(top1_frame)

        # Mini stats footer (Active days, Max streak, Favorite slot)
        mini_row = QHBoxLayout()
        mini_row.setSpacing(16)
        self.mini_active_val, mini1 = self._make_mini_stat("Active days")
        self.mini_streak_val, mini2 = self._make_mini_stat("Max streak")
        self.mini_slot_val, mini3 = self._make_mini_stat("Favorite slot")
        mini_row.addLayout(mini1)
        mini_row.addLayout(mini2)
        mini_row.addLayout(mini3)
        mini_row.addStretch()
        left_col.addLayout(mini_row)

        recap_body.addLayout(left_col, 5)

        # Right column: Podium
        right_col = QVBoxLayout()
        right_col.setSpacing(10)
        podium_hdr = QLabel("Monthly Account Podium")
        podium_hdr.setStyleSheet("font-size: 12px; font-weight: 600; color: #9C9CA6; background: transparent; border: none;")
        right_col.addWidget(podium_hdr)

        self.podium_rows: List[Tuple[QLabel, QLabel, QFrame, QFrame]] = []
        for rank in (1, 2, 3):
            row_w = QWidget()
            row_w.setStyleSheet("background: transparent;")
            rv = QVBoxLayout(row_w)
            rv.setContentsMargins(0, 2, 0, 2)
            rv.setSpacing(5)
            top_line = QHBoxLayout()
            name_lbl = QLabel(f"#{rank}  —")
            name_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #E4E4E9; background: transparent; border: none;")
            dur_lbl = QLabel("0m")
            dur_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #9C9CA6; background: transparent; border: none;")
            top_line.addWidget(name_lbl)
            top_line.addStretch()
            top_line.addWidget(dur_lbl)
            rv.addLayout(top_line)

            bar_bg = QFrame()
            bar_bg.setFixedHeight(6)
            bar_bg.setStyleSheet("background-color: #1D1D24; border-radius: 3px; border: none;")
            bar_fill = QFrame(bar_bg)
            bar_fill.setFixedHeight(6)
            rv.addWidget(bar_bg)
            right_col.addWidget(row_w)
            self.podium_rows.append((name_lbl, dur_lbl, bar_bg, bar_fill))

        right_col.addStretch()

        longest_row = QHBoxLayout()
        longest_lbl = QLabel("⏱ Longest session")
        longest_lbl.setStyleSheet("font-size: 11px; color: #7C7C86; background: transparent; border: none;")
        self.longest_val_lbl = QLabel("—")
        self.longest_val_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        longest_row.addWidget(longest_lbl)
        longest_row.addStretch()
        longest_row.addWidget(self.longest_val_lbl)
        right_col.addLayout(longest_row)

        recap_body.addLayout(right_col, 6)
        recap_v.addLayout(recap_body)
        self.root_layout.addWidget(recap_card)

        # --- Row 3: 52-Week Activity Calendar Card ---
        cal_card = QFrame()
        cal_card.setStyleSheet(self._card_style(18))
        cal_v = QVBoxLayout(cal_card)
        cal_v.setContentsMargins(20, 16, 20, 16)
        cal_v.setSpacing(10)

        cal_hdr = QHBoxLayout()
        cal_left = QVBoxLayout()
        cal_left.setSpacing(2)
        self.cal_title_lbl = QLabel("Activity Calendar · 0m")
        self.cal_title_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        self.cal_meta_lbl = QLabel("0 active days · Streak: 0d · Record: 0d")
        self.cal_meta_lbl.setStyleSheet("font-size: 11px; color: #7C7C86; background: transparent; border: none;")
        cal_left.addWidget(self.cal_title_lbl)
        cal_left.addWidget(self.cal_meta_lbl)
        cal_hdr.addLayout(cal_left)
        cal_hdr.addStretch()

        # Legend: Less [][][][][] More
        legend_h = QHBoxLayout()
        legend_h.setSpacing(4)
        less_lbl = QLabel("Less")
        less_lbl.setStyleSheet("font-size: 10px; color: #7C7C86; background: transparent; border: none;")
        legend_h.addWidget(less_lbl)
        self.legend_swatches: List[QFrame] = []
        for _ in range(5):
            sw = QFrame()
            sw.setFixedSize(11, 11)
            legend_h.addWidget(sw)
            self.legend_swatches.append(sw)
        more_lbl = QLabel("More")
        more_lbl.setStyleSheet("font-size: 10px; color: #7C7C86; background: transparent; border: none;")
        legend_h.addWidget(more_lbl)
        cal_hdr.addLayout(legend_h)

        cal_v.addLayout(cal_hdr)

        self.heatmap = KuroHeatmapWidget()
        cal_v.addWidget(self.heatmap)
        self.root_layout.addWidget(cal_card)

        # --- Row 4: Recent Sessions Card ---
        sess_card = QFrame()
        sess_card.setStyleSheet(self._card_style(18))
        sess_v = QVBoxLayout(sess_card)
        sess_v.setContentsMargins(20, 16, 20, 16)
        sess_v.setSpacing(8)
        sess_title = QLabel("Recent Sessions")
        sess_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        sess_v.addWidget(sess_title)

        self.sessions_list_layout = QVBoxLayout()
        self.sessions_list_layout.setSpacing(6)
        sess_v.addLayout(self.sessions_list_layout)
        self.root_layout.addWidget(sess_card)

        self.root_layout.addStretch()
        scroll.setWidget(container)
        outer.addWidget(scroll)

    def _make_kpi_card(self, label: str, with_chart: bool = False):
        card = QFrame()
        card.setStyleSheet(self._card_style(16))
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel(label)
        lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #7C7C86; letter-spacing: 1px; background: transparent; border: none;")
        badge = QLabel("Live")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(badge)
        v.addLayout(hdr)

        val = QLabel("0m")
        val.setStyleSheet("font-size: 22px; font-weight: 800; color: #FFFFFF; background: transparent; border: none;")
        v.addWidget(val)

        if with_chart:
            self.week_bar_chart = KuroMiniBarChart()
            v.addWidget(self.week_bar_chart)

        sub = QLabel("")
        sub.setStyleSheet("font-size: 10px; color: #7C7C86; background: transparent; border: none;")
        v.addWidget(sub)
        return val, badge, sub, card

    def _make_mini_stat(self, label: str):
        v = QVBoxLayout()
        v.setSpacing(2)
        l = QLabel(label)
        l.setStyleSheet("font-size: 10px; color: #7C7C86; background: transparent; border: none;")
        val = QLabel("0")
        val.setStyleSheet("font-size: 13px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
        v.addWidget(l)
        v.addWidget(val)
        return val, v

    def _style_delta_badge(self, lbl: QLabel, pct: Optional[float]):
        if pct is None:
            lbl.setText("Live")
            lbl.setStyleSheet(
                "background-color: #1B1B22; color: #9C9CA6; border-radius: 10px; "
                "padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
            )
        elif pct >= 0:
            lbl.setText(f"↑ {abs(int(round(pct)))}%")
            lbl.setStyleSheet(
                "background-color: rgba(16, 185, 129, 0.16); color: #6EE7B7; border-radius: 10px; "
                "padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
            )
        else:
            lbl.setText(f"↓ {abs(int(round(pct)))}%")
            lbl.setStyleSheet(
                "background-color: rgba(244, 63, 94, 0.16); color: #FDA4AF; border-radius: 10px; "
                "padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
            )

    def set_palette(self, key: str):
        if key not in KURO_PALETTES:
            return
        self.palette_key = key
        self.palette_changed.emit(key)
        self.refresh()

    def set_month_offset(self, offset: int):
        self.month_offset = offset
        self.refresh()

    def refresh(self):
        pal = KURO_PALETTES.get(self.palette_key, KURO_PALETTES["sage"])
        primary = pal["primary"]

        # Palette buttons
        for k, btn in self.palette_btns.items():
            if k == self.palette_key:
                btn.setStyleSheet(
                    "QPushButton { background-color: #FFFFFF; color: #09090B; border: none; "
                    "border-radius: 12px; padding: 0px 10px; font-size: 10px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: transparent; color: #8A8A95; border: none; "
                    "border-radius: 12px; padding: 0px 10px; font-size: 10px; font-weight: 600; }"
                    "QPushButton:hover { color: #FFFFFF; background-color: #202028; }"
                )

        # Month toggle buttons
        for btn, active in (
            (self.btn_this_month, self.month_offset == 0),
            (self.btn_last_month, self.month_offset == -1),
        ):
            if active:
                btn.setStyleSheet(
                    "QPushButton { background-color: #FFFFFF; color: #09090B; border: none; "
                    "border-radius: 13px; padding: 0px 12px; font-size: 11px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: transparent; color: #8A8A95; border: none; "
                    "border-radius: 13px; padding: 0px 12px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { color: #FFFFFF; }"
                )

        # KPIs
        kpis = self.tracker.get_kpis()
        if kpis["active_count"] > 0:
            self.live_pill.setText(f"● {kpis['active_count']} active session(s)")
            self.live_pill.setStyleSheet(
                f"background-color: rgba(86, 160, 123, 0.16); color: {primary}; "
                f"border: 1px solid rgba(143, 209, 173, 0.32); border-radius: 13px; "
                "padding: 5px 12px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.live_pill.setText("● Idle")
            self.live_pill.setStyleSheet(
                "background-color: #16161B; color: #8A8A95; border: 1px solid #26262E; "
                "border-radius: 13px; padding: 5px 12px; font-size: 11px; font-weight: 600;"
            )

        self.kpi_today_val.setText(format_duration(kpis["today_mins"]))
        self._style_delta_badge(self.kpi_today_badge, kpis["today_delta"])
        self.kpi_today_sub.setText("vs 7-day daily avg")

        self.kpi_week_val.setText(format_duration(kpis["week_mins"]))
        self._style_delta_badge(self.kpi_week_badge, kpis["week_delta"])
        self.kpi_week_sub.setText("vs previous 7 days")
        self.week_bar_chart.set_data(kpis["series_7"], kpis["labels_7"], primary)

        pct30 = int(round((kpis["active_30"] / 30.0) * 100))
        self.kpi_month_val.setText(f"{kpis['active_30']} / 30 d")
        self.kpi_month_badge.setText(f"{pct30}%")
        self.kpi_month_badge.setStyleSheet(
            f"background-color: #1C1C23; color: {primary}; border-radius: 10px; "
            "padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
        )
        self.kpi_month_sub.setText(f"{format_duration(kpis['mins_30'])} played in 30d")

        self.kpi_total_val.setText(format_duration(kpis["total_mins"]))
        self.kpi_total_badge.setText(f"{kpis['total_sessions']} runs")
        self.kpi_total_badge.setStyleSheet(
            "background-color: #1C1C23; color: #D4D4D8; border-radius: 10px; "
            "padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
        )
        self.kpi_total_sub.setText(f"{kpis['tracked_accounts']} tracked account(s)")

        # Monthly Recap
        recap = self.tracker.get_monthly_recap(self.month_offset)
        self.recap_title.setText(f"✦ Monthly Recap · {recap['month_label']}")
        self.recap_total_lbl.setText(format_duration(recap["total_mins"]))
        self._style_delta_badge(self.recap_delta_lbl, recap["delta_pct"])

        self.mini_active_val.setText(f"{recap['active_days']}d")
        self.mini_streak_val.setText(f"🔥 {recap['max_streak']}d")
        self.mini_slot_val.setText(recap["favorite_slot"])

        top = recap["top_accounts"]
        if top:
            t_name, t_mins, t_pct = top[0]
            self.top1_name_lbl.setText(t_name)
            self.top1_meta_lbl.setText(f"{format_duration(t_mins)} · {int(round(t_pct))}% of the month")
            fill_w = max(8, int(round((t_pct / 100.0) * max(120, self.top1_bar_bg.width() or 260))))
            self.top1_bar_fill.setGeometry(0, 0, fill_w, 5)
            self.top1_bar_fill.setStyleSheet(f"background-color: {primary}; border-radius: 2px; border: none;")
        else:
            self.top1_name_lbl.setText("No sessions yet")
            self.top1_meta_lbl.setText("Launch an account via Quick101 to start tracking")
            self.top1_bar_fill.setGeometry(0, 0, 0, 5)

        max_top_mins = top[0][1] if top else 1.0
        for idx, (name_lbl, dur_lbl, bar_bg, bar_fill) in enumerate(self.podium_rows):
            if idx < len(top):
                nm, mn, _ = top[idx]
                name_lbl.setText(f"#{idx + 1}   {nm}")
                dur_lbl.setText(format_duration(mn))
                frac = mn / max(0.01, max_top_mins)
                bw = max(10, int(round(frac * max(160, bar_bg.width() or 320))))
                bar_fill.setGeometry(0, 0, bw, 6)
                bar_fill.setStyleSheet(f"background-color: {primary}; border-radius: 3px; border: none;")
            else:
                name_lbl.setText(f"#{idx + 1}   —")
                dur_lbl.setText("0m")
                bar_fill.setGeometry(0, 0, 0, 6)

        l_acc, l_mins = recap["longest_session"]
        self.longest_val_lbl.setText(f"{format_duration(l_mins)} · {l_acc}" if l_mins > 0 else "—")

        # Heatmap
        hdata = self.tracker.get_heatmap_data(52)
        self.cal_title_lbl.setText(f"Activity Calendar · {format_duration(hdata['total_mins'])}")
        self.cal_meta_lbl.setText(
            f"{hdata['active_days']} active days · Streak: {hdata['current_streak']}d · Record: {hdata['best_streak']}d"
        )
        for sw, color_hex in zip(self.legend_swatches, pal["heat"]):
            sw.setStyleSheet(f"background-color: {color_hex}; border-radius: 2px; border: none;")
        self.heatmap.set_data(hdata, self.palette_key)

        # Recent Sessions
        while self.sessions_list_layout.count():
            item = self.sessions_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        snap = self.tracker.get_snapshot()
        recent = sorted(snap["sessions"], key=lambda s: float(s.get("start_ts", 0)), reverse=True)[:6]
        if not recent:
            empty = QLabel("No sessions recorded yet. Launch a Wizard101 account to begin tracking playtime.")
            empty.setStyleSheet("font-size: 11px; color: #6E6E77; padding: 6px 0px; background: transparent; border: none;")
            self.sessions_list_layout.addWidget(empty)
        else:
            for s in recent:
                row = QFrame()
                row.setStyleSheet("QFrame { background-color: #16161B; border: 1px solid #22222A; border-radius: 10px; }")
                rh = QHBoxLayout(row)
                rh.setContentsMargins(12, 8, 12, 8)
                rh.setSpacing(10)

                acc_lbl = QLabel(str(s.get("account", "Account")))
                acc_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #FAFAFA; background: transparent; border: none;")
                rh.addWidget(acc_lbl)

                srv_tag = QLabel(str(s.get("server", "US")) + (" · Steam" if s.get("steam") else ""))
                srv_tag.setStyleSheet(
                    "background-color: #202028; color: #A1A1AA; border-radius: 8px; "
                    "padding: 2px 8px; font-size: 10px; font-weight: 600; border: none;"
                )
                rh.addWidget(srv_tag)

                if s.get("live"):
                    live_tag = QLabel("LIVE")
                    live_tag.setStyleSheet(
                        f"background-color: rgba(86, 160, 123, 0.2); color: {primary}; "
                        "border-radius: 8px; padding: 2px 7px; font-size: 9px; font-weight: 700; border: none;"
                    )
                    rh.addWidget(live_tag)

                rh.addStretch()

                try:
                    dt_str = datetime.datetime.fromtimestamp(float(s.get("start_ts", 0))).strftime("%d %b %H:%M")
                except Exception:
                    dt_str = str(s.get("date", ""))
                date_lbl = QLabel(dt_str)
                date_lbl.setStyleSheet("font-size: 11px; color: #7C7C86; background: transparent; border: none;")
                rh.addWidget(date_lbl)

                dur_lbl = QLabel(format_duration(float(s.get("duration_mins", 0.0))))
                dur_lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {primary}; background: transparent; border: none;")
                rh.addWidget(dur_lbl)
                self.sessions_list_layout.addWidget(row)
