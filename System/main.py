import importlib
import sys
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, simpledialog

VERSION = "2.0.26"

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Лёгкие модули, нужные сразу. Остальные приложения грузятся лениво (см. lazy()).
from System import explorer, settings, errors, notepad

root = tk.Tk()
root.title("GFENX OS - Desktop")
root.attributes("-fullscreen", True)

SCREEN_W = root.winfo_screenwidth()
SCREEN_H = root.winfo_screenheight()

open_windows = {}
taskbar_buttons = {}
icon_buttons = []
wallpaper_label = None
start_menu = None

errors.taskbar_buttons = taskbar_buttons
errors.open_windows = open_windows

# ---------------------------------------------------------------- окна


def create_window(title, width, height):
    existing = open_windows.get(title)
    if existing is not None and existing.winfo_exists():
        bring_to_front(existing)
        return None

    win = tk.Toplevel(root)
    win.withdraw()  # прячем, пока настраиваем, чтобы не мигало
    win.title(title)
    x = (SCREEN_W - width) // 2
    y = (SCREEN_H - height) // 2
    win.geometry(f"{width}x{height}+{x}+{y}")

    btn = tk.Button(taskbar, text=title, bg="#444444", fg="white", relief="flat",
                    command=lambda w=win: bring_to_front(w))
    btn.pack(side="left", padx=2, pady=2)
    taskbar_buttons[title] = btn
    open_windows[title] = win

    def on_close():
        open_windows.pop(title, None)
        b = taskbar_buttons.pop(title, None)
        if b is not None:
            b.destroy()
        if win.winfo_exists():
            win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)
    win.deiconify()
    return win


def bring_to_front(window):
    if not window.winfo_exists():
        return
    window.deiconify()
    window.lift()
    window.focus_force()


def minimize_all_windows():
    for win in open_windows.values():
        if win.winfo_exists():
            win.iconify()


def shutdown():
    if messagebox.askokcancel("Выключение", "Вы действительно хотите выключить ваш ПК?"):
        root.destroy()


# ---------------------------------------------------------------- обои


def open_wallpaper_wrapper(filepath, silent=False):
    global wallpaper_label
    if not HAS_PIL:
        if not silent:
            messagebox.showerror("Ошибка", "Для установки обоев требуется библиотека Pillow (PIL).")
        return
    try:
        with Image.open(filepath) as img:
            img.draft("RGB", (SCREEN_W, SCREEN_H))  # быстрый декод больших JPEG
            img = img.convert("RGB").resize((SCREEN_W, SCREEN_H), Image.Resampling.BICUBIC)
        photo = ImageTk.PhotoImage(img)
        if wallpaper_label is None or not wallpaper_label.winfo_exists():
            wallpaper_label = tk.Label(root, borderwidth=0, highlightthickness=0)
            wallpaper_label.place(x=0, y=0, relwidth=1, relheight=1)
            wallpaper_label.lower()
        wallpaper_label.configure(image=photo)
        wallpaper_label.image = photo  # держим ссылку, иначе GC удалит картинку
        settings.save_wallpaper(str(filepath))
        if not silent:
            messagebox.showinfo("GFENX OS", "Обои успешно изменены!")
    except Exception as e:
        if not silent:
            messagebox.showerror("Ошибка", f"Не удалось установить обои: {e}")


# ---------------------------------------------------------------- обёртки приложений


def lazy(module, func, *args):
    """Импортирует модуль только при первом запуске приложения."""
    def runner():
        getattr(importlib.import_module(module), func)(*args)
    return runner


def open_explorer_wrapper():
    explorer.open_explorer(create_window, open_wallpaper_wrapper, notepad.open_notepad)


def open_notepad_wrapper(filepath=None, filename="Без имени.txt"):
    notepad.open_notepad(create_window, filepath, filename)


def open_crash_sim_wrapper():
    errors.open_crash_sim(create_window)


def open_settings_wrapper():
    settings.open_settings(create_window, open_explorer_wrapper, apply_global_theme,
                           apply_all_settings, list(PROGRAMS))


# Единый список приложений: из него строятся иконки, меню «Пуск» и список автозапуска.
APPS = [
    ("Симулятор ошибок", "💻\nСимулятор\nошибок", open_crash_sim_wrapper),
    ("Yarden",           "🛠️\nYarden",            lazy("System.yarden", "open_yarden", create_window)),
    ("Мини-Игра",        "🎮\nМини-Игра",         lazy("Apps.game", "open_game", create_window)),
    ("Блокнот",          "📝\nБлокнот",           open_notepad_wrapper),
    ("Проводник",        "📁\nПроводник",         open_explorer_wrapper),
    ("Терминал",         "📟\nТерминал",          lazy("System.terminal", "open_terminal", create_window, open_crash_sim_wrapper)),
    ("Калькулятор",      "🧮\nКалькулятор",       lazy("Apps.calculator", "open_calculator", create_window)),
    ("Настройки",        "⚙️\nНастройки",         open_settings_wrapper),
    ("Браузер",          "🌐\nБраузер",           lazy("Apps.browser", "open_browser", create_window)),
    ("Диспетчер задач",  "📊\nДиспетчер\nзадач",  lazy("System.task_manager", "open_task_manager", create_window, open_windows, taskbar_buttons)),
    ("База данных",      "🗄️\nБаза данных",       lazy("Apps.database", "open_database", create_window)),
    ("Yardenofy",        "🎵\nYardenofy",         lazy("Apps.yardenofy", "open_yardenofy", create_window)),
]
PROGRAMS = {name: cmd for name, _, cmd in APPS}

# ---------------------------------------------------------------- применение настроек

DEFAULT_START_BG = "#333333"


def apply_global_theme(theme_name):
    color = settings.get_bg_color(theme_name)
    bar = settings.get_taskbar_color(theme_name)
    root.configure(bg=color)
    welcome_label.configure(bg=color)
    for w in (taskbar, datetime_frame, date_label, time_label):
        w.configure(bg=bar)
    accent = settings.get_setting("accent") or DEFAULT_START_BG
    start_button.configure(bg=accent, activebackground=accent)
    if wallpaper_label is not None and wallpaper_label.winfo_exists():
        wallpaper_label.configure(bg=color)


def build_icons():
    """Пересоздаёт иконки рабочего стола под выбранный размер."""
    for b in icon_buttons:
        b.destroy()
    icon_buttons.clear()

    p = settings.get_icon_preset()
    style = {"font": ("Arial", p["font"]), "bg": "#333333", "fg": "white",
             "width": p["width"], "height": 3}
    # не больше 6 в колонке и не выше панели задач
    rows = max(1, min(6, (SCREEN_H - settings.get_taskbar_height() - 60) // p["step_y"]))
    for i, (_, text, command) in enumerate(APPS):
        col, row = divmod(i, rows)
        b = tk.Button(root, text=text, command=command, **style)
        b.place(x=30 + p["step_x"] * col, y=30 + p["step_y"] * row)
        icon_buttons.append(b)


def apply_all_settings():
    """Полное применение: тема, акцент, панель задач, иконки, обои."""
    global wallpaper_label
    apply_global_theme(settings.load_theme())
    taskbar.configure(height=settings.get_taskbar_height())
    build_icons()
    if settings.load_wallpaper() is None and wallpaper_label is not None:
        if wallpaper_label.winfo_exists():
            wallpaper_label.destroy()
        wallpaper_label = None


def run_autostart():
    names = [n for n in settings.get_autostart() if n in PROGRAMS]
    for i, name in enumerate(names):
        root.after(300 * i, PROGRAMS[name])  # с небольшим интервалом, чтобы окна не грузились разом


# ---------------------------------------------------------------- меню «Пуск»


def close_start_menu(event=None):
    global start_menu
    if start_menu is not None and start_menu.winfo_exists():
        if event is None or (
            event.widget != start_menu and not str(event.widget).startswith(str(start_menu))
        ):
            start_menu.destroy()
            start_menu = None


def toggle_start_menu(event=None):
    global start_menu
    if start_menu is not None and start_menu.winfo_exists():
        start_menu.destroy()
        start_menu = None
        return

    start_menu = tk.Toplevel(root)
    start_menu.title("Пуск")
    menu_h = 500
    menu_y = max(10, SCREEN_H - taskbar.winfo_reqheight() - menu_h - 10)
    start_menu.geometry(f"400x{menu_h}+10+{menu_y}")
    start_menu.attributes("-topmost", True)
    start_menu.configure(bg="#2d2d2d")
    start_menu.bind("<Escape>", lambda e: close_start_menu())

    placeholder = "Поиск программ..."
    search_entry = tk.Entry(start_menu, font=("Arial", 12))
    search_entry.pack(padx=10, pady=10, fill="x")
    search_entry.insert(0, placeholder)
    search_entry.focus_set()

    listbox = tk.Listbox(start_menu, font=("Arial", 12), bg="#1e1e1e", fg="white",
                         selectbackground=settings.get_setting("accent") or "#444444")
    listbox.pack(padx=10, pady=5, fill="both", expand=True)
    listbox.insert(tk.END, *PROGRAMS)

    def run_program(event=None):
        selection = listbox.curselection()
        if selection:
            prog_name = listbox.get(selection[0])
            close_start_menu()
            PROGRAMS[prog_name]()

    def on_focus_in(event):
        if search_entry.get() == placeholder:
            search_entry.delete(0, tk.END)

    last_query = [None]

    def filter_list(event):
        if event.keysym in ("Return", "Escape"):
            return
        query = search_entry.get().strip().lower()
        if query == placeholder.lower():
            query = ""
        if query == last_query[0]:  # ничего не изменилось — не перерисовываем список
            return
        last_query[0] = query
        listbox.delete(0, tk.END)
        listbox.insert(tk.END, *[p for p in PROGRAMS if not query or query in p.lower()])

    def search_enter(event):
        if listbox.size() > 0:
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(0)
            run_program()

    listbox.bind("<Double-Button-1>", run_program)
    search_entry.bind("<Return>", search_enter)
    search_entry.bind("<KeyRelease>", filter_list)
    search_entry.bind("<FocusIn>", on_focus_in)


# ---------------------------------------------------------------- контекстное меню


def create_desktop_file(ext):
    name = simpledialog.askstring("Создать файл", "Введите имя файла:", parent=root)
    if name:
        if not name.endswith(ext):
            name += ext
        path = BASE_DIR / name
        try:
            path.write_text("", encoding="utf-8")
            notepad.open_notepad(create_window, str(path), name)
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))


def create_desktop_folder():
    name = simpledialog.askstring("Создать папку", "Введите имя папки:", parent=root)
    if name:
        try:
            (BASE_DIR / name).mkdir(parents=True, exist_ok=True)
            messagebox.showinfo("Готово", f"Папка '{name}' создана в корне системы.")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))


# Меню строится один раз, а не заново при каждом правом клике
context_menu = tk.Menu(root, tearoff=0, bg="#2d2d2d", fg="white",
                       activebackground="#444444", activeforeground="white")
context_menu.add_command(label="📄 Создать текстовый файл", command=lambda: create_desktop_file(".txt"))
context_menu.add_command(label="📁 Создать папку", command=create_desktop_folder)
context_menu.add_separator()
context_menu.add_command(label="🖼️ Сменить обои...", command=open_explorer_wrapper)
context_menu.add_command(label="🔄 Обновить", command=root.update_idletasks)
context_menu.add_separator()
context_menu.add_command(label="⚙️ Настройки", command=open_settings_wrapper)


def show_context_menu(event):
    close_start_menu()
    try:
        context_menu.tk_popup(event.x_root, event.y_root)
    finally:
        context_menu.grab_release()


root.bind("<Button-3>", show_context_menu)
root.bind("<Button-1>", close_start_menu)

# ---------------------------------------------------------------- интерфейс

welcome_label = tk.Label(root, text="GFENX OS", font=("Arial", 40, "bold"), bg="#1e1e1e", fg="#555555")
welcome_label.place(relx=0.5, rely=0.4, anchor="center")

taskbar = tk.Frame(root, bg="#000000", height=settings.get_taskbar_height())
taskbar.pack_propagate(False)  # иначе высота игнорируется и панель подгоняется под кнопки
taskbar.pack(side="bottom", fill="x")

start_button = tk.Button(taskbar, text="Пуск", bg=DEFAULT_START_BG, fg="white", relief="flat",
                         width=8, height=2, command=toggle_start_menu)
start_button.pack(side="left", padx=10, pady=10)

tk.Button(taskbar, text="🗕", font=("Arial", 16), bg="#333333", fg="white", relief="flat",
          width=3, command=minimize_all_windows).pack(side="left", padx=5, pady=10)

tk.Button(taskbar, text="⏻", font=("Arial", 18, "bold"), bg="#e81123", fg="white", relief="flat",
          width=3, command=shutdown).pack(side="right", padx=10, pady=10)

datetime_frame = tk.Frame(taskbar, bg="#000000")
datetime_frame.pack(side="right", padx=15)

date_label = tk.Label(datetime_frame, text="", bg="#000000", fg="#aaaaaa", font=("Arial", 12))
date_label.pack(anchor="e")

time_label = tk.Label(datetime_frame, text="", bg="#000000", fg="white", font=("Arial", 16, "bold"))
time_label.pack(anchor="e")

_last_date = [None]


def update_datetime():
    now = time.time()
    lt = time.localtime(now)
    time_label.config(text=time.strftime("%H:%M:%S", lt))
    date = time.strftime("%d.%m.%Y", lt)
    if date != _last_date[0]:  # дата меняется раз в сутки — не трогаем виджет каждую секунду
        _last_date[0] = date
        date_label.config(text=date)
    # следующий тик ровно на границе секунды — часы не «плывут»
    root.after(1000 - int(now * 1000) % 1000, update_datetime)


apply_all_settings()  # тема, акцент, высота панели, иконки
update_datetime()

# Обои подгружаем после показа окна, чтобы запуск не тормозил
_saved_wallpaper = settings.load_wallpaper()
if _saved_wallpaper and Path(_saved_wallpaper).exists():
    root.after(50, lambda: open_wallpaper_wrapper(_saved_wallpaper, silent=True))

root.after(500, run_autostart)
root.mainloop()