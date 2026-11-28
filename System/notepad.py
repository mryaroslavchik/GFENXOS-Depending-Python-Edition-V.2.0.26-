import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

BG = "#2d2d2d"
BAR_BG = "#252525"
EDIT_BG = "#1e1e1e"
EDIT_FG = "#e6e6e6"
SEL_BG = "#264f78"
BTN = "#444444"

FILETYPES = [("Текстовые файлы", "*.txt"), ("Все файлы", "*.*")]
ENCODINGS = (("utf-8-sig", "utf-8"), ("cp1251", "cp1251"), ("latin-1", "latin-1"))
DEFAULT_SIZE = 12
DEFAULT_NAME = "Без имени.txt"


def read_file(path):
    """Читает файл, сам определяет кодировку. Возвращает (текст, имя_кодировки)."""
    with open(path, "rb") as f:
        raw = f.read()
    if b"\x00" in raw[:4096]:
        raise ValueError("файл не похож на текстовый")
    for codec, label in ENCODINGS:
        try:
            data = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        return data.replace("\r\n", "\n").replace("\r", "\n"), label
    raise ValueError("не удалось определить кодировку")


def write_file(path, data, enc):
    """Пишет в исходной кодировке; если символы в неё не влезают — переходит на utf-8."""
    try:
        data.encode(enc)
    except UnicodeEncodeError:
        enc = "utf-8"
    with open(path, "w", encoding=enc) as f:
        f.write(data)
    return enc


# create_window передаётся из главного файла, чтобы не было циклического импорта
def open_notepad(create_window, filepath=None, filename=DEFAULT_NAME):
    if filepath and filename == DEFAULT_NAME:
        filename = os.path.basename(filepath)

    win = create_window(f"Блокнот - {filename}", 700, 500)
    if not win:
        return
    win.configure(bg=BG)

    state = {"path": filepath, "name": filename, "enc": "utf-8", "dirty": False}
    orig_close = win.protocol("WM_DELETE_WINDOW")  # штатное закрытие из create_window

    # ---- каркас: панель сверху, статус снизу, редактор посередине
    bar = tk.Frame(win, bg=BG)
    bar.pack(side="top", fill="x", padx=8, pady=(8, 4))

    status = tk.Frame(win, bg=BAR_BG)
    status.pack(side="bottom", fill="x")
    left = tk.Label(status, text="Готово", bg=BAR_BG, fg="#aaaaaa", anchor="w")
    left.pack(side="left", padx=8)
    right = tk.Label(status, bg=BAR_BG, fg="#aaaaaa", anchor="e")
    right.pack(side="right", padx=8)

    editor = tk.Frame(win, bg=EDIT_BG)
    editor.pack(side="top", fill="both", expand=True, padx=8, pady=(0, 8))
    editor.grid_rowconfigure(0, weight=1)
    editor.grid_columnconfigure(0, weight=1)

    font = tkfont.Font(win, family="Arial", size=DEFAULT_SIZE)
    text = tk.Text(
        editor, wrap=tk.WORD, font=font, undo=True, maxundo=-1, borderwidth=0, relief="flat",
        bg=EDIT_BG, fg=EDIT_FG, insertbackground="white", padx=6, pady=4,
        selectbackground=SEL_BG, selectforeground="white", inactiveselectbackground=SEL_BG,
    )
    vsb = tk.Scrollbar(editor, orient="vertical", command=text.yview)
    hsb = tk.Scrollbar(editor, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
    text.grid(row=0, column=0, sticky="nsew")
    vsb.grid(row=0, column=1, sticky="ns")
    hsb.grid(row=1, column=0, sticky="ew")
    hsb.grid_remove()  # горизонтальная прокрутка нужна только без переноса строк

    # ---- статус и заголовок
    flash_job = [None]

    def update_status(event=None):
        if not right.winfo_exists():
            return
        line, col = text.index("insert").split(".")
        n = text.count("1.0", "end-1c", "chars")
        if isinstance(n, (tuple, list)):
            n = n[0] if n else 0
        zoom_pct = round(font.cget("size") / DEFAULT_SIZE * 100)
        right.config(text=f"Стр {line}, Стлб {int(col) + 1}  |  Символов: {int(n or 0)}  |  "
                          f"{state['enc'].upper()}  |  {zoom_pct}%")

    def update_title():
        win.title(f"{'*' if state['dirty'] else ''}Блокнот - {state['name']}")

    def flash(msg, ms=2500):
        if flash_job[0]:
            win.after_cancel(flash_job[0])
        left.config(text=msg)

        def reset():
            if left.winfo_exists():
                left.config(text="Готово")
        flash_job[0] = win.after(ms, reset)

    def on_modified(event=None):
        if text.edit_modified():
            text.edit_modified(False)
            if not state["dirty"]:
                state["dirty"] = True
                update_title()
            update_status()

    # ---- файлы
    def load(path):
        try:
            content, enc = read_file(path)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть файл: {e}", parent=win)
            return False
        text.delete("1.0", tk.END)
        text.insert("1.0", content)
        text.edit_reset()           # очищаем историю отмены
        text.edit_modified(False)
        text.mark_set("insert", "1.0")
        text.see("1.0")
        state.update(path=path, name=os.path.basename(path), enc=enc, dirty=False)
        update_title()
        update_status()
        return True

    def save(force_dialog=False):
        path = state["path"]
        if force_dialog or not path:
            path = filedialog.asksaveasfilename(
                parent=win, defaultextension=".txt", initialfile=state["name"], filetypes=FILETYPES)
            if not path:
                return False
        try:
            # "end-1c" — без лишнего перевода строки, который Text добавляет сам
            enc = write_file(path, text.get("1.0", "end-1c"), state["enc"])
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось сохранить: {e}", parent=win)
            return False
        state.update(path=path, name=os.path.basename(path), enc=enc, dirty=False)
        update_title()
        update_status()
        flash("Файл сохранён")
        return True

    def confirm_discard():
        if not state["dirty"]:
            return True
        answer = messagebox.askyesnocancel(
            "Блокнот", f"Сохранить изменения в «{state['name']}»?", parent=win)
        if answer is None:
            return False
        return save() if answer else True

    def open_file():
        if not confirm_discard():
            return
        path = filedialog.askopenfilename(parent=win, filetypes=FILETYPES)
        if path:
            load(path)

    def force_close():
        if orig_close:
            win.tk.call(orig_close)
        else:
            win.destroy()

    def on_close():
        if confirm_discard():
            force_close()

    win.protocol("WM_DELETE_WINDOW", on_close)

    # ---- вид
    def toggle_wrap():
        if wrap_var.get():
            text.configure(wrap=tk.WORD)
            hsb.grid_remove()
        else:
            text.configure(wrap=tk.NONE)
            hsb.grid()

    def zoom(delta=0, reset=False):
        size = DEFAULT_SIZE if reset else max(6, min(48, font.cget("size") + delta))
        font.configure(size=size)
        update_status()

    def select_all():
        text.tag_add("sel", "1.0", "end-1c")

    # ---- поиск и замена
    find_state = {"win": None}
    find_var = tk.StringVar(master=win)
    repl_var = tk.StringVar(master=win)
    case_var = tk.BooleanVar(master=win, value=False)

    def find_next(backwards=False):
        pat = find_var.get()
        if not pat:
            return False
        nocase = not case_var.get()
        has_sel = bool(text.tag_ranges("sel"))
        if backwards:
            start = text.index("sel.first") if has_sel else text.index("insert")
            pos = text.search(pat, start, stopindex="1.0", backwards=True, nocase=nocase) \
                or text.search(pat, "end-1c", stopindex="1.0", backwards=True, nocase=nocase)
        else:
            start = text.index("sel.last") if has_sel else text.index("insert")
            pos = text.search(pat, start, stopindex="end", nocase=nocase) \
                or text.search(pat, "1.0", stopindex="end", nocase=nocase)
        if not pos:
            flash("Не найдено")
            return False
        end = f"{pos}+{len(pat)}c"
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", pos, end)
        text.mark_set("insert", pos if backwards else end)
        text.see(pos)
        update_status()
        return True

    def replace_one():
        pat, rep = find_var.get(), repl_var.get()
        if pat and text.tag_ranges("sel"):
            selected = text.get("sel.first", "sel.last")
            same = selected == pat if case_var.get() else selected.lower() == pat.lower()
            if same:
                a = text.index("sel.first")
                text.delete("sel.first", "sel.last")
                text.insert(a, rep)
                text.mark_set("insert", f"{a}+{len(rep)}c")
        find_next()

    def replace_all():
        pat, rep = find_var.get(), repl_var.get()
        if not pat:
            return
        nocase = not case_var.get()
        text.configure(autoseparators=False)
        text.edit_separator()
        count, idx = 0, "1.0"
        while True:
            pos = text.search(pat, idx, stopindex="end", nocase=nocase)
            if not pos:
                break
            text.delete(pos, f"{pos}+{len(pat)}c")
            text.insert(pos, rep)
            idx = f"{pos}+{len(rep)}c"
            count += 1
        text.edit_separator()  # вся замена откатывается одним Ctrl+Z
        text.configure(autoseparators=True)
        flash(f"Заменено: {count}")

    def open_find():
        fw = find_state["win"]
        if fw is not None and fw.winfo_exists():
            fw.lift()
            fw.focus_force()
            return
        fw = tk.Toplevel(win)
        find_state["win"] = fw
        fw.title("Найти и заменить")
        fw.configure(bg=BG)
        fw.transient(win)
        fw.resizable(False, False)
        fw.geometry(f"+{win.winfo_rootx() + 40}+{win.winfo_rooty() + 60}")
        fw.bind("<Escape>", lambda e: fw.destroy())

        if text.tag_ranges("sel"):
            selected = text.get("sel.first", "sel.last")
            if "\n" not in selected:
                find_var.set(selected)

        tk.Label(fw, text="Найти:", bg=BG, fg="white").grid(row=0, column=0, padx=8, pady=(10, 4), sticky="e")
        e1 = tk.Entry(fw, textvariable=find_var, width=28)
        e1.grid(row=0, column=1, columnspan=2, padx=(0, 8), pady=(10, 4))
        tk.Label(fw, text="Заменить:", bg=BG, fg="white").grid(row=1, column=0, padx=8, pady=4, sticky="e")
        e2 = tk.Entry(fw, textvariable=repl_var, width=28)
        e2.grid(row=1, column=1, columnspan=2, padx=(0, 8), pady=4)
        tk.Checkbutton(fw, text="Учитывать регистр", variable=case_var, bg=BG, fg="white",
                       selectcolor=EDIT_BG, activebackground=BG, activeforeground="white"
                       ).grid(row=2, column=1, columnspan=2, sticky="w")

        def fbtn(label, cmd, r, c):
            tk.Button(fw, text=label, command=cmd, bg=BTN, fg="white", relief="flat", width=13
                      ).grid(row=r, column=c, padx=4, pady=3)

        fbtn("Найти далее", find_next, 3, 1)
        fbtn("Найти назад", lambda: find_next(backwards=True), 3, 2)
        fbtn("Заменить", replace_one, 4, 1)
        fbtn("Заменить все", replace_all, 4, 2)
        tk.Frame(fw, bg=BG, height=6).grid(row=5, column=0)

        e1.bind("<Return>", lambda e: find_next())
        e2.bind("<Return>", lambda e: replace_one())
        e1.focus_set()
        e1.select_range(0, "end")

    # ---- горячие клавиши (работают и на русской раскладке)
    clipboard_events = {"c": "<<Copy>>", "v": "<<Paste>>", "x": "<<Cut>>", "z": "<<Undo>>", "y": "<<Redo>>"}

    def on_ctrl(event):
        if event.state & 0x20000:  # Ctrl+Alt (AltGr) — это ввод символа, а не команда
            return None
        if sys.platform == "win32" and 65 <= event.keycode <= 90:
            key = chr(event.keycode).lower()  # физическая клавиша, не зависит от раскладки
        else:
            key = event.keysym.lower()
        shift = bool(event.state & 0x1)

        if key == "s":
            save(force_dialog=shift)
        elif key == "o":
            open_file()
        elif key in ("f", "h"):
            open_find()
        elif key == "a":
            select_all()
        elif key in ("plus", "equal", "kp_add"):
            zoom(2)
        elif key in ("minus", "kp_subtract"):
            zoom(-2)
        elif key == "0":
            zoom(reset=True)
        elif key in clipboard_events:
            if event.keysym.lower() == key:
                return None  # латинская раскладка — Tk справится сам
            name = "<<Redo>>" if (key == "z" and shift) else clipboard_events[key]
            text.event_generate(name)
        else:
            return None
        return "break"

    def on_wheel(event):
        zoom(2 if event.delta > 0 else -2)
        return "break"

    menu = tk.Menu(text, tearoff=0, bg=BG, fg="white", activebackground=BTN, activeforeground="white")
    menu.add_command(label="Вырезать", command=lambda: text.event_generate("<<Cut>>"))
    menu.add_command(label="Копировать", command=lambda: text.event_generate("<<Copy>>"))
    menu.add_command(label="Вставить", command=lambda: text.event_generate("<<Paste>>"))
    menu.add_separator()
    menu.add_command(label="Выделить всё", command=select_all)

    def show_menu(event):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    text.bind("<<Modified>>", on_modified)
    text.bind("<KeyRelease>", update_status)
    text.bind("<ButtonRelease-1>", update_status)
    text.bind("<Control-KeyPress>", on_ctrl)
    text.bind("<Control-MouseWheel>", on_wheel)
    text.bind("<Button-3>", show_menu)

    # ---- панель инструментов
    wrap_var = tk.BooleanVar(master=win, value=True)

    def tool(label, cmd, bg=BTN, side="left"):
        tk.Button(bar, text=label, command=cmd, bg=bg, fg="white", relief="flat",
                  activebackground=bg, activeforeground="white", padx=8
                  ).pack(side=side, padx=(0, 4) if side == "left" else (4, 0))

    tool("💾 Сохранить", save, bg="#4CAF50")
    tool("📂 Открыть", open_file)
    tool("🔍 Найти", open_find)
    tk.Checkbutton(bar, text="Перенос строк", variable=wrap_var, command=toggle_wrap, bg=BG, fg="white",
                   selectcolor=EDIT_BG, activebackground=BG, activeforeground="white").pack(side="left", padx=8)
    tool("A+", lambda: zoom(2), side="right")
    tool("A−", lambda: zoom(-2), side="right")

    # ---- загрузка файла, если передан
    if filepath and os.path.exists(filepath):
        if not load(filepath):
            force_close()  # не открываем редактор, чтобы не перезаписать файл сообщением об ошибке
            return
    update_title()
    update_status()
    text.focus_set()