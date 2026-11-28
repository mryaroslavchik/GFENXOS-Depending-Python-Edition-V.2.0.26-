import json
import platform
import time
import tkinter as tk
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
from tkinter import colorchooser, messagebox

VERSION = "2.0.26"
_START = time.time()

CONFIG_FILE = Path(__file__).resolve().parent / "theme_config.json"
LEGACY_FILE = Path("theme_config.txt")  # старый формат (только имя темы)

THEMES = {
    "dark":   {"bg": "#1e1e1e", "taskbar": "#000000"},
    "matrix": {"bg": "black",   "taskbar": "#001100"},
    "kirmia": {"bg": "#2b1212", "taskbar": "#000000"},
}
DEFAULT_THEME = "dark"
CUSTOM_THEME = "custom"   # цвета берутся из custom_bg / custom_taskbar

ICON_PRESETS = {
    "small":  {"label": "Маленькие", "font": 8,  "width": 10, "step_x": 125, "step_y": 78},
    "normal": {"label": "Обычные",   "font": 10, "width": 12, "step_x": 150, "step_y": 90},
    "large":  {"label": "Большие",   "font": 12, "width": 14, "step_x": 185, "step_y": 112},
}
TASKBAR_MIN, TASKBAR_MAX, TASKBAR_DEFAULT = 64, 140, 64

DEFAULTS = {
    "theme": DEFAULT_THEME,
    "wallpaper": None,
    "accent": None,              # None = стандартный вид
    "custom_bg": "#1e1e1e",
    "custom_taskbar": "#000000",
    "icon_size": "normal",
    "taskbar_height": TASKBAR_DEFAULT,
    "autostart": [],
}

DEFAULT_ACCENT = "#4CAF50"
BG, MUTED, BTN = "#2d2d2d", "#cccccc", "#444444"

_config = None  # кэш: файл читается один раз


# ---------------------------------------------------------------- конфиг

def _load_config():
    global _config
    if _config is not None:
        return _config

    cfg = deepcopy(DEFAULTS)
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update(data)
    except (OSError, ValueError):
        try:  # миграция со старого theme_config.txt
            old = LEGACY_FILE.read_text(encoding="utf-8").strip()
            if old in THEMES:
                cfg["theme"] = old
        except OSError:
            pass
    _config = cfg
    return _config


def _save_config():
    try:
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_load_config(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)  # атомарная запись — файл не повредится при сбое
    except OSError:
        pass


def get_setting(key):
    return _load_config().get(key, deepcopy(DEFAULTS.get(key)))


def set_setting(key, value):
    cfg = _load_config()
    if cfg.get(key) != value:
        cfg[key] = value
        _save_config()


def reset_settings():
    global _config
    _config = deepcopy(DEFAULTS)
    try:
        CONFIG_FILE.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- удобные обёртки

def save_theme(theme_name):
    set_setting("theme", theme_name)


def load_theme():
    theme = get_setting("theme")
    return theme if theme in THEMES or theme == CUSTOM_THEME else DEFAULT_THEME


def save_wallpaper(path):
    set_setting("wallpaper", path)


def load_wallpaper():
    return get_setting("wallpaper")


def get_bg_color(theme_name):
    if theme_name == CUSTOM_THEME:
        return get_setting("custom_bg")
    return THEMES.get(theme_name, THEMES[DEFAULT_THEME])["bg"]


def get_taskbar_color(theme_name):
    if theme_name == CUSTOM_THEME:
        return get_setting("custom_taskbar")
    return THEMES.get(theme_name, THEMES[DEFAULT_THEME])["taskbar"]


def get_icon_preset():
    return ICON_PRESETS.get(get_setting("icon_size"), ICON_PRESETS["normal"])


def get_taskbar_height():
    try:
        h = int(get_setting("taskbar_height"))
    except (TypeError, ValueError):
        h = TASKBAR_DEFAULT
    return max(TASKBAR_MIN, min(TASKBAR_MAX, h))


def get_autostart():
    value = get_setting("autostart")
    return list(value) if isinstance(value, list) else []


# ---------------------------------------------------------------- окно настроек

def _btn(parent, text, command, bg=BTN, fg="white", **kw):
    return tk.Button(parent, text=text, command=command, bg=bg, fg=fg, relief="flat",
                     activebackground=bg, activeforeground=fg, **kw)


def open_settings(create_window, open_explorer_func, apply_theme_func,
                  apply_layout_func=None, program_names=()):
    win = create_window("Настройки", 520, 600)
    if not win:
        return
    win.configure(bg=BG)
    program_names = list(program_names)

    def apply_layout():
        if apply_layout_func:
            apply_layout_func()
        else:
            apply_theme_func(load_theme())

    def accent():
        return get_setting("accent") or DEFAULT_ACCENT

    tk.Label(win, text="Персонализация GFENXOS", font=("Arial", 16, "bold"),
             bg=BG, fg="white").pack(pady=(12, 8))
    tabbar = tk.Frame(win, bg=BG)
    tabbar.pack()
    body = tk.Frame(win, bg=BG)
    body.pack(fill="both", expand=True)

    tabs, tab_buttons, current = {}, {}, [None]

    def show(name):
        current[0] = name
        for f in tabs.values():
            f.pack_forget()
        tabs[name].pack(fill="both", expand=True, padx=15, pady=5)
        for n, b in tab_buttons.items():
            b.configure(bg=accent() if n == name else BTN, activebackground=accent() if n == name else BTN)

    def make_tab(name, title):
        tabs[name] = tk.Frame(body, bg=BG)
        b = _btn(tabbar, title, lambda n=name: show(n), padx=8)
        b.pack(side="left", padx=2, pady=(8, 4))
        tab_buttons[name] = b
        return tabs[name]

    def section(parent, text):
        tk.Label(parent, text=text, bg=BG, fg="white", font=("Arial", 11, "bold")).pack(pady=(14, 4), anchor="w")

    # ---- Персонализация
    p = make_tab("personal", "Персонализация")
    tk.Label(p, text="Чтобы сменить обои, откройте Проводник\nи дважды кликните по картинке.",
             bg=BG, fg=MUTED).pack(pady=(10, 5))
    row = tk.Frame(p, bg=BG)
    row.pack(pady=5)

    def clear_wallpaper():
        set_setting("wallpaper", None)
        apply_layout()

    _btn(row, "📁 Открыть Проводник", open_explorer_func, bg=DEFAULT_ACCENT, width=20).pack(side="left", padx=5)
    _btn(row, "Убрать обои", clear_wallpaper, width=14).pack(side="left", padx=5)

    section(p, "Глобальная тема системы:")

    def change_and_apply(theme_name):
        save_theme(theme_name)
        apply_theme_func(theme_name)

    row = tk.Frame(p, bg=BG)
    row.pack()
    for text, theme, bg, fg in (
        ("Тёмная", "dark", "#444", "white"),
        ("Матрица", "matrix", "#003300", "#0f0"),
        ("Кирминия", "kirmia", "#5c1d1d", "#ff8080"),
        ("Своя", CUSTOM_THEME, "#2a2a55", "#aab4ff"),
    ):
        _btn(row, text, lambda t=theme: change_and_apply(t), bg=bg, fg=fg, width=9).pack(side="left", padx=3)

    def pick(key, title):
        res = colorchooser.askcolor(color=get_setting(key), title=title, parent=win)
        if res and res[1]:
            set_setting(key, res[1])
            change_and_apply(CUSTOM_THEME)

    section(p, "Своя тема:")
    row = tk.Frame(p, bg=BG)
    row.pack()
    _btn(row, "Цвет фона…", lambda: pick("custom_bg", "Цвет фона"), width=16).pack(side="left", padx=5)
    _btn(row, "Цвет панели…", lambda: pick("custom_taskbar", "Цвет панели задач"), width=16).pack(side="left", padx=5)

    def set_accent(value):
        set_setting("accent", value)
        apply_theme_func(load_theme())
        show(current[0])

    def pick_accent():
        res = colorchooser.askcolor(color=accent(), title="Акцентный цвет", parent=win)
        if res and res[1]:
            set_accent(res[1])

    section(p, "Акцентный цвет (кнопка «Пуск», выделение, вкладки):")
    row = tk.Frame(p, bg=BG)
    row.pack()
    _btn(row, "Выбрать цвет…", pick_accent, width=16).pack(side="left", padx=5)
    _btn(row, "Сбросить", lambda: set_accent(None), width=16).pack(side="left", padx=5)

    # ---- Рабочий стол
    d = make_tab("desktop", "Рабочий стол")
    section(d, "Размер иконок:")
    icon_var = tk.StringVar(master=win, value=get_setting("icon_size"))

    def on_icon():
        set_setting("icon_size", icon_var.get())
        apply_layout()

    for key, preset in ICON_PRESETS.items():
        tk.Radiobutton(d, text=preset["label"], variable=icon_var, value=key, command=on_icon,
                       bg=BG, fg="white", selectcolor="#1e1e1e",
                       activebackground=BG, activeforeground="white").pack(anchor="w")

    section(d, "Высота панели задач:")
    tb_var = tk.IntVar(master=win, value=get_taskbar_height())
    scale = tk.Scale(d, from_=TASKBAR_MIN, to=TASKBAR_MAX, orient="horizontal", variable=tb_var,
                     bg=BG, fg="white", highlightthickness=0, troughcolor="#1e1e1e", length=320)
    scale.pack(anchor="w")

    def on_taskbar(event=None):
        set_setting("taskbar_height", tb_var.get())
        apply_layout()

    scale.bind("<ButtonRelease-1>", on_taskbar)  # применяем при отпускании, а не на каждый пиксель
    scale.bind("<KeyRelease>", on_taskbar)

    # ---- Автозапуск
    a = make_tab("autostart", "Автозапуск")
    tk.Label(a, text="Эти приложения откроются при запуске GFENX OS:", bg=BG, fg=MUTED).pack(pady=(10, 5), anchor="w")
    auto_vars = {}

    def on_auto():
        set_setting("autostart", [n for n in program_names if auto_vars[n].get()])

    saved = get_autostart()
    for name in program_names:
        v = tk.BooleanVar(master=win, value=name in saved)
        auto_vars[name] = v
        tk.Checkbutton(a, text=name, variable=v, command=on_auto, bg=BG, fg="white",
                       selectcolor="#1e1e1e", activebackground=BG, activeforeground="white").pack(anchor="w")
    if not program_names:
        tk.Label(a, text="Список приложений недоступен.", bg=BG, fg=MUTED).pack(anchor="w")

    # ---- О системе
    ab = make_tab("about", "О системе")
    tk.Label(ab, text=f"GFENX OS {VERSION}", font=("Arial", 14, "bold"), bg=BG, fg="white").pack(pady=(12, 6))
    info = (
        f"Python {platform.python_version()}  •  Tk {tk.TkVersion}",
        f"Хост: {platform.system()} {platform.release()}",
        f"Pillow (обои): {'установлена' if find_spec('PIL') else 'не найдена'}",
        f"Конфиг: {CONFIG_FILE.name}",
        f"Версия ядра: GFENXOS Kernel V.1.0.12",
        f"Разрешение экрана: {win.winfo_screenwidth()}x{win.winfo_screenheight()}",
    )
    for line in info:
        tk.Label(ab, text=line, bg=BG, fg=MUTED).pack(anchor="w", pady=1)
    uptime = tk.Label(ab, bg=BG, fg=MUTED)
    uptime.pack(anchor="w", pady=1)

    def tick():
        if not uptime.winfo_exists():
            return
        s = int(time.time() - _START)
        uptime.config(text=f"Время работы: {s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}")
        uptime.after(1000, tick)

    tick()

    def refresh_vars():
        icon_var.set(get_setting("icon_size"))
        tb_var.set(get_taskbar_height())
        saved_now = get_autostart()
        for n, v in auto_vars.items():
            v.set(n in saved_now)
        show(current[0])

    def do_reset():
        if messagebox.askokcancel(
            "Сброс настроек",
            "Сбросить тему, обои, иконки, панель задач и автозапуск к значениям по умолчанию?",
            parent=win,
        ):
            reset_settings()
            apply_theme_func(DEFAULT_THEME)
            apply_layout()
            refresh_vars()

    section(ab, "Сброс:")
    _btn(ab, "Сбросить все настройки", do_reset, bg="#8b2b2b", width=26).pack(anchor="w")

    show("personal")