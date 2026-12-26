# -*- coding: utf-8 -*-
"""
KlipsaSkillMacro — макро-рекордер в стиле TinyTask, но со своей привязкой клавиш.
Тёмный неоновый стиль. Запись мыши и клавиатуры, воспроизведение с петлями и скоростью,
сохранение макросов в .ksm.json, настраиваемые горячие клавиши (F7/F8/F9 по умолчанию).

Требуется: pip install pynput pillow
Сборка .exe (Windows): pyinstaller --onefile --windowed --icon=icon.ico --name=KlipsaSkillMacro KlipsaSkillMacro.py
"""
import os
import sys
import json
import time
import threading
import tkinter as tk
from tkinter import messagebox

APP_NAME = "KlipsaSkillMacro"
VERSION = "1.0.0"

# --- Папки рядом с программой (и с .exe после сборки) ---
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
MACROS_DIR = os.path.join(BASE_DIR, "macros")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
_ICON_BASE = getattr(sys, "_MEIPASS", BASE_DIR) if getattr(sys, "frozen", False) else BASE_DIR
ICON_PNG = os.path.join(_ICON_BASE, "icon.png")
if not os.path.exists(ICON_PNG):
    ICON_PNG = os.path.join(BASE_DIR, "icon.png")

# --- Неоновая палитра ---
BG = "#050508"
PANEL = "#0b0b16"
PANEL2 = "#101020"
CYAN = "#00e5ff"
MAGENTA = "#ff2ea6"
PURPLE = "#8b5cff"
GREEN = "#2eff8f"
RED = "#ff3b5c"
TEXT = "#e8f6ff"
MUTED = "#7d8aa5"
BORDER = "#1d2a4a"

try:
    from pynput import mouse as pyn_mouse
    from pynput import keyboard as pyn_keyboard
    HAS_PYNPUT = True
except Exception as e:  # на машине без pynput / без дисплея просто предупреждаем
    HAS_PYNPUT = False
    PYNPUT_ERROR = e
    pyn_mouse = None
    pyn_keyboard = None

DEFAULT_CONFIG = {
    "hotkeys": {
        "record_toggle": "f7",
        "play_toggle": "f8",
        "pause_toggle": "f9",
    },
    "speed": 1.0,
    "loops": 1,
    "infinite_loops": False,
    "countdown": 0,
    "record_mouse_move": True,
    "record_mouse_click": True,
    "record_keyboard": True,
    "move_interval_ms": 16,
    "minimize_on_play": False,
    "always_on_top": False,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    cfg["hotkeys"] = dict(DEFAULT_CONFIG["hotkeys"])
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if k == "hotkeys" and isinstance(v, dict):
                    cfg["hotkeys"].update(v)
                else:
                    cfg[k] = v
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


MOD_ALIASES = {
    "ctrl_l": "ctrl", "ctrl_r": "ctrl", "ctrl": "ctrl",
    "shift_l": "shift", "shift_r": "shift", "shift": "shift",
    "alt_l": "alt", "alt_r": "alt", "alt": "alt", "alt_gr": "alt",
    "cmd_l": "win", "cmd_r": "win", "cmd": "win",
}
MOD_ORDER = ["ctrl", "shift", "alt", "win"]


def combo_from_pressed(pressed_names, main_key_name):
    mods = []
    for n in pressed_names:
        m = MOD_ALIASES.get(n)
        if m and m not in mods:
            mods.append(m)
    mods.sort(key=lambda x: MOD_ORDER.index(x) if x in MOD_ORDER else 99)
    parts = mods + [main_key_name.lower()]
    return "+".join(parts)


def pretty_combo(combo):
    if not combo:
        return "—"
    names = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win"}
    out = []
    for p in combo.split("+"):
        out.append(names.get(p, p.upper() if len(p) > 1 else p.upper()))
    return "+".join(out)


def key_name_of(key):
    """Имя клавиши pynput -> строка для сохранения."""
    try:
        if isinstance(key, pyn_keyboard.Key):
            return key.name
        if isinstance(key, pyn_keyboard.KeyCode):
            if key.char:
                return key.char
            if key.vk:
                return "vk:%d" % key.vk
            return None
    except Exception:
        return None
    return None


def key_from_name(name):
    if name is None:
        return None
    if name.startswith("vk:"):
        try:
            return pyn_keyboard.KeyCode.from_vk(int(name[3:]))
        except Exception:
            return None
    try:
        return getattr(pyn_keyboard.Key, name)
    except Exception:
        pass
    if len(name) == 1:
        return pyn_keyboard.KeyCode.from_char(name)
    return None


class MacroApp:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        os.makedirs(MACROS_DIR, exist_ok=True)

        self.events = []
        self.recording = False
        self.playing = False
        self.paused = False
        self.stop_requested = threading.Event()
        self.record_start = 0.0
        self.last_move_t = 0.0
        self.last_move_pos = None

        self.mouse_listener = None
        self.kb_record_listener = None
        self.hotkey_listener = None

        self.mouse_ctrl = None
        self.kb_ctrl = None
        if HAS_PYNPUT:
            try:
                self.mouse_ctrl = pyn_mouse.Controller()
                self.kb_ctrl = pyn_keyboard.Controller()
            except Exception:
                pass

        # Нажатые клавиши — для сборки горячих комбинаций
        self._pressed = set()
        self._capturing_for = None
        self._ignore_release = set()

        self._build_ui()
        self._start_hotkey_listener()
        self._refresh_macro_list()
        self._apply_topmost()
        self._update_status("Готов")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------- UI ----------------
    def _build_ui(self):
        self.root.title("KlipsaSkillMacro")
        self.root.configure(bg=BG)
        self.root.geometry("540x680")
        self.root.minsize(500, 620)
        try:
            if os.path.exists(ICON_PNG):
                self._icon_img = tk.PhotoImage(file=ICON_PNG)
                # уменьшаем для шапки, если картинка большая
                w, h = self._icon_img.width(), self._icon_img.height()
                if w > 72:
                    factor = max(1, w // 72)
                    self._icon_small = self._icon_img.subsample(factor, factor)
                else:
                    self._icon_small = self._icon_img
                self.root.iconphoto(True, self._icon_img)
            else:
                self._icon_small = None
        except Exception:
            self._icon_small = None

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=18, pady=14)

        # Шапка
        header = tk.Frame(main, bg=BG)
        header.pack(fill="x")
        if self._icon_small is not None:
            lbl = tk.Label(header, image=self._icon_small, bg=BG)
            lbl.pack(side="left", padx=(0, 12))
        title_frame = tk.Frame(header, bg=BG)
        title_frame.pack(side="left", fill="x", expand=True)
        tk.Label(title_frame, text="KlipsaSkillMacro", bg=BG, fg=CYAN,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w")
        tk.Label(title_frame, text="MACRO RECORDER  •  NEON EDITION", bg=BG, fg=MAGENTA,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")

        # Статус
        status_frame = tk.Frame(main, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        status_frame.pack(fill="x", pady=(14, 0))
        self.status_dot = tk.Label(status_frame, text="●", bg=PANEL, fg=GREEN, font=("Segoe UI", 14))
        self.status_dot.pack(side="left", padx=12, pady=10)
        self.status_text = tk.Label(status_frame, text="Готов", bg=PANEL, fg=TEXT, font=("Segoe UI", 12, "bold"))
        self.status_text.pack(side="left")
        self.info_text = tk.Label(status_frame, text="0 событий • 0.0 c", bg=PANEL, fg=MUTED, font=("Segoe UI", 10))
        self.info_text.pack(side="right", padx=12)

        # Кнопки действий
        btn_frame = tk.Frame(main, bg=BG)
        btn_frame.pack(fill="x", pady=14)
        self.rec_btn = self._neon_button(btn_frame, "●  ЗАПИСЬ", RED, self.toggle_record)
        self.rec_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.play_btn = self._neon_button(btn_frame, "▶  ИГРАТЬ", GREEN, self.toggle_playback)
        self.play_btn.pack(side="left", fill="x", expand=True, padx=6)
        self.stop_btn = self._neon_button(btn_frame, "■  СТОП", CYAN, self.stop_all)
        self.stop_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # Параметры воспроизведения
        params = tk.LabelFrame(main, text=" ВОСПРОИЗВЕДЕНИЕ ", bg=PANEL, fg=CYAN,
                               font=("Segoe UI", 10, "bold"), highlightbackground=BORDER, highlightthickness=1)
        params.pack(fill="x", pady=(0, 12))

        row1 = tk.Frame(params, bg=PANEL)
        row1.pack(fill="x", padx=12, pady=(10, 2))
        tk.Label(row1, text="Скорость:", bg=PANEL, fg=TEXT, font=("Segoe UI", 10)).pack(side="left")
        self.speed_var = tk.DoubleVar(value=float(self.config.get("speed", 1.0)))
        self.speed_scale = tk.Scale(row1, from_=0.1, to=5.0, resolution=0.1, orient="horizontal",
                                    variable=self.speed_var, bg=PANEL, fg=CYAN, troughcolor=PANEL2,
                                    highlightthickness=0, sliderrelief="flat", showvalue=True,
                                    font=("Segoe UI", 9), command=lambda *_: self._save_cfg())
        self.speed_scale.pack(side="left", fill="x", expand=True, padx=10)

        row2 = tk.Frame(params, bg=PANEL)
        row2.pack(fill="x", padx=12, pady=2)
        tk.Label(row2, text="Повторов:", bg=PANEL, fg=TEXT, font=("Segoe UI", 10)).pack(side="left")
        self.loops_var = tk.IntVar(value=int(self.config.get("loops", 1)))
        loops_spin = tk.Spinbox(row2, from_=1, to=999, width=7, textvariable=self.loops_var,
                                bg=PANEL2, fg=TEXT, buttonbackground=PANEL2, relief="flat",
                                font=("Segoe UI", 11), command=self._save_cfg)
        loops_spin.pack(side="left", padx=(8, 4))
        self.infinite_var = tk.BooleanVar(value=bool(self.config.get("infinite_loops", False)))
        tk.Checkbutton(row2, text="бесконечно", variable=self.infinite_var, bg=PANEL, fg=TEXT,
                       activebackground=PANEL, selectcolor=PANEL2, font=("Segoe UI", 10),
                       command=self._save_cfg).pack(side="left", padx=8)

        tk.Label(row2, text="Задержка, с:", bg=PANEL, fg=TEXT, font=("Segoe UI", 10)).pack(side="left", padx=(10, 0))
        self.countdown_var = tk.IntVar(value=int(self.config.get("countdown", 0)))
        cd_spin = tk.Spinbox(row2, from_=0, to=30, width=5, textvariable=self.countdown_var,
                             bg=PANEL2, fg=TEXT, buttonbackground=PANEL2, relief="flat",
                             font=("Segoe UI", 11), command=self._save_cfg)
        cd_spin.pack(side="left", padx=(8, 0))
        tk.Frame(params, bg=PANEL).pack(pady=4)

        # Запись: что писать
        rec_frame = tk.LabelFrame(main, text=" ЗАПИСЬ ", bg=PANEL, fg=MAGENTA,
                                  font=("Segoe UI", 10, "bold"), highlightbackground=BORDER, highlightthickness=1)
        rec_frame.pack(fill="x", pady=(0, 12))
        opts = tk.Frame(rec_frame, bg=PANEL)
        opts.pack(fill="x", padx=12, pady=8)
        self.opt_move = tk.BooleanVar(value=bool(self.config.get("record_mouse_move", True)))
        self.opt_click = tk.BooleanVar(value=bool(self.config.get("record_mouse_click", True)))
        self.opt_keys = tk.BooleanVar(value=bool(self.config.get("record_keyboard", True)))
        self.opt_minimize = tk.BooleanVar(value=bool(self.config.get("minimize_on_play", False)))
        self.opt_topmost = tk.BooleanVar(value=bool(self.config.get("always_on_top", False)))
        for var, txt in [(self.opt_move, "Движение мыши"), (self.opt_click, "Клики и колесо"),
                         (self.opt_keys, "Клавиатура"), (self.opt_minimize, "Сворачивать при игре"),
                         (self.opt_topmost, "Поверх всех окон")]:
            tk.Checkbutton(opts, text=txt, variable=var, bg=PANEL, fg=TEXT, activebackground=PANEL,
                           selectcolor=PANEL2, font=("Segoe UI", 10), command=self._save_cfg).pack(side="left", padx=(0, 12))

        # Макросы: сохранить / загрузить
        macro_frame = tk.LabelFrame(main, text=" МАКРОСЫ ", bg=PANEL, fg=PURPLE,
                                    font=("Segoe UI", 10, "bold"), highlightbackground=BORDER, highlightthickness=1)
        macro_frame.pack(fill="both", expand=True, pady=(0, 12))
        name_row = tk.Frame(macro_frame, bg=PANEL)
        name_row.pack(fill="x", padx=12, pady=(10, 6))
        self.macro_name = tk.Entry(name_row, bg=PANEL2, fg=TEXT, relief="flat", font=("Segoe UI", 11),
                                   highlightbackground=BORDER, highlightthickness=1)
        self.macro_name.insert(0, "мой_макрос")
        self.macro_name.pack(side="left", fill="x", expand=True)
        save_btn = self._small_button(name_row, "Сохранить", CYAN, self.save_macro)
        save_btn.pack(side="left", padx=(8, 0))

        list_row = tk.Frame(macro_frame, bg=PANEL)
        list_row.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.macro_list = tk.Listbox(list_row, bg=PANEL2, fg=TEXT, relief="flat", font=("Segoe UI", 10),
                                     highlightbackground=BORDER, highlightthickness=1,
                                     activestyle="none", selectbackground="#123a4d")
        self.macro_list.pack(side="left", fill="both", expand=True)
        self.macro_list.bind("<Double-Button-1>", lambda e: self.load_selected_macro())
        side = tk.Frame(list_row, bg=PANEL)
        side.pack(side="left", fill="y", padx=(8, 0))
        self._small_button(side, "Загрузить", GREEN, self.load_selected_macro).pack(fill="x", pady=(0, 6))
        self._small_button(side, "Удалить", RED, self.delete_selected_macro).pack(fill="x", pady=(0, 6))
        self._small_button(side, "Обновить", MUTED, self._refresh_macro_list).pack(fill="x")

        # Горячие клавиши
        hk_frame = tk.LabelFrame(main, text=" ГОРЯЧИЕ КЛАВИШИ  (своя привязка) ", bg=PANEL, fg=CYAN,
                                 font=("Segoe UI", 10, "bold"), highlightbackground=BORDER, highlightthickness=1)
        hk_frame.pack(fill="x", pady=(0, 10))
        self.hk_labels = {}
        rows = [
            ("record_toggle", "Запись  старт / стоп"),
            ("play_toggle", "Играть  старт / стоп"),
            ("pause_toggle", "Пауза воспроизведения"),
        ]
        for action, label in rows:
            r = tk.Frame(hk_frame, bg=PANEL)
            r.pack(fill="x", padx=12, pady=5)
            tk.Label(r, text=label, bg=PANEL, fg=TEXT, font=("Segoe UI", 10)).pack(side="left")
            val = tk.Label(r, text=pretty_combo(self.config["hotkeys"].get(action, "")),
                           bg=PANEL2, fg=CYAN, font=("Segoe UI", 10, "bold"), width=18, relief="flat")
            val.pack(side="right")
            self.hk_labels[action] = val
            btn = self._small_button(r, "Изменить", PURPLE, lambda a=action, v=val: self._capture_hotkey(a, v))
            btn.pack(side="right", padx=(0, 8))
        tk.Frame(hk_frame, bg=PANEL).pack(pady=3)

        # Подвал
        foot = tk.Frame(main, bg=BG)
        foot.pack(fill="x")
        tk.Label(foot, text="KlipsaSkillMacro v%s • макросы лежат в папке macros" % VERSION,
                 bg=BG, fg=MUTED, font=("Segoe UI", 8)).pack(side="left")
        if not HAS_PYNPUT:
            tk.Label(foot, text="pynput не найден — установите: pip install pynput", bg=BG, fg=RED,
                     font=("Segoe UI", 8, "bold")).pack(side="right")

    def _neon_button(self, parent, text, color, command):
        return tk.Button(parent, text=text, command=command, bg=PANEL2, fg=color,
                         activebackground=color, activeforeground="#000000",
                         font=("Segoe UI", 12, "bold"), relief="flat", cursor="hand2",
                         highlightbackground=color, highlightthickness=1, pady=10)

    def _small_button(self, parent, text, color, command):
        return tk.Button(parent, text=text, command=command, bg=PANEL2, fg=color,
                         activebackground=color, activeforeground="#000000",
                         font=("Segoe UI", 9, "bold"), relief="flat", cursor="hand2",
                         highlightbackground=BORDER, highlightthickness=1, padx=10, pady=4)

    # ---------------- Конфиг / статус ----------------
    def _save_cfg(self):
        try:
            self.config["speed"] = float(self.speed_var.get())
            self.config["loops"] = int(self.loops_var.get())
            self.config["infinite_loops"] = bool(self.infinite_var.get())
            self.config["countdown"] = int(self.countdown_var.get())
            self.config["record_mouse_move"] = bool(self.opt_move.get())
            self.config["record_mouse_click"] = bool(self.opt_click.get())
            self.config["record_keyboard"] = bool(self.opt_keys.get())
            self.config["minimize_on_play"] = bool(self.opt_minimize.get())
            self.config["always_on_top"] = bool(self.opt_topmost.get())
            self.config["move_interval_ms"] = 16
        except Exception:
            pass
        save_config(self.config)
        self._apply_topmost()

    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.opt_topmost.get()))
        except Exception:
            pass

    def _update_status(self, text, color=None):
        if color is None:
            color = GREEN if text == "Готов" else (RED if "Запись" in text else CYAN)
        self.status_text.config(text=text)
        self.status_dot.config(fg=color)

    def _update_info(self):
        dur = (self.events[-1]["t"] if self.events else 0.0)
        self.info_text.config(text="%d событий • %.1f c" % (len(self.events), dur))

    def _ui_call(self, fn, *args):
        try:
            self.root.after(0, fn, *args)
        except Exception:
            pass

    # ---------------- Горячие клавиши ----------------
    def _start_hotkey_listener(self):
        if not HAS_PYNPUT:
            return
        try:
            self.hotkey_listener = pyn_keyboard.Listener(on_press=self._on_hotkey_press, on_release=self._on_hotkey_release)
            self.hotkey_listener.start()
        except Exception:
            self.hotkey_listener = None

    def _on_hotkey_press(self, key):
        name = key_name_of(key)
        if name is None:
            return
        is_mod = name in MOD_ALIASES
        if not is_mod:
            combo = combo_from_pressed(self._pressed, name)
            if self._capturing_for:
                action = self._capturing_for
                self._ui_call(self._finish_capture, action, combo)
                return
            hotkeys = self.config.get("hotkeys", {})
            if combo == hotkeys.get("record_toggle"):
                self._ignore_release.add(name)
                self._ui_call(self.toggle_record)
            elif combo == hotkeys.get("play_toggle"):
                self._ignore_release.add(name)
                self._ui_call(self.toggle_playback)
            elif combo == hotkeys.get("pause_toggle"):
                self._ignore_release.add(name)
                self._ui_call(self.toggle_pause)
        self._pressed.add(name)

    def _on_hotkey_release(self, key):
        name = key_name_of(key)
        if name:
            self._pressed.discard(name)

    def _capture_hotkey(self, action, label_widget):
        self._capturing_for = action
        label_widget.config(text="нажмите клавиши…", fg=MAGENTA)
        # Таймаут отмены через 10 секунд
        def cancel():
            if self._capturing_for == action:
                self._capturing_for = None
                label_widget.config(text=pretty_combo(self.config["hotkeys"].get(action, "")), fg=CYAN)
        self.root.after(10000, cancel)

    def _finish_capture(self, action, combo):
        self._capturing_for = None
        self.config["hotkeys"][action] = combo
        save_config(self.config)
        if action in self.hk_labels:
            self.hk_labels[action].config(text=pretty_combo(combo), fg=CYAN)
        self._update_status("Горячая клавиша: %s" % pretty_combo(combo))
        self.root.after(1500, lambda: self._update_status("Готов") if not self.recording and not self.playing else None)

    # ---------------- Запись ----------------
    def toggle_record(self):
        if self.playing:
            return
        if self.recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
        if not HAS_PYNPUT:
            messagebox.showwarning(APP_NAME, "Не установлен pynput.\nВыполните: pip install pynput")
            return
        self.events = []
        self.record_start = time.perf_counter()
        self.last_move_t = 0.0
        self.last_move_pos = None
        self.recording = True
        try:
            self.mouse_listener = pyn_mouse.Listener(
                on_move=self._on_mouse_move, on_click=self._on_mouse_click, on_scroll=self._on_mouse_scroll)
            self.mouse_listener.start()
            self.kb_record_listener = pyn_keyboard.Listener(
                on_press=self._on_key_press, on_release=self._on_key_release)
            self.kb_record_listener.start()
        except Exception as e:
            self.recording = False
            messagebox.showerror(APP_NAME, "Не удалось начать запись:\n%s" % e)
            return
        self._update_status("● Запись идёт…", RED)
        self.rec_btn.config(text="●  СТОП ЗАПИСИ")

    def stop_recording(self):
        self.recording = False
        for lst in (self.mouse_listener, self.kb_record_listener):
            try:
                if lst:
                    lst.stop()
            except Exception:
                pass
        self.mouse_listener = None
        self.kb_record_listener = None
        self._update_status("Запись остановлена — %d событий" % len(self.events))
        self.rec_btn.config(text="●  ЗАПИСЬ")
        self._update_info()

    def _now(self):
        return time.perf_counter() - self.record_start

    def _is_hotkey_main_key(self, name):
        hk = self.config.get("hotkeys", {})
        for combo in hk.values():
            if combo and combo.split("+")[-1] == name.lower():
                return True
        return False

    def _on_mouse_move(self, x, y):
        if not self.recording or not self.opt_move.get():
            return
        t = self._now()
        interval = int(self.config.get("move_interval_ms", 16)) / 1000.0
        if t - self.last_move_t < interval and self.last_move_pos is not None:
            if abs(x - self.last_move_pos[0]) < 2 and abs(y - self.last_move_pos[1]) < 2:
                return
        self.last_move_t = t
        self.last_move_pos = (x, y)
        self.events.append({"type": "mouse_move", "t": t, "x": int(x), "y": int(y)})

    def _on_mouse_click(self, x, y, button, pressed):
        if not self.recording or not self.opt_click.get():
            return
        btn = getattr(button, "name", str(button))
        self.events.append({"type": "mouse_click", "t": self._now(), "x": int(x), "y": int(y),
                            "button": btn, "pressed": bool(pressed)})

    def _on_mouse_scroll(self, x, y, dx, dy):
        if not self.recording or not self.opt_click.get():
            return
        self.events.append({"type": "mouse_scroll", "t": self._now(), "x": int(x), "y": int(y),
                            "dx": int(dx), "dy": int(dy)})

    def _on_key_press(self, key):
        if not self.recording or not self.opt_keys.get():
            return
        name = key_name_of(key)
        if name is None or self._is_hotkey_main_key(name):
            return
        self.events.append({"type": "key_press", "t": self._now(), "key": name})

    def _on_key_release(self, key):
        if not self.recording or not self.opt_keys.get():
            return
        name = key_name_of(key)
        if name is None or self._is_hotkey_main_key(name):
            return
        self.events.append({"type": "key_release", "t": self._now(), "key": name})

    # ---------------- Воспроизведение ----------------
    def toggle_playback(self):
        if self.recording:
            self.stop_recording()
            return
        if self.playing:
            self.stop_playback()
        else:
            self.start_playback()

    def toggle_pause(self):
        if not self.playing:
            return
        self.paused = not self.paused
        self._update_status("Пауза" if self.paused else "Воспроизведение…", PURPLE if self.paused else CYAN)
        self.play_btn.config(text="▶  ПРОДОЛЖИТЬ" if self.paused else "■  СТОП")

    def start_playback(self):
        if not self.events:
            messagebox.showwarning(APP_NAME, "Нет записанного макроса.\nНажмите ЗАПИСЬ и выполните действия.")
            return
        if not HAS_PYNPUT or self.mouse_ctrl is None:
            messagebox.showwarning(APP_NAME, "Не установлен pynput.\nВыполните: pip install pynput")
            return
        self._save_cfg()
        self.playing = True
        self.paused = False
        self.stop_requested.clear()
        self.play_btn.config(text="■  СТОП")
        if self.opt_minimize.get():
            try:
                self.root.iconify()
            except Exception:
                pass
        thread = threading.Thread(target=self._playback_worker, daemon=True)
        thread.start()

    def stop_playback(self):
        self.stop_requested.set()
        self.paused = False

    def stop_all(self):
        if self.recording:
            self.stop_recording()
        if self.playing:
            self.stop_playback()

    def _playback_worker(self):
        try:
            countdown = int(self.countdown_var.get())
            speed = float(self.speed_var.get()) or 1.0
            infinite = bool(self.infinite_var.get())
            loops = 0 if infinite else max(1, int(self.loops_var.get()))

            if countdown > 0:
                for i in range(countdown, 0, -1):
                    if self.stop_requested.is_set():
                        return
                    self._ui_call(self._update_status, "Старт через %d…" % i, PURPLE)
                    time.sleep(1.0)

            loop_no = 0
            while not self.stop_requested.is_set():
                loop_no += 1
                self._ui_call(self._update_status, "Воспроизведение… (круг %d)" % loop_no, CYAN)
                prev_t = 0.0
                for ev in self.events:
                    if self.stop_requested.is_set():
                        return
                    while self.paused and not self.stop_requested.is_set():
                        time.sleep(0.05)
                    delay = max(0.0, (ev.get("t", 0.0) - prev_t) / speed)
                    prev_t = ev.get("t", 0.0)
                    if delay > 0:
                        self._interruptible_sleep(delay)
                    if self.stop_requested.is_set():
                        return
                    self._execute_event(ev)
                if not infinite and loop_no >= loops:
                    break
        finally:
            self.playing = False
            self.paused = False
            self._ui_call(self._playback_finished)

    def _interruptible_sleep(self, seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            if self.stop_requested.is_set():
                return
            if self.paused:
                time.sleep(0.05)
                end += 0.05
                continue
            time.sleep(min(0.02, max(0.0, end - time.perf_counter())))

    def _playback_finished(self):
        self.play_btn.config(text="▶  ИГРАТЬ")
        self._update_status("Готов")
        try:
            self.root.deiconify()
        except Exception:
            pass

    def _execute_event(self, ev):
        try:
            t = ev.get("type")
            if t == "mouse_move":
                self.mouse_ctrl.position = (int(ev["x"]), int(ev["y"]))
            elif t == "mouse_click":
                self.mouse_ctrl.position = (int(ev["x"]), int(ev["y"]))
                btn = getattr(pyn_mouse.Button, ev.get("button", "left"), pyn_mouse.Button.left)
                if ev.get("pressed"):
                    self.mouse_ctrl.press(btn)
                else:
                    self.mouse_ctrl.release(btn)
            elif t == "mouse_scroll":
                self.mouse_ctrl.position = (int(ev["x"]), int(ev["y"]))
                self.mouse_ctrl.scroll(int(ev.get("dx", 0)), int(ev.get("dy", 0)))
            elif t == "key_press":
                k = key_from_name(ev.get("key"))
                if k is not None:
                    self.kb_ctrl.press(k)
            elif t == "key_release":
                k = key_from_name(ev.get("key"))
                if k is not None:
                    self.kb_ctrl.release(k)
        except Exception:
            pass

    # ---------------- Файлы макросов ----------------
    def _macro_files(self):
        try:
            return sorted(f for f in os.listdir(MACROS_DIR) if f.lower().endswith(".ksm.json"))
        except Exception:
            return []

    def _refresh_macro_list(self):
        self.macro_list.delete(0, tk.END)
        for f in self._macro_files():
            self.macro_list.insert(tk.END, f)

    def save_macro(self):
        if not self.events:
            messagebox.showwarning(APP_NAME, "Нет событий для сохранения. Сначала запишите макрос.")
            return
        name = self.macro_name.get().strip() or "macro"
        if not name.lower().endswith(".ksm.json"):
            name += ".ksm.json"
        path = os.path.join(MACROS_DIR, name)
        data = {
            "app": APP_NAME, "version": VERSION,
            "name": name, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "duration": self.events[-1]["t"] if self.events else 0.0,
            "events": self.events,
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            messagebox.showerror(APP_NAME, "Не удалось сохранить:\n%s" % e)
            return
        self._refresh_macro_list()
        self._update_status("Сохранён: %s" % name)

    def load_selected_macro(self):
        sel = self.macro_list.curselection()
        if not sel:
            messagebox.showwarning(APP_NAME, "Выберите макрос в списке.")
            return
        name = self.macro_list.get(sel[0])
        path = os.path.join(MACROS_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.events = data.get("events", [])
        except Exception as e:
            messagebox.showerror(APP_NAME, "Не удалось загрузить:\n%s" % e)
            return
        base = name[:-len(".ksm.json")] if name.lower().endswith(".ksm.json") else name
        self.macro_name.delete(0, tk.END)
        self.macro_name.insert(0, base)
        self._update_info()
        self._update_status("Загружен: %s (%d событий)" % (name, len(self.events)))

    def delete_selected_macro(self):
        sel = self.macro_list.curselection()
        if not sel:
            return
        name = self.macro_list.get(sel[0])
        try:
            os.remove(os.path.join(MACROS_DIR, name))
        except Exception as e:
            messagebox.showerror(APP_NAME, "Не удалось удалить:\n%s" % e)
            return
        self._refresh_macro_list()

    # ---------------- Закрытие ----------------
    def _on_close(self):
        self.stop_requested.set()
        if self.recording:
            self.stop_recording()
        try:
            if self.hotkey_listener:
                self.hotkey_listener.stop()
        except Exception:
            pass
        self._save_cfg()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = MacroApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
