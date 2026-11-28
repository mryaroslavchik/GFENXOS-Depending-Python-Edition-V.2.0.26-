import inspect
import tkinter as tk
from tkinter import messagebox, ttk

BG = "#1e1e1e"


# ---------------------------------------------------------------- вспомогательные функции

def _exists(widget) -> bool:
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


def _to_int(value, default=0) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def _norm(value) -> str:
    """Состояние/тип могут быть строкой или Enum ('ProcessState.RUNNING') — приводим к 'RUNNING'."""
    if value is None:
        return ""
    name = getattr(value, "name", None)
    text = name if isinstance(name, str) else str(value)
    return text.rsplit(".", 1)[-1]


def _get_proc_attr(pcb, *names, default=None):
    for name in names:
        if isinstance(pcb, dict) and name in pcb:
            return pcb[name]
        if hasattr(pcb, name):
            return getattr(pcb, name)
    return default


def _state(pcb) -> str:
    return _norm(_get_proc_attr(pcb, "state", default="READY")).upper()


def _kind(pcb) -> str:
    return _norm(_get_proc_attr(pcb, "kind", default="app")).lower()


def _extract_processes(proc_mgr) -> list:
    """Все процессы, включая завершённые (иначе «Показать завершённые» не работает)."""
    if proc_mgr is None:
        return []
    raw = getattr(proc_mgr, "processes", None)
    if isinstance(raw, dict) and raw:
        return list(raw.values())
    if isinstance(raw, (list, tuple)) and raw:
        return list(raw)
    for name in ("list_all", "list_processes", "list_active"):
        fn = getattr(proc_mgr, name, None)
        if callable(fn):
            try:
                items = list(fn())
            except Exception:
                continue
            if items:
                return items
    return []


def _params(fn):
    try:
        return inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return None


def _positional_count(params) -> int:
    kinds = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    return len([p for p in params.values() if p.kind in kinds])


def _call_kill(proc_mgr, pid, pcb, force_system):
    """Вызывает kill с подходящей сигнатурой (по inspect, а не слепым перебором TypeError)."""
    kill = getattr(proc_mgr, "kill", None)
    if callable(kill):
        params = _params(kill)
        if params is None:
            try:
                return kill(pid, force_system=force_system)
            except TypeError:
                return kill(pid)
        has_kw = "force_system" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        if has_kw:
            return kill(pid, force_system=force_system)
        if _positional_count(params) >= 2:
            return kill(pid, force_system)
        return kill(pid)
    if isinstance(pcb, dict):
        pcb["state"] = "TERMINATED"
        return True, "Завершён"
    if hasattr(pcb, "state"):
        setattr(pcb, "state", "TERMINATED")
        return True, "Завершён"
    return False, "Метод kill недоступен"


def _call_set_state(proc_mgr, pid, pcb, new_state):
    fn = getattr(proc_mgr, "set_state", None)
    if callable(fn):
        params = _params(fn)
        if params is not None and _positional_count(params) < 2:
            return fn(pid)
        return fn(pid, new_state)
    fn = getattr(proc_mgr, "suspend" if new_state == "SUSPENDED" else "resume", None)
    if callable(fn):
        return fn(pid)
    if isinstance(pcb, dict):
        pcb["state"] = new_state
        return True
    if hasattr(pcb, "state"):
        current = getattr(pcb, "state")
        if hasattr(type(current), "__members__") and new_state in type(current).__members__:
            new_state = type(current)[new_state]
        setattr(pcb, "state", new_state)
        return True
    return False


def _interpret_kill(result):
    """Возвращает (ok, сообщение); ok=None — kill ничего не вернул, проверим по факту."""
    if isinstance(result, tuple) and len(result) >= 2:
        return bool(result[0]), str(result[1])
    if isinstance(result, tuple) and len(result) == 1:
        return bool(result[0]), ""
    if result is None:
        return None, ""
    return bool(result), "Операция отклонена"


# ---------------------------------------------------------------- окно

def open_task_manager(
    create_window,
    proc_mgr,
    open_windows_dict=None,
    taskbar_buttons_dict=None,
    open_crash_sim_func=None,
):
    # Старый вызов: open_task_manager(create_window, open_windows, taskbar_buttons)
    if isinstance(proc_mgr, dict):
        windows, buttons, proc_mgr = proc_mgr, open_windows_dict, None
    else:
        windows, buttons = open_windows_dict, taskbar_buttons_dict
    kernel_mode = proc_mgr is not None

    title_name = "Диспетчер задач GFENXOS"
    win = create_window(title_name, 780, 540)
    if not win:
        return
    win.configure(bg=BG)

    alive = {"flag": True}
    auto_refresh_var = tk.BooleanVar(master=win, value=True)
    show_terminated_var = tk.BooleanVar(master=win, value=False)
    filter_var = tk.StringVar(master=win, value="")
    iid_to_title = {}                     # для режима окон
    sort = {"col": None, "rev": False}

    def safe(fn):
        """Ошибка в команде показывается окном, а не пропадает молча в консоли."""
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as e:
                messagebox.showerror("Ошибка", f"{type(e).__name__}: {e}", parent=win)
        return wrapper

    # --- Шапка ---
    header = tk.Frame(win, bg=BG)
    header.pack(fill="x", padx=10, pady=(10, 2))
    tk.Label(header, text="Диспетчер задач GFENXOS", bg=BG, fg="white",
             font=("Arial", 14, "bold")).pack(side="left")

    cb_style = dict(bg=BG, fg="#cccccc", selectcolor="#2d2d2d", activebackground=BG,
                    activeforeground="white", font=("Arial", 9), highlightthickness=0)
    tk.Checkbutton(header, text="Автообновление", variable=auto_refresh_var, **cb_style
                   ).pack(side="right", padx=(6, 0))
    if kernel_mode:
        tk.Checkbutton(header, text="Показать завершённые", variable=show_terminated_var,
                       command=lambda: refresh_list(), **cb_style).pack(side="right", padx=6)

    summary_label = tk.Label(win, text="", bg=BG, fg="#aaaaaa", font=("Consolas", 10))
    summary_label.pack(pady=(2, 6))

    # --- Фильтр ---
    filter_frame = tk.Frame(win, bg=BG)
    filter_frame.pack(fill="x", padx=10, pady=(0, 6))
    tk.Label(filter_frame, text="Фильтр (имя / PID / статус):", bg=BG, fg="#bbbbbb",
             font=("Arial", 9)).pack(side="left")
    filter_entry = tk.Entry(filter_frame, textvariable=filter_var, bg="#2d2d2d", fg="white",
                            insertbackground="white", relief="flat", font=("Consolas", 10))
    filter_entry.pack(side="left", fill="x", expand=True, padx=8, ipady=2)
    tk.Button(filter_frame, text="✖", bg="#333333", fg="white", relief="flat", width=3,
              command=lambda: filter_var.set("")).pack(side="right")

    # --- Нижняя панель (пакуем до таблицы, чтобы кнопки не обрезались) ---
    btn_frame = tk.Frame(win, bg=BG)
    btn_frame.pack(side="bottom", fill="x", pady=10, padx=10)

    # --- Таблица ---
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Gfenx.Treeview", background="#252526", foreground="#e2e8f0",
                    fieldbackground="#252526", rowheight=24, font=("Consolas", 10))
    style.configure("Gfenx.Treeview.Heading", background="#333333", foreground="white",
                    font=("Consolas", 10, "bold"))
    style.map("Gfenx.Treeview", background=[("selected", "#3a3d41")],
              foreground=[("selected", "white")])

    columns = ("pid", "ppid", "name", "kind", "state", "mem", "ticks")
    numeric = {"pid", "ppid", "mem", "ticks"}
    headers = {
        "pid": ("PID" if kernel_mode else "№", 58, "center"),
        "ppid": ("PPID", 58, "center"),
        "name": ("Процесс" if kernel_mode else "Окно", 230, "w"),
        "kind": ("Тип", 90, "center"),
        "state": ("Состояние", 115, "center"),
        "mem": ("Память", 85, "e"),
        "ticks": ("Тики", 75, "e"),
    }

    tree_frame = tk.Frame(win, bg=BG)
    tree_frame.pack(side="top", fill="both", expand=True, padx=10, pady=4)
    tree = ttk.Treeview(tree_frame, columns=columns, show="headings",
                        selectmode="browse", style="Gfenx.Treeview")
    vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.pack(side="left", fill="both", expand=True)
    vsb.pack(side="right", fill="y")

    def update_headings():
        for col, (text, width, anchor) in headers.items():
            arrow = (" ▼" if sort["rev"] else " ▲") if sort["col"] == col else ""
            tree.heading(col, text=text + arrow, command=lambda c=col: set_sort(c))

    for col, (text, width, anchor) in headers.items():
        tree.column(col, width=width, anchor=anchor)
    update_headings()

    def set_sort(col):
        if sort["col"] == col:
            sort["rev"] = not sort["rev"]
        else:
            sort["col"], sort["rev"] = col, False
        update_headings()
        refresh_list()

    # ---------------------------------------------------------------- выбор строки

    def _selected_iid():
        sel = tree.selection()
        return sel[0] if sel else None

    def _selected_pid():
        iid = _selected_iid()
        if iid is None:
            return None
        values = tree.item(iid, "values")
        if not values:
            return None
        try:
            return int(values[0])
        except (ValueError, TypeError):
            return None

    def _find_pcb(pid):
        procs_map = getattr(proc_mgr, "processes", None)
        if isinstance(procs_map, dict):
            if pid in procs_map:
                return procs_map[pid]
            if str(pid) in procs_map:
                return procs_map[str(pid)]
        for item in _extract_processes(proc_mgr):
            if str(_get_proc_attr(item, "pid")) == str(pid):
                return item
        return None

    def _cleanup_window_entry(window_title):
        if not window_title:
            return
        if isinstance(windows, dict):
            w = windows.pop(window_title, None)
            if w is not None and _exists(w):
                try:
                    w.destroy()
                except Exception:
                    pass
        if isinstance(buttons, dict):
            b = buttons.pop(window_title, None)
            if b is not None and _exists(b):
                try:
                    b.destroy()
                except Exception:
                    pass

    def _close_window(window_title):
        """Закрывает окно штатным способом (с кнопкой на панели задач)."""
        w = (windows or {}).get(window_title)
        if w is None or not _exists(w):
            _cleanup_window_entry(window_title)
            return
        cmd = w.protocol("WM_DELETE_WINDOW")
        if cmd:
            w.tk.call(cmd)
        else:
            _cleanup_window_entry(window_title)

    # ---------------------------------------------------------------- построение строк

    def kernel_rows(query, include_terminated):
        all_procs = _extract_processes(proc_mgr)
        active = [p for p in all_procs if _state(p) != "TERMINATED"]
        total_mem = sum(_to_int(_get_proc_attr(p, "memory_mb", "mem_mb")) for p in active)
        total_ticks = sum(_to_int(_get_proc_attr(p, "cpu_ticks", "ticks")) for p in active)
        suspended = sum(1 for p in active if _state(p) == "SUSPENDED")
        summary = (f"Ядро | Активных: {len(active)} | Пауза: {suspended} | "
                   f"Память: {total_mem} MB | Тиков CPU: {total_ticks}")

        rows, seen = [], set()
        for idx, pcb in enumerate(all_procs if include_terminated else active):
            pid = _get_proc_attr(pcb, "pid", default=idx + 1)
            ppid = _get_proc_attr(pcb, "ppid", default=0)
            name = str(_get_proc_attr(pcb, "name", default="unknown"))
            kind, state = _kind(pcb), _state(pcb)
            mem = _to_int(_get_proc_attr(pcb, "memory_mb", "mem_mb"))
            ticks = _to_int(_get_proc_attr(pcb, "cpu_ticks", "ticks"))

            if query and query not in f"{pid} {ppid} {name} {kind} {state}".lower():
                continue
            iid = f"p{pid}"
            if iid in seen:
                iid = f"p{pid}_{idx}"
            seen.add(iid)
            values = (pid, ppid, name, kind, state, f"{mem} MB", ticks)
            keys = (_to_int(pid), _to_int(ppid), name.lower(), kind, state, mem, ticks)
            rows.append((iid, values, keys))
        return rows, summary

    def window_rows(query):
        iid_to_title.clear()
        items = list((windows or {}).items())
        rows, minimized = [], 0
        for idx, (w_title, w_obj) in enumerate(items, start=1):
            exists = w_obj is not None and _exists(w_obj)
            state = "CLOSED"
            if exists:
                try:
                    state = "MINIMIZED" if w_obj.state() == "iconic" else "RUNNING"
                except tk.TclError:
                    state = "RUNNING"
            if state == "MINIMIZED":
                minimized += 1
            title = str(w_title)
            if query and query not in f"{idx} {title} window {state}".lower():
                continue
            iid = f"w{id(w_obj)}" if exists else f"wc{idx}"
            iid_to_title[iid] = w_title
            values = (idx, "—", title, "window", state, "—", "—")
            keys = (idx, 0, title.lower(), "window", state, 0, 0)
            rows.append((iid, values, keys))
        summary = f"Режим окон (ядро не подключено) | Открыто: {len(items)} | Свёрнуто: {minimized}"
        return rows, summary

    def sync_tree(rows):
        """Обновляет таблицу на месте: выделение и прокрутка не сбрасываются."""
        wanted = {iid for iid, _ in rows}
        for iid in tree.get_children():
            if iid not in wanted:
                tree.delete(iid)
        for index, (iid, values) in enumerate(rows):
            if tree.exists(iid):
                shown = tuple(str(v) for v in tree.item(iid, "values"))
                if shown != tuple(str(v) for v in values):
                    tree.item(iid, values=values)
                if tree.index(iid) != index:
                    tree.move(iid, "", index)
            else:
                tree.insert("", index, iid=iid, values=values)

    def refresh_list():
        if not alive["flag"] or not _exists(win) or not _exists(tree):
            return
        query = filter_var.get().strip().lower()
        try:
            if kernel_mode:
                rows, summary = kernel_rows(query, bool(show_terminated_var.get()))
            else:
                rows, summary = window_rows(query)
        except Exception as e:
            summary_label.config(text=f"Ошибка обновления: {type(e).__name__}: {e}")
            return
        summary_label.config(text=summary)
        if sort["col"]:
            idx = columns.index(sort["col"])
            rows.sort(key=lambda r: r[2][idx], reverse=sort["rev"])
        sync_tree([(iid, values) for iid, values, _ in rows])

    # ---------------------------------------------------------------- действия

    @safe
    def show_details(event=None):
        if not kernel_mode:
            title = iid_to_title.get(_selected_iid())
            w = (windows or {}).get(title)
            if title is None or w is None or not _exists(w):
                messagebox.showinfo("Инфо", "Выберите окно в списке.", parent=win)
                return
            messagebox.showinfo(
                "Свойства окна",
                f"Название:   {title}\nСостояние:  {w.state()}\nГеометрия:  {w.geometry()}",
                parent=win)
            return

        pid = _selected_pid()
        if pid is None:
            messagebox.showinfo("Инфо", "Выберите процесс в списке.", parent=win)
            return
        pcb = _find_pcb(pid)
        if pcb is None:
            messagebox.showinfo("Инфо", f"Запись для PID {pid} не найдена.", parent=win)
            return
        messagebox.showinfo(
            "Свойства процесса",
            f"PID:          {_get_proc_attr(pcb, 'pid', default=pid)}\n"
            f"PPID:         {_get_proc_attr(pcb, 'ppid', default=0)}\n"
            f"Имя:          {_get_proc_attr(pcb, 'name', default='unknown')}\n"
            f"Тип:          {_kind(pcb)}\n"
            f"Состояние:    {_state(pcb)}\n"
            f"Память:       {_get_proc_attr(pcb, 'memory_mb', 'mem_mb', default=0)} MB\n"
            f"Тики CPU:     {_get_proc_attr(pcb, 'cpu_ticks', 'ticks', default=0)}\n"
            f"Окно:         {_get_proc_attr(pcb, 'window_title', default='—')}",
            parent=win)

    @safe
    def kill_selected(force_system=False):
        if not kernel_mode:
            title = iid_to_title.get(_selected_iid())
            if title is None:
                messagebox.showinfo("Инфо", "Выберите окно в списке.", parent=win)
                return
            _close_window(title)
            win.after(50, refresh_list)
            return

        pid = _selected_pid()
        if pid is None:
            messagebox.showinfo("Инфо", "Выберите процесс в списке.", parent=win)
            return
        pcb = _find_pcb(pid)
        if pcb is None or _state(pcb) == "TERMINATED":
            refresh_list()
            return

        name = _get_proc_attr(pcb, "name", default="process")
        kind = _kind(pcb)
        win_title = _get_proc_attr(pcb, "window_title", default=None)

        if kind == "system" and not force_system:
            if not messagebox.askyesno(
                "Системный процесс",
                f"Процесс '{name}' (PID {pid}) критичен для ОС.\n\n"
                "Принудительно завершить его? Это может вызвать сбой системы!",
                parent=win,
            ):
                return
            force_system = True

        ok, msg = _interpret_kill(_call_kill(proc_mgr, pid, pcb, force_system))
        if ok is None:  # kill ничего не вернул — проверяем по факту
            after = _find_pcb(pid)
            ok = after is None or _state(after) == "TERMINATED"
            msg = msg or "Процесс не завершился"
        if not ok:
            messagebox.showwarning("Отказ", msg or "Операция отклонена", parent=win)
            return

        if win_title:
            _cleanup_window_entry(win_title)
        refresh_list()

        if kind == "system" and force_system and callable(open_crash_sim_func):
            _cleanup_window_entry(title_name)
            open_crash_sim_func()

    @safe
    def toggle_suspend():
        if not kernel_mode:
            title = iid_to_title.get(_selected_iid())
            w = (windows or {}).get(title)
            if w is None or not _exists(w):
                messagebox.showinfo("Инфо", "Выберите окно в списке.", parent=win)
                return
            if w.state() == "iconic":
                w.deiconify()
                w.lift()
            else:
                w.iconify()
            refresh_list()
            return

        pid = _selected_pid()
        if pid is None:
            messagebox.showinfo("Инфо", "Выберите процесс в списке.", parent=win)
            return
        pcb = _find_pcb(pid)
        if pcb is None or _state(pcb) == "TERMINATED":
            return
        new_state = "READY" if _state(pcb) == "SUSPENDED" else "SUSPENDED"
        _call_set_state(proc_mgr, pid, pcb, new_state)
        refresh_list()

    # ---------------------------------------------------------------- меню и кнопки

    suspend_text = "⏸ Пауза / Продолжить" if kernel_mode else "🗕 Свернуть / Развернуть"
    kill_text = "❌ Завершить" if kernel_mode else "❌ Закрыть окно"

    ctx_menu = tk.Menu(win, tearoff=0, bg="#2d2d2d", fg="white",
                       activebackground="#3a3d41", activeforeground="white")
    ctx_menu.add_command(label=suspend_text, command=toggle_suspend)
    ctx_menu.add_command(label="ℹ️ Свойства", command=show_details)
    ctx_menu.add_separator()
    ctx_menu.add_command(label=kill_text, command=lambda: kill_selected(force_system=False))

    def on_right_click(event):
        row_id = tree.identify_row(event.y)
        if row_id:
            tree.selection_set(row_id)
            tree.focus(row_id)
            try:
                ctx_menu.tk_popup(event.x_root, event.y_root)
            finally:
                ctx_menu.grab_release()

    def on_double_click(event):
        if tree.identify_row(event.y):  # двойной клик по заголовку не считается
            show_details()

    tree.bind("<Double-1>", on_double_click)
    tree.bind("<Button-3>", on_right_click)
    tree.bind("<Return>", lambda e: show_details())
    tree.bind("<Delete>", lambda e: kill_selected(force_system=False))
    win.bind("<F5>", lambda e: refresh_list())
    filter_var.trace_add("write", lambda *_: refresh_list())

    def btn(text, bg, cmd, side="left"):
        tk.Button(btn_frame, text=text, bg=bg, fg="white", relief="flat",
                  activebackground=bg, activeforeground="white", command=cmd
                  ).pack(side=side, padx=4)

    btn("🔄 Обновить", "#444444", refresh_list)
    btn(suspend_text, "#3a3d41", toggle_suspend)
    btn("ℹ️ Свойства", "#2b579a", show_details)
    btn(kill_text, "#c82333", lambda: kill_selected(force_system=False), side="right")

    # ---------------------------------------------------------------- цикл и закрытие

    def _auto_tick():
        if not alive["flag"] or not _exists(win):
            return
        if auto_refresh_var.get():
            refresh_list()
        win.after(1000, _auto_tick)

    orig_close = win.protocol("WM_DELETE_WINDOW")  # штатное закрытие из create_window

    def _on_close():
        alive["flag"] = False
        if orig_close:
            win.tk.call(orig_close)
        else:
            _cleanup_window_entry(title_name)
            if _exists(win):
                win.destroy()

    def _on_destroy(event):
        if event.widget is win:
            alive["flag"] = False

    win.bind("<Destroy>", _on_destroy, add="+")
    win.protocol("WM_DELETE_WINDOW", _on_close)

    refresh_list()
    win.after(1000, _auto_tick)