#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面番茄钟。

仅使用 Python 标准库（tkinter）实现，无需安装第三方依赖。
运行方式：python pomodoro.py
"""

import json
import math
import threading
import time
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import messagebox

try:
    import winsound  # Windows 下用于播放提示音
except ImportError:  # 其他系统退回 Tk 自带的提示音
    winsound = None

# ---------- 路径 ----------
BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "settings.json"  # 用户设置
STATS_PATH = BASE_DIR / "stats.json"        # 今日完成数量

# ---------- 配色（深色主题） ----------
BG = "#17181f"
PANEL = "#20222b"
PANEL_LIGHT = "#2a2d38"
TRACK = "#323543"
TEXT = "#f4f5f9"
MUTED = "#8b90a5"

FOCUS_COLOR = "#ff6b6b"   # 专注：番茄红
SHORT_COLOR = "#3ddc97"   # 短休息：薄荷绿
LONG_COLOR = "#5b8def"    # 长休息：天蓝

FONT_UI = "Microsoft YaHei UI"

# 每个模式的界面信息：标签、颜色、对应的设置项
MODES = {
    "focus": {"label": "专注", "color": FOCUS_COLOR, "key": "focus_minutes"},
    "short": {"label": "短休息", "color": SHORT_COLOR, "key": "short_minutes"},
    "long": {"label": "长休息", "color": LONG_COLOR, "key": "long_minutes"},
}
MODE_ORDER = ("focus", "short", "long")

# 默认设置（用户设置会与这里合并）
DEFAULT_SETTINGS = {
    "focus_minutes": 25,
    "short_minutes": 5,
    "long_minutes": 15,
    "long_interval": 4,       # 每完成几个番茄进入一次长休息
    "auto_start_break": True,  # 专注结束后自动开始休息
    "auto_start_focus": False,  # 休息结束后自动开始专注
    "sound": True,             # 阶段结束提示音
    "always_on_top": False,    # 窗口置顶
}


# ---------- 通用小工具 ----------
def load_json(path, default):
    """读取 JSON 文件；文件不存在或内容损坏时返回默认值。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(default, dict) and isinstance(data, dict):
            merged = dict(default)
            merged.update({k: v for k, v in data.items() if k in default})
            return merged
        return data
    except (OSError, ValueError):
        return default


def save_json(path, data):
    """把数据写入 JSON 文件，失败时静默忽略（不影响计时）。"""
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def format_time(seconds):
    """把秒数格式化为 MM:SS，向上取整，保证刚开始时显示 25:00。"""
    seconds = max(0, math.ceil(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class PomodoroApp(tk.Tk):
    """番茄钟主窗口。"""

    def __init__(self):
        super().__init__()

        self.settings = load_json(SETTINGS_PATH, DEFAULT_SETTINGS)
        self._load_stats()

        # 计时状态
        self.mode = "focus"
        self.total = float(self._duration(self.mode))
        self.remaining = self.total
        self.running = False
        self._deadline = 0.0     # 计时运行时的截止时刻（time.monotonic）
        self._job = None         # tkinter 的 after 回调句柄
        self._time_shown = ""
        self._title_shown = ""
        self._deg_shown = -1

        # 弹窗与子窗口
        self._toast = None
        self._settings_win = None

        # 主窗口基础设置
        self.title("番茄钟")
        self.configure(bg=BG)
        self.resizable(False, False)
        self._center_window(380, 520)
        self.iconphoto(True, self._make_icon())

        self._build_ui()

        self.attributes("-topmost", bool(self.settings.get("always_on_top")))
        self.bind("<Key>", self._on_key)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._refresh_mode_style()
        self._rebuild_dots()
        self._refresh_display()
        self._update_stats_label()
        self._update_status()
        self._update_start_button()

    # ---------- 初始化辅助 ----------
    def _load_stats(self):
        """读取今日完成的番茄数，跨天自动清零。"""
        today = date.today().isoformat()
        data = load_json(STATS_PATH, {"date": today, "count": 0})
        if not isinstance(data, dict) or data.get("date") != today:
            data = {"date": today, "count": 0}
        try:
            count = max(0, int(data.get("count", 0) or 0))
        except (TypeError, ValueError):
            count = 0
        self.stats = {"date": today, "count": count}

    def _center_window(self, width, height):
        """把窗口放到屏幕中间偏上的位置。"""
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _make_icon(self):
        """用代码画一个 32x32 的番茄图标，避免额外的图片文件。"""
        size = 32
        img = tk.PhotoImage(width=size, height=size)
        for y in range(size):
            for x in range(size):
                px, py = x + 0.5, y + 0.5
                color = BG
                # 番茄果实：以 (16, 19) 为圆心
                if (px - 16) ** 2 + (py - 19) ** 2 <= 10.5 ** 2:
                    color = FOCUS_COLOR
                    # 左上角加一点高光
                    if (px - 12.5) ** 2 + (py - 15.5) ** 2 <= 2.8 ** 2:
                        color = "#ff9c9c"
                # 顶部绿叶：上窄下宽的小三角形
                if 3 <= py <= 9 and abs(px - 16) <= (py - 2) * 0.8 + 0.6:
                    color = SHORT_COLOR
                img.put(color, (x, y))
        return img

    # ---------- 界面搭建 ----------
    def _build_ui(self):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        # 顶部：模式切换（专注 / 短休息 / 长休息）
        tabs = tk.Frame(outer, bg=PANEL)
        tabs.pack(fill="x")
        self.tab_buttons = {}
        for mode in MODE_ORDER:
            btn = tk.Button(
                tabs,
                text=MODES[mode]["label"],
                command=lambda m=mode: self._switch_mode(m),
                font=(FONT_UI, 10, "bold"),
                relief="flat", bd=0, highlightthickness=0,
                bg=PANEL, fg=MUTED,
                activebackground=PANEL_LIGHT, activeforeground=TEXT,
                cursor="hand2", takefocus=0, pady=7,
            )
            btn.pack(side="left", expand=True, fill="x")
            self.tab_buttons[mode] = btn

        # 中部：圆形进度环 + 倒计时
        self.canvas = tk.Canvas(outer, width=280, height=280, bg=BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack(pady=(16, 0))
        c = self.canvas
        c.create_oval(14, 14, 266, 266, outline=TRACK, width=12)
        self.ring_progress = c.create_arc(
            14, 14, 266, 266, start=90, extent=0, style="arc",
            outline=FOCUS_COLOR, width=12,
        )
        self.mode_label = c.create_text(
            140, 94, text="专注", fill=MUTED, font=(FONT_UI, 11),
        )
        self.time_text = c.create_text(
            140, 138, text="25:00", fill=TEXT, font=("Segoe UI", 40, "bold"),
        )
        self.status_text = c.create_text(
            140, 184, text="", fill=MUTED, font=(FONT_UI, 9),
        )
        self.dots = []
        # 点击圆环也可以开始 / 暂停
        c.bind("<Button-1>", lambda _e: self.toggle_running())

        # 操作按钮：开始 / 暂停、重置、跳过
        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(14, 0))
        self.start_btn = tk.Button(
            actions, text="开始", command=self.toggle_running,
            font=(FONT_UI, 12, "bold"), relief="flat", bd=0,
            highlightthickness=0, cursor="hand2", takefocus=0, pady=8,
            bg=FOCUS_COLOR, fg=BG,
            activebackground=FOCUS_COLOR, activeforeground=BG,
        )
        self.start_btn.pack(side="left", fill="x", expand=True)

        for text, cmd in (("重置", self.reset_timer), ("跳过", self.skip_timer)):
            btn = tk.Button(
                actions, text=text, command=cmd, width=6,
                font=(FONT_UI, 10), relief="flat", bd=0,
                highlightthickness=0, cursor="hand2", takefocus=0, pady=8,
                bg=PANEL, fg=MUTED,
                activebackground=PANEL_LIGHT, activeforeground=TEXT,
            )
            btn.pack(side="left", padx=(8, 0))

        # 底部：今日统计、置顶开关、设置入口
        footer = tk.Frame(outer, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(12, 0))

        self.stats_label = tk.Label(
            footer, text="今日完成 0 个番茄", bg=BG, fg=MUTED,
            font=(FONT_UI, 9),
        )
        self.stats_label.pack(side="left")

        self.settings_btn = tk.Button(
            footer, text="设置", command=self.open_settings,
            bg=BG, fg=MUTED, activebackground=BG, activeforeground=TEXT,
            relief="flat", bd=0, highlightthickness=0,
            font=(FONT_UI, 9), cursor="hand2", takefocus=0,
        )
        self.settings_btn.pack(side="right")

        self.topmost_var = tk.BooleanVar(
            value=bool(self.settings.get("always_on_top")),
        )
        self.topmost_cb = tk.Checkbutton(
            footer, text="窗口置顶", variable=self.topmost_var,
            command=self._toggle_topmost,
            bg=BG, fg=MUTED, activebackground=BG, activeforeground=TEXT,
            selectcolor=PANEL_LIGHT, relief="flat", bd=0,
            highlightthickness=0, font=(FONT_UI, 9),
            cursor="hand2", takefocus=0,
        )
        self.topmost_cb.pack(side="right", padx=(0, 12))

    # ---------- 界面刷新 ----------
    def _refresh_mode_style(self):
        """根据当前模式，刷新标签页、按钮、进度环的强调色。"""
        color = MODES[self.mode]["color"]
        for mode, btn in self.tab_buttons.items():
            if mode == self.mode:
                btn.configure(bg=color, fg=BG,
                              activebackground=color, activeforeground=BG)
            else:
                btn.configure(bg=PANEL, fg=MUTED,
                              activebackground=PANEL_LIGHT, activeforeground=TEXT)
        self.canvas.itemconfigure(self.mode_label,
                                  text=MODES[self.mode]["label"], fill=color)
        self.canvas.itemconfigure(self.ring_progress, outline=color)
        self.start_btn.configure(bg=color, activebackground=color)
        self._update_dots()

    def _refresh_display(self):
        """刷新倒计时文字、进度环与窗口标题。"""
        text = format_time(self.remaining)
        if text != self._time_shown:
            self._time_shown = text
            self.canvas.itemconfigure(self.time_text, text=text)
        title = f"{text} · {MODES[self.mode]['label']} · 番茄钟"
        if title != self._title_shown:
            self._title_shown = title
            self.title(title)

        frac = (self.remaining / self.total) if self.total else 0.0
        frac = max(0.0, min(1.0, frac))
        deg = int(round(frac * 360))
        if deg != self._deg_shown:
            self._deg_shown = deg
            extent = -min(deg, 359.99)
            self.canvas.itemconfigure(self.ring_progress, extent=extent)

    def _rebuild_dots(self):
        """按长休息间隔重建计时器下方的小圆点。"""
        for item in self.dots:
            self.canvas.delete(item)
        self.dots = []
        interval = self._interval()
        gap = 16
        start_x = 140 - (interval - 1) * gap / 2
        for i in range(interval):
            x = start_x + i * gap
            self.dots.append(self.canvas.create_oval(
                x - 3.5, 216 - 3.5, x + 3.5, 216 + 3.5,
                outline=MUTED, width=1,
            ))
        self._update_dots()

    def _update_dots(self):
        """点亮本轮已完成的番茄圆点。"""
        interval = self._interval()
        filled = self.stats["count"] % interval
        # 刚完成一轮、正在长休息时，保持 4 个点全亮
        if filled == 0 and self.stats["count"] > 0 and self.mode == "long":
            filled = interval
        for i, item in enumerate(self.dots):
            if i < filled:
                self.canvas.itemconfigure(item, fill=FOCUS_COLOR, outline=FOCUS_COLOR)
            else:
                self.canvas.itemconfigure(item, fill="", outline=MUTED)

    def _update_stats_label(self):
        self.stats_label.configure(text=f"今日完成 {self.stats['count']} 个番茄")

    def _update_status(self):
        """刷新圆环内的小字提示。"""
        interval = self._interval()
        if self.mode == "focus":
            index = self.stats["count"] % interval + 1
            text = f"本轮第 {index} / {interval} 个番茄"
        elif self.mode == "short":
            text = "放松眼睛，起来走动一下"
        else:
            text = "好好休息，喝杯水吧"
        # 中途暂停时给出提示
        if not self.running and 0 < self.remaining < self.total - 0.5:
            text += " · 已暂停"
        self.canvas.itemconfigure(self.status_text, text=text, fill=MUTED)

    def _update_start_button(self):
        if self.running:
            self.start_btn.configure(text="暂停")
        elif 0 < self.remaining < self.total:
            self.start_btn.configure(text="继续")
        else:
            self.start_btn.configure(text="开始")

    # ---------- 模式与时长 ----------
    def _interval(self):
        try:
            return max(1, int(self.settings.get("long_interval", 4)))
        except (TypeError, ValueError):
            return 4

    def _duration(self, mode):
        """读取某个模式的时长（秒）。"""
        try:
            minutes = max(1, int(self.settings.get(MODES[mode]["key"], 25)))
        except (TypeError, ValueError):
            minutes = 25
        return minutes * 60

    def set_mode(self, mode):
        """切换到指定模式，并重置该模式的倒计时。"""
        self._stop_timer()
        self.mode = mode
        self.total = float(self._duration(mode))
        self.remaining = self.total
        self._refresh_mode_style()
        self._refresh_display()
        self._update_status()
        self._update_start_button()

    def _switch_mode(self, mode):
        """用户手动点击顶部的模式标签。"""
        if mode == self.mode:
            return
        if self.running and not messagebox.askyesno(
            "切换模式", "当前计时还在进行，切换会重置本轮计时，确定吗？",
            parent=self,
        ):
            return
        self.set_mode(mode)

    def _next_mode(self):
        """按番茄工作法规则推算下一个阶段。"""
        if self.mode != "focus":
            return "focus"
        if self.stats["count"] % self._interval() == 0:
            return "long"
        return "short"

    # ---------- 计时控制 ----------
    def toggle_running(self):
        if self.running:
            self._pause()
        else:
            self._start()

    def _start(self):
        if self.running:
            return
        if self.remaining <= 0:
            self.remaining = self.total
        self.running = True
        self._deadline = time.monotonic() + self.remaining
        self._update_start_button()
        self._update_status()
        self._tick()

    def _pause(self):
        if not self.running:
            return
        self.remaining = max(0.0, self._deadline - time.monotonic())
        self._stop_timer()
        self._refresh_display()
        self._update_status()
        self._update_start_button()

    def _stop_timer(self):
        """停止计时并取消待执行的刷新任务（不改变剩余时间）。"""
        self.running = False
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _tick(self):
        """每 100 毫秒刷新一次界面；以单调时钟为准，避免累积误差。"""
        self._job = None
        if not self.running:
            return
        self.remaining = max(0.0, self._deadline - time.monotonic())
        self._refresh_display()
        if self.remaining <= 0.05:
            self._finish_phase()
            return
        self._job = self.after(100, self._tick)

    def reset_timer(self):
        self._stop_timer()
        self.remaining = self.total
        self._refresh_display()
        self._update_status()
        self._update_start_button()

    def skip_timer(self):
        """跳过当前阶段，直接进入下一阶段（被跳过的专注不计入完成数）。"""
        self._stop_timer()
        self.set_mode(self._next_mode())

    def _finish_phase(self):
        """当前阶段自然结束时的处理：统计、切换模式、提醒。"""
        self._stop_timer()
        self.remaining = 0.0
        self._refresh_display()

        finished = self.mode
        if finished == "focus":
            self.stats["count"] += 1
            self.stats["date"] = date.today().isoformat()
            save_json(STATS_PATH, self.stats)
            self._update_stats_label()

        next_mode = self._next_mode()
        auto_key = "auto_start_focus" if next_mode == "focus" else "auto_start_break"

        self.set_mode(next_mode)

        if finished == "focus":
            message = "专注完成，休息一下吧！"
        else:
            message = "休息结束，开始下一轮专注吧！"

        if self.settings.get(auto_key):
            self._start()

        self._play_sound()
        self._show_toast(message)

    # ---------- 提醒 ----------
    def _play_sound(self):
        """播放阶段结束提示音（在后台线程里播放，避免界面卡顿）。"""
        if not self.settings.get("sound"):
            return
        if winsound is None:
            self.bell()
            return

        def _beep():
            try:
                for freq, ms in ((880, 150), (1175, 150), (1568, 280)):
                    winsound.Beep(freq, ms)
            except RuntimeError:
                pass

        threading.Thread(target=_beep, daemon=True).start()

    def _show_toast(self, message):
        """在屏幕右下角显示阶段结束提醒。"""
        self._close_toast()
        color = MODES[self.mode]["color"]

        toast = tk.Toplevel(self)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.configure(bg=color)  # 外圈作为强调色边框

        body = tk.Frame(toast, bg=PANEL)
        body.pack(padx=2, pady=2)
        tk.Label(
            body, text=message, bg=PANEL, fg=TEXT,
            font=(FONT_UI, 10, "bold"), wraplength=250, justify="left",
        ).pack(anchor="w", padx=16, pady=(14, 8))

        row = tk.Frame(body, bg=PANEL)
        row.pack(fill="x", padx=16, pady=(0, 12))

        if self.running:
            tk.Button(
                row, text="知道了", command=self._close_toast,
                bg=PANEL_LIGHT, fg=TEXT, activebackground=PANEL_LIGHT,
                activeforeground=TEXT, relief="flat", bd=0,
                highlightthickness=0, font=(FONT_UI, 9),
                cursor="hand2", takefocus=0, padx=12,
            ).pack(side="right")
        else:
            tk.Button(
                row, text="开始计时", command=self._start_from_toast,
                bg=color, fg=BG, activebackground=color, activeforeground=BG,
                relief="flat", bd=0, highlightthickness=0,
                font=(FONT_UI, 9, "bold"), cursor="hand2",
                takefocus=0, padx=12,
            ).pack(side="right")

        # 放到屏幕右下角（避开任务栏）
        toast.update_idletasks()
        w, h = toast.winfo_width(), toast.winfo_height()
        x = max(0, toast.winfo_screenwidth() - w - 28)
        y = max(0, toast.winfo_screenheight() - h - 72)
        toast.geometry(f"+{x}+{y}")
        toast.after(10000, self._close_toast)  # 10 秒后自动关闭

        self._toast = toast

    def _close_toast(self):
        if self._toast is not None:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
            self._toast = None

    def _start_from_toast(self):
        self._close_toast()
        self._start()

    # ---------- 设置窗口 ----------
    def open_settings(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.deiconify()
            self._settings_win.lift()
            self._settings_win.focus_force()
            return

        win = tk.Toplevel(self)
        self._settings_win = win
        win.title("设置")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self)

        container = tk.Frame(win, bg=BG)
        container.pack(fill="both", expand=True, padx=20, pady=16)

        v_focus = tk.StringVar(value=str(self.settings["focus_minutes"]))
        v_short = tk.StringVar(value=str(self.settings["short_minutes"]))
        v_long = tk.StringVar(value=str(self.settings["long_minutes"]))
        v_interval = tk.StringVar(value=str(self.settings["long_interval"]))
        v_break_auto = tk.BooleanVar(value=bool(self.settings["auto_start_break"]))
        v_focus_auto = tk.BooleanVar(value=bool(self.settings["auto_start_focus"]))
        v_sound = tk.BooleanVar(value=bool(self.settings["sound"]))

        def number_row(label, var, suffix="分钟"):
            row = tk.Frame(container, bg=BG)
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, bg=BG, fg=TEXT,
                     font=(FONT_UI, 10)).pack(side="left")
            tk.Label(row, text=suffix, bg=BG, fg=MUTED,
                     font=(FONT_UI, 9)).pack(side="right")
            tk.Entry(
                row, textvariable=var, width=4, justify="center",
                bg=PANEL_LIGHT, fg=TEXT, insertbackground=TEXT,
                relief="flat", highlightthickness=1,
                highlightbackground=TRACK,
                highlightcolor=MODES[self.mode]["color"],
                font=(FONT_UI, 10),
            ).pack(side="right", padx=(0, 6), ipady=3)

        def check_row(label, var):
            tk.Checkbutton(
                container, text=label, variable=var, anchor="w",
                bg=BG, fg=TEXT, activebackground=BG, activeforeground=TEXT,
                selectcolor=PANEL_LIGHT, bd=0, highlightthickness=0,
                font=(FONT_UI, 10), cursor="hand2", takefocus=0,
            ).pack(fill="x", pady=4)

        number_row("专注时长", v_focus)
        number_row("短休息时长", v_short)
        number_row("长休息时长", v_long)
        number_row("长休息间隔", v_interval, suffix="个番茄")
        check_row("专注结束后自动开始休息", v_break_auto)
        check_row("休息结束后自动开始专注", v_focus_auto)
        check_row("阶段结束时播放提示音", v_sound)

        def on_save():
            try:
                focus_min = int(str(v_focus.get()).strip())
                short_min = int(str(v_short.get()).strip())
                long_min = int(str(v_long.get()).strip())
                interval = int(str(v_interval.get()).strip())
            except ValueError:
                messagebox.showerror("输入无效", "时长和个数都必须是整数。",
                                     parent=win)
                return
            if not (1 <= focus_min <= 180 and 1 <= short_min <= 60
                    and 1 <= long_min <= 120 and 1 <= interval <= 12):
                messagebox.showerror(
                    "输入无效",
                    "请填写合理的数值：\n专注 1~180 分钟，短休息 1~60 分钟，"
                    "长休息 1~120 分钟，间隔 1~12 个。",
                    parent=win,
                )
                return

            self.settings.update({
                "focus_minutes": focus_min,
                "short_minutes": short_min,
                "long_minutes": long_min,
                "long_interval": interval,
                "auto_start_break": bool(v_break_auto.get()),
                "auto_start_focus": bool(v_focus_auto.get()),
                "sound": bool(v_sound.get()),
            })
            save_json(SETTINGS_PATH, self.settings)
            win.destroy()
            self._settings_win = None

            # 未在计时时立即生效；计时中则不打断，下一阶段生效
            if not self.running:
                self.set_mode(self.mode)
            self._rebuild_dots()
            self._update_status()

        def on_close():
            self._settings_win = None
            win.destroy()

        btns = tk.Frame(container, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        tk.Button(
            btns, text="保存", command=on_save,
            bg=MODES[self.mode]["color"], fg=BG,
            activebackground=MODES[self.mode]["color"], activeforeground=BG,
            relief="flat", bd=0, highlightthickness=0,
            font=(FONT_UI, 10, "bold"), cursor="hand2",
            takefocus=0, padx=16, pady=6,
        ).pack(side="right")
        tk.Button(
            btns, text="取消", command=on_close,
            bg=PANEL, fg=MUTED, activebackground=PANEL_LIGHT,
            activeforeground=TEXT, relief="flat", bd=0,
            highlightthickness=0, font=(FONT_UI, 10),
            cursor="hand2", takefocus=0, padx=16, pady=6,
        ).pack(side="right", padx=(0, 8))

        win.protocol("WM_DELETE_WINDOW", on_close)
        win.bind("<Escape>", lambda _e: on_close())
        win.bind("<Return>", lambda _e: on_save())

        # 让设置窗口在主窗口正中间弹出
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.grab_set()

    # ---------- 杂项 ----------
    def _toggle_topmost(self):
        on = bool(self.topmost_var.get())
        self.settings["always_on_top"] = on
        self.attributes("-topmost", on)
        save_json(SETTINGS_PATH, self.settings)

    def _on_key(self, event):
        """全局快捷键：空格开始/暂停，R 重置，S 跳过。"""
        if isinstance(self.focus_get(), (tk.Entry, tk.Spinbox)):
            return  # 正在输入数字时不触发快捷键
        key = event.keysym.lower()
        if key == "space":
            self.toggle_running()
            return "break"
        if key == "r":
            self.reset_timer()
            return "break"
        if key == "s":
            self.skip_timer()
            return "break"

    def _on_close(self):
        self._stop_timer()
        save_json(SETTINGS_PATH, self.settings)
        self.destroy()


def main():
    # 让任务栏把本程序当作独立应用（图标不乱跑）
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "pomodoro.desktop.timer",
        )
    except Exception:
        pass

    app = PomodoroApp()
    app.mainloop()


if __name__ == "__main__":
    main()
