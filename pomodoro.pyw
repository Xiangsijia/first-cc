# -*- coding: utf-8 -*-
"""番茄钟 — 单文件桌面番茄工作法计时器（Python 3.6+，无第三方依赖）

用法：双击本文件，或命令行运行 `python pomodoro.pyw`。
数据（设置与今日统计）保存在同目录的 pomodoro_data.json。
"""

import base64
import ctypes
import json
import math
import os
import struct
import threading
import time
import tkinter as tk
import zlib

try:
    import winsound
except Exception:
    winsound = None

APP_NAME = '番茄钟'

# ---------- 配色 ----------
BG = '#17181c'
CARD = '#212228'
CARD_HOVER = '#2b2d35'
TRACK = '#2e3038'
TEXT = '#f5f6f8'
MUTED = '#9aa0aa'
PIN_ON = '#2f6fed'
PIN_ON_HOVER = '#2559c4'

MODES = {
    'work':  ('专注', '#e5484d', '#c93b40'),
    'short': ('短休息', '#12b886', '#0da474'),
    'long':  ('长休息', '#3b82f6', '#2b6cd4'),
}

DEFAULT_SETTINGS = {
    'work': 25,
    'short': 5,
    'long': 15,
    'long_every': 4,
    'auto_start': False,
    'sound': True,
    'topmost': False,
}

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pomodoro_data.json')


# ---------- 系统相关 ----------
def enable_dpi_awareness():
    """让窗口在高分屏上保持清晰。需在创建 Tk 之前调用。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def flash_taskbar(root):
    """阶段完成时闪烁任务栏按钮，吸引注意。"""
    try:
        hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), 2)  # GA_ROOT

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [('cbSize', ctypes.c_uint),
                        ('hwnd', ctypes.c_void_p),
                        ('dwFlags', ctypes.c_uint),
                        ('uCount', ctypes.c_uint),
                        ('dwTimeout', ctypes.c_uint)]

        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x0F, 6, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except Exception:
        pass


def make_tomato_icon_png(size=64):
    """纯 Python 生成一个番茄图标的 PNG（用于窗口图标）。"""
    w = h = size
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0 + size * 0.05
    r = size * 0.40
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            dx = x - cx
            dy = y - cy
            cr = cg = cb = ca = 0
            if dx * dx + dy * dy <= r * r:
                t = max(0.0, min(1.0, (dx + r) / (2 * r)))
                cr = int(232 - 34 * t)
                cg = int(74 - 10 * t)
                cb = int(78 - 8 * t)
                ca = 255
            # 顶部叶子
            lx = (x - cx) / (r * 0.36)
            ly = (y - (cy - r * 0.92)) / (r * 0.20)
            if lx * lx + ly * ly <= 1.0:
                cr, cg, cb, ca = 47, 158, 68, 255
            row += bytes((cr, cg, cb, ca))
        rows.append(bytes(row))
    raw = b''.join(rows)

    def chunk(tag, data):
        out = struct.pack('>I', len(data)) + tag + data
        out += struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) +
            chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


# ---------- 数据存取 ----------
def load_data():
    data = {
        'settings': dict(DEFAULT_SETTINGS),
        'stats': {'date': time.strftime('%Y-%m-%d'), 'pomodoros': 0, 'focus_seconds': 0},
    }
    try:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            st = saved.get('settings') or {}
            for k, v in DEFAULT_SETTINGS.items():
                if k in st and isinstance(st[k], type(v)):
                    data['settings'][k] = st[k]
            stats = saved.get('stats') or {}
            if isinstance(stats.get('date'), str):
                data['stats']['date'] = stats['date']
            if isinstance(stats.get('pomodoros'), int):
                data['stats']['pomodoros'] = max(0, stats['pomodoros'])
            if isinstance(stats.get('focus_seconds'), int):
                data['stats']['focus_seconds'] = max(0, stats['focus_seconds'])
    except Exception:
        pass
    return data


# ---------- 圆角按钮（Canvas 绘制） ----------
def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundButton(tk.Canvas):
    def __init__(self, master, text, command=None, width=100, height=38,
                 bg=CARD, fg=TEXT, hover_bg=CARD_HOVER, font=None, radius=10):
        try:
            parent_bg = master.cget('bg')
        except Exception:
            parent_bg = BG
        tk.Canvas.__init__(self, master, width=width, height=height, bd=0,
                           highlightthickness=0, bg=parent_bg, cursor='hand2')
        self._command = command
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg
        self._shape = _round_rect(self, 1, 1, width - 1, height - 1, radius,
                                  fill=bg, outline='')
        self._label = self.create_text(width / 2.0, height / 2.0, text=text,
                                       fill=fg, font=font)
        self._pressed = False
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<ButtonPress-1>', self._on_press)
        self.bind('<ButtonRelease-1>', self._on_release)

    def _on_enter(self, _e):
        self.itemconfigure(self._shape, fill=self._hover_bg)

    def _on_leave(self, _e):
        self.itemconfigure(self._shape, fill=self._bg)
        self._pressed = False

    def _on_press(self, _e):
        self._pressed = True

    def _on_release(self, e):
        was = self._pressed
        self._pressed = False
        inside = 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()
        if was and inside and self._command:
            self._command()

    def set_text(self, text):
        self.itemconfigure(self._label, text=text)

    def set_colors(self, bg, hover_bg, fg):
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self.itemconfigure(self._shape, fill=bg)
        self.itemconfigure(self._label, fill=fg)


# ---------- 主程序 ----------
class PomodoroApp(object):
    def __init__(self, root):
        self.root = root
        self.data = load_data()
        self.settings = self.data['settings']
        self.stats = self.data['stats']
        self._roll_stats()
        self.s = max(1.0, min(2.5, float(root.winfo_fpixels('1i')) / 96.0))

        self.mode = 'work'
        self.total = self._duration('work')
        self.remaining = float(self.total)
        self.running = False
        self.last_tick = time.monotonic()
        self.cycle_done = 0
        self.settings_win = None
        self._stats_text = None

        self._set_icon()
        self._build_window()
        self._build_ui()
        self._build_circle()
        self._bind_keys()
        self._apply_topmost(self.settings.get('topmost', False), save=False)
        self.set_mode('work')
        self._tick()

    # ----- 缩放与字体 -----
    def sc(self, v):
        return int(round(v * self.s))

    def F(self, px, bold=False, family=None):
        return (family or 'Microsoft YaHei UI', -int(round(px * self.s)),
                'bold' if bold else 'normal')

    def _duration(self, mode):
        mins = int(self.settings.get(mode, DEFAULT_SETTINGS[mode]))
        return max(1, mins) * 60

    # ----- 窗口 -----
    def _set_icon(self):
        try:
            png = make_tomato_icon_png(64)
            self._icon = tk.PhotoImage(data=base64.b64encode(png).decode('ascii'))
            self.root.iconphoto(True, self._icon)
        except Exception:
            self._icon = None

    def _build_window(self):
        r = self.root
        r.title(APP_NAME)
        r.configure(bg=BG)
        w = self.sc(360)
        h = self.sc(468)
        sw = r.winfo_screenwidth()
        sh = r.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        r.geometry('%dx%d+%d+%d' % (w, h, x, y))
        r.resizable(False, False)
        r.protocol('WM_DELETE_WINDOW', self._on_close)

    def _build_ui(self):
        r = self.root
        pad = self.sc(20)

        # 顶栏：图标 + 标题 + 置顶
        top = tk.Frame(r, bg=BG)
        top.pack(fill='x', padx=pad, pady=(self.sc(16), 0))

        icw = self.sc(20)
        ich = self.sc(22)
        icon = tk.Canvas(top, width=icw, height=ich, bg=BG, highlightthickness=0)
        icon.pack(side='left')
        icx = icw / 2.0
        icy = ich / 2.0 + self.sc(1)
        ir = self.sc(8)
        icon.create_oval(icx - ir, icy - ir + self.sc(1), icx + ir, icy + ir + self.sc(1),
                         fill='#e5484d', outline='')
        icon.create_polygon(icx, icy - ir - self.sc(2),
                            icx - self.sc(5), icy - ir + self.sc(2),
                            icx + self.sc(5), icy - ir + self.sc(2),
                            fill='#2f9e44', outline='')

        tk.Label(top, text=APP_NAME, bg=BG, fg=TEXT,
                 font=self.F(14, True)).pack(side='left', padx=(self.sc(8), 0))

        self.pin_btn = RoundButton(top, '置顶', command=self._toggle_topmost,
                                   width=self.sc(56), height=self.sc(26),
                                   bg=CARD, fg=MUTED, hover_bg=CARD_HOVER,
                                   font=self.F(10), radius=self.sc(13))
        self.pin_btn.pack(side='right')

        # 圆环画布
        self.cv = tk.Canvas(r, width=self.sc(320), height=self.sc(300),
                            bg=BG, highlightthickness=0)
        self.cv.pack(pady=(self.sc(4), 0))

        # 按钮行
        btns = tk.Frame(r, bg=BG)
        btns.pack(pady=(self.sc(8), 0))
        self.start_btn = RoundButton(btns, '开始', command=self.toggle,
                                     width=self.sc(136), height=self.sc(44),
                                     bg=MODES['work'][1], fg='#ffffff',
                                     hover_bg=MODES['work'][2],
                                     font=self.F(14, True), radius=self.sc(12))
        self.start_btn.pack(side='left')
        self.reset_btn = RoundButton(btns, '重置', command=self.reset,
                                     width=self.sc(80), height=self.sc(44),
                                     bg=CARD, fg=TEXT, hover_bg=CARD_HOVER,
                                     font=self.F(12), radius=self.sc(12))
        self.reset_btn.pack(side='left', padx=self.sc(10))
        self.skip_btn = RoundButton(btns, '跳过', command=self.skip,
                                    width=self.sc(80), height=self.sc(44),
                                    bg=CARD, fg=TEXT, hover_bg=CARD_HOVER,
                                    font=self.F(12), radius=self.sc(12))
        self.skip_btn.pack(side='left')

        # 底栏：今日统计 + 设置
        bottom = tk.Frame(r, bg=BG)
        bottom.pack(fill='x', padx=pad, pady=(self.sc(14), self.sc(12)))
        self.stats_lbl = tk.Label(bottom, text='', bg=BG, fg=MUTED,
                                  font=self.F(10), anchor='w')
        self.stats_lbl.pack(side='left')
        self.cfg_btn = RoundButton(bottom, '设置', command=self.open_settings,
                                   width=self.sc(56), height=self.sc(28),
                                   bg=CARD, fg=TEXT, hover_bg=CARD_HOVER,
                                   font=self.F(10), radius=self.sc(14))
        self.cfg_btn.pack(side='right')

    def _build_circle(self):
        cv = self.cv
        self.cx = self.sc(160)
        self.cy = self.sc(142)
        self.rad = self.sc(108)
        self.ring_w = max(6, self.sc(12))
        bbox = (self.cx - self.rad, self.cy - self.rad,
                self.cx + self.rad, self.cy + self.rad)
        self.arc_track = cv.create_arc(*bbox, start=90, extent=-359.99,
                                       style='arc', width=self.ring_w,
                                       outline=TRACK)
        self.arc_prog = cv.create_arc(*bbox, start=90, extent=-359.99,
                                      style='arc', width=self.ring_w,
                                      outline=MODES['work'][1])
        self.time_item = cv.create_text(self.cx, self.cy - self.sc(6),
                                        text='25:00', fill=TEXT,
                                        font=self.F(46, True, 'Consolas'))
        self.mode_item = cv.create_text(self.cx, self.cy + self.sc(42),
                                        text='专注', fill=MUTED,
                                        font=self.F(12))
        self.dots = []
        self._rebuild_dots()

    def _rebuild_dots(self):
        for d in getattr(self, 'dots', []):
            self.cv.delete(d)
        self.dots = []
        n = max(2, int(self.settings.get('long_every', 4)))
        d = self.sc(8)
        gap = self.sc(18)
        total_w = n * d + (n - 1) * gap
        x0 = self.cx - total_w / 2.0 + d / 2.0
        y = self.cy + self.rad + self.sc(26)
        for i in range(n):
            x = x0 + i * (d + gap)
            item = self.cv.create_oval(x - d / 2.0, y - d / 2.0,
                                       x + d / 2.0, y + d / 2.0,
                                       fill=TRACK, outline='')
            self.dots.append(item)

    def _update_dots(self):
        color = MODES[self.mode][1]
        for i, item in enumerate(self.dots):
            self.cv.itemconfigure(item,
                                  fill=color if i < self.cycle_done else TRACK)

    # ----- 计时逻辑 -----
    def set_mode(self, mode, autostart=False):
        self.mode = mode
        self.total = self._duration(mode)
        self.remaining = float(self.total)
        self.running = False
        if mode == 'long':
            self.cycle_done = 0
        _label, color, hover = MODES[mode]
        self.start_btn.set_colors(color, hover, '#ffffff')
        self.cv.itemconfigure(self.arc_prog, outline=color)
        self.cv.itemconfigure(self.mode_item,
                              text=MODES[mode][0], fill=color)
        self._update_dots()
        self._render()
        if autostart:
            self.start()

    def start(self):
        if self.remaining <= 0:
            self.remaining = float(self.total)
        self.running = True
        self.last_tick = time.monotonic()

    def pause(self):
        self.running = False

    def toggle(self):
        if self.running:
            self.pause()
        else:
            self.start()
        self._render()

    def reset(self):
        self.running = False
        self.remaining = float(self.total)
        self._render()

    def skip(self):
        nxt = 'short' if self.mode == 'work' else 'work'
        self.set_mode(nxt)

    def _finish(self):
        finished = self.mode
        self._play_sound()
        flash_taskbar(self.root)
        try:
            self.root.bell()
        except Exception:
            pass
        if finished == 'work':
            self.stats['pomodoros'] += 1
            self.stats['focus_seconds'] += int(self.total)
            self.cycle_done += 1
            every = max(2, int(self.settings.get('long_every', 4)))
            nxt = 'long' if self.cycle_done >= every else 'short'
        else:
            nxt = 'work'
        self._save_data()
        self._update_stats_label()
        self.set_mode(nxt, autostart=bool(self.settings.get('auto_start', False)))

    def _tick(self):
        now = time.monotonic()
        if self.running:
            self.remaining -= (now - self.last_tick)
            self.last_tick = now
            if self.remaining <= 0:
                self.remaining = 0.0
                self.running = False
                self._finish()
        self._render()
        self.root.after(100, self._tick)

    # ----- 渲染 -----
    def _render(self):
        frac = 1.0
        if self.total > 0:
            frac = max(0.0, min(1.0, self.remaining / float(self.total)))
        extent = -359.99 * frac if frac > 0.001 else -0.001
        try:
            self.cv.itemconfigure(self.arc_prog, extent=extent)
        except Exception:
            pass

        secs = int(math.ceil(max(0.0, self.remaining) - 0.0001))
        m, s = divmod(secs, 60)
        txt = '%02d:%02d' % (m, s)
        self.cv.itemconfigure(self.time_item, text=txt)

        if self.running:
            btxt = '暂停'
        elif self.remaining < self.total - 0.5:
            btxt = '继续'
        else:
            btxt = '开始'
        self.start_btn.set_text(btxt)

        self.root.title('%s  %s · %s' % (txt, MODES[self.mode][0], APP_NAME))
        if self._stats_text is None:
            self._update_stats_label()

    def _update_stats_label(self):
        p = int(self.stats.get('pomodoros', 0))
        mins = int(self.stats.get('focus_seconds', 0)) // 60
        if p <= 0:
            text = '今天还没有番茄，开始专注吧'
        else:
            text = '今日 %d 个番茄 · 专注 %d 分钟' % (p, mins)
        self._stats_text = text
        try:
            self.stats_lbl.configure(text=text)
        except Exception:
            pass

    # ----- 提示音 / 数据 -----
    def _play_sound(self):
        if not self.settings.get('sound', True) or winsound is None:
            return

        def run():
            try:
                for freq, dur in ((880, 130), (1175, 130), (1568, 220)):
                    winsound.Beep(freq, dur)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _roll_stats(self):
        today = time.strftime('%Y-%m-%d')
        if self.stats.get('date') != today:
            self.stats = {'date': today, 'pomodoros': 0, 'focus_seconds': 0}

    def _save_data(self):
        payload = {'settings': self.settings, 'stats': self.stats}
        try:
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ----- 置顶 -----
    def _apply_topmost(self, on, save=True):
        self.settings['topmost'] = bool(on)
        try:
            self.root.attributes('-topmost', bool(on))
        except Exception:
            pass
        if on:
            self.pin_btn.set_colors(PIN_ON, PIN_ON_HOVER, '#ffffff')
        else:
            self.pin_btn.set_colors(CARD, CARD_HOVER, MUTED)
        if save:
            self._save_data()

    def _toggle_topmost(self):
        self._apply_topmost(not self.settings.get('topmost', False))

    # ----- 快捷键 -----
    def _bind_keys(self):
        self.root.bind('<space>', self._key_space)

        def guarded(fn):
            def handler(_e):
                w = self.root.focus_get()
                if w is not None and w.winfo_class() in ('Spinbox', 'Entry'):
                    return
                fn()
                return 'break'
            return handler

        self.root.bind('<Key-r>', guarded(self.reset))
        self.root.bind('<Key-R>', guarded(self.reset))
        self.root.bind('<Key-s>', guarded(self.skip))
        self.root.bind('<Key-S>', guarded(self.skip))
        self.root.bind('<Key-n>', guarded(self.skip))
        self.root.bind('<Key-N>', guarded(self.skip))

    def _key_space(self, _e):
        w = self.root.focus_get()
        if w is not None and w.winfo_class() in ('Spinbox', 'Entry'):
            return
        self.toggle()
        return 'break'

    # ----- 设置窗口 -----
    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.deiconify()
            self.settings_win.lift()
            return

        win = tk.Toplevel(self.root)
        win.title('设置')
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.protocol('WM_DELETE_WINDOW', lambda: close())
        self.settings_win = win

        fields = [
            ('专注时长（分钟）', 'work', 1, 180),
            ('短休息（分钟）', 'short', 1, 60),
            ('长休息（分钟）', 'long', 1, 120),
            ('每几个番茄长休息', 'long_every', 2, 12),
        ]
        vars_ = {}
        body = tk.Frame(win, bg=BG)
        body.pack(fill='x', padx=self.sc(20), pady=(self.sc(16), self.sc(4)))
        body.grid_columnconfigure(1, weight=1)
        for i, (label, key, lo, hi) in enumerate(fields):
            tk.Label(body, text=label, bg=BG, fg=TEXT,
                     font=self.F(11)).grid(row=i, column=0, sticky='w',
                                           pady=self.sc(4))
            var = tk.StringVar(value=str(self.settings.get(key,
                                                           DEFAULT_SETTINGS[key])))
            sp = tk.Spinbox(body, from_=lo, to=hi, textvariable=var, width=5,
                            justify='center', bg=CARD, fg=TEXT,
                            buttonbackground=CARD_HOVER, relief='flat', bd=0,
                            highlightthickness=0, insertbackground=TEXT,
                            font=self.F(11))
            sp.grid(row=i, column=1, sticky='e', pady=self.sc(4))
            vars_[key] = var

        opts = tk.Frame(win, bg=BG)
        opts.pack(fill='x', padx=self.sc(20), pady=(self.sc(6), 0))
        cb_auto = tk.BooleanVar(value=bool(self.settings.get('auto_start', False)))
        cb_sound = tk.BooleanVar(value=bool(self.settings.get('sound', True)))
        cb_top = tk.BooleanVar(value=bool(self.settings.get('topmost', False)))
        for text, var in (('自动开始下一阶段', cb_auto),
                          ('阶段完成时播放提示音', cb_sound),
                          ('窗口置顶', cb_top)):
            tk.Checkbutton(opts, text=text, variable=var, bg=BG, fg=TEXT,
                           activebackground=BG, activeforeground=TEXT,
                           selectcolor=CARD, font=self.F(11), bd=0,
                           highlightthickness=0, anchor='w').pack(fill='x',
                                                                  pady=self.sc(2))

        bar = tk.Frame(win, bg=BG)
        bar.pack(pady=(self.sc(14), self.sc(16)))

        def close():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()
            self.settings_win = None

        def save():
            for _label, key, lo, hi in fields:
                try:
                    v = int(str(vars_[key].get()).strip())
                except Exception:
                    v = DEFAULT_SETTINGS[key]
                self.settings[key] = max(lo, min(hi, v))
            self.settings['auto_start'] = bool(cb_auto.get())
            self.settings['sound'] = bool(cb_sound.get())
            want_topmost = bool(cb_top.get())
            close()
            self._apply_topmost(want_topmost)
            self._rebuild_dots()
            if self.running:
                self.total = self._duration(self.mode)  # 下一轮生效
                self._update_dots()
            else:
                self.set_mode(self.mode)
            self._save_data()

        save_btn = RoundButton(bar, '保存', command=save,
                               width=self.sc(96), height=self.sc(36),
                               bg=MODES['work'][1], fg='#ffffff',
                               hover_bg=MODES['work'][2],
                               font=self.F(12, True), radius=self.sc(10))
        save_btn.pack(side='left')
        cancel_btn = RoundButton(bar, '取消', command=close,
                                 width=self.sc(80), height=self.sc(36),
                                 bg=CARD, fg=TEXT, hover_bg=CARD_HOVER,
                                 font=self.F(12), radius=self.sc(10))
        cancel_btn.pack(side='left', padx=(self.sc(10), 0))

        win.update_idletasks()
        w = win.winfo_reqwidth()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + self.sc(90)
        win.geometry('+%d+%d' % (max(0, x), max(0, y)))
        try:
            win.grab_set()
        except Exception:
            pass

    # ----- 退出 -----
    def _on_close(self):
        self._save_data()
        self.root.destroy()


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    root.update_idletasks()
    app = PomodoroApp(root)

    if os.environ.get('POMODORO_SMOKE'):
        # 冒烟测试：关闭提示音，1.2 秒后把剩余时间置零触发一次完成流程
        app.settings['sound'] = False
        app.settings['auto_start'] = False
        app.start()
        root.after(600, lambda: setattr(app, 'remaining', 0.15))

        def report():
            print('SMOKE mode=%s stats=%s cycle=%s scale=%.2f' % (
                app.mode, app.stats, app.cycle_done, app.s))
            root.destroy()

        root.after(3000, report)

    root.mainloop()


if __name__ == '__main__':
    main()
