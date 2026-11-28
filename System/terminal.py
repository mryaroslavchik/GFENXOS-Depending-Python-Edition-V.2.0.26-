import ast
import base64
import fnmatch
import hashlib
import math
import operator
import os
import platform
import queue
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import uuid
from tkinter import filedialog, scrolledtext

# Корень «диска» GFENX — папка проекта (родитель папки System), а не жёстко прописанный C:\...
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MAX_LINES = 3000            # сколько строк хранит экран (иначе matrix раздувает память)
MAX_CAT_BYTES = 512 * 1024  # лимит для cat
MAX_ALIAS_DEPTH = 5
SKIP_DIRS = {"__pycache__", ".git"}


# ---------------------------------------------------------------- файловая система

def _same_or_inside(child, parent):
    c = os.path.normcase(os.path.realpath(child))
    p = os.path.normcase(os.path.realpath(parent))
    try:
        return os.path.commonpath([p, c]) == p
    except ValueError:  # другой диск
        return False


def _safe_path(target, cwd):
    """Абсолютный путь внутри ROOT_DIR или None. Ведущий '/' означает корень GFENX (как в приглашении)."""
    if not target or target == ".":
        return cwd
    if target == "~":
        target = "/"
    if target.startswith(("/", "\\")):
        path = os.path.join(ROOT_DIR, target.lstrip("/\\"))
    elif os.path.isabs(target):
        path = target
    else:
        path = os.path.join(cwd, target)
    path = os.path.abspath(path)
    return path if _same_or_inside(path, ROOT_DIR) else None


def _get_relative_path(abs_path):
    """Превращает путь внутри ROOT_DIR в /Apps (как в Unix)."""
    rel = os.path.relpath(abs_path, ROOT_DIR)
    if rel == ".":
        return "/"
    return "/" + rel.replace("\\", "/")


def _fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _read_text(path, limit=None):
    """Читает текстовый файл (utf-8, затем cp1251). Возвращает (текст, обрезан_ли)."""
    with open(path, "rb") as f:
        raw = f.read(limit + 1) if limit else f.read()
    truncated = bool(limit) and len(raw) > limit
    if truncated:
        raw = raw[:limit]
        while raw and (raw[-1] & 0xC0) == 0x80:   # не оставляем обрезанный UTF-8 символ
            raw = raw[:-1]
        if raw and raw[-1] >= 0xC0:
            raw = raw[:-1]
    if b"\x00" in raw[:4096]:
        raise ValueError("бинарный файл")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc), truncated
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), truncated


def _tree_lines(path, prefix="", depth=3, budget=None):
    if budget is None:
        budget = [400]
    lines = []
    if depth <= 0:
        return lines
    try:
        items = sorted((i for i in os.listdir(path) if i not in SKIP_DIRS), key=str.lower)
    except OSError:
        return lines
    for i, item in enumerate(items):
        if budget[0] <= 0:
            lines.append(f"{prefix}… (список обрезан)")
            break
        budget[0] -= 1
        full_path = os.path.join(path, item)
        last = i == len(items) - 1
        is_dir = os.path.isdir(full_path)
        lines.append(f"{prefix}{'└── ' if last else '├── '}{item}{'/' if is_dir else ''}")
        if is_dir:
            lines.extend(_tree_lines(full_path, prefix + ("    " if last else "│   "), depth - 1, budget))
    return lines


# ---------------------------------------------------------------- разбор команд

_TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


def _tokenize(line):
    """Разбивает строку с учётом кавычек: [(значение, в_кавычках), ...]."""
    out = []
    for a, b, c in _TOKEN_RE.findall(line):
        if a or b:
            out.append((a or b, True))
        elif c:
            out.append((c, False))
    return out


def _split_flags(args):
    flags = set()
    rest = []
    for a in args:
        if a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            flags.update(a[1:])
        else:
            rest.append(a)
    return flags, rest


# ---------------------------------------------------------------- безопасный калькулятор

_BIN_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
            ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
            ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "log": math.log, "log10": math.log10, "abs": abs, "round": round,
          "floor": math.floor, "ceil": math.ceil}
_CONSTS = {"pi": math.pi, "e": math.e}


def _safe_eval(expr):
    if len(expr) > 200:
        raise ValueError("слишком длинное выражение")

    def ev(node, depth=0):
        if depth > 40:
            raise ValueError("слишком сложное выражение")
        if isinstance(node, ast.Expression):
            return ev(node.body, depth + 1)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UN_OPS:
            return _UN_OPS[type(node.op)](ev(node.operand, depth + 1))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = ev(node.left, depth + 1), ev(node.right, depth + 1)
            if isinstance(node.op, ast.Pow):
                # защита от 9**9**9**9, которое вешает программу
                if abs(right) > 1000 or (left not in (0, 1, -1) and right * math.log2(abs(left)) > 10000):
                    raise ValueError("слишком большое число")
            return _BIN_OPS[type(node.op)](left, right)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in _FUNCS and not node.keywords and len(node.args) <= 2):
            return _FUNCS[node.func.id](*[ev(a, depth + 1) for a in node.args])
        raise ValueError("недопустимое выражение")

    return ev(ast.parse(expr, mode="eval"))


def _win_memory():
    import ctypes

    class MemStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]

    st = MemStatus()
    st.dwLength = ctypes.sizeof(MemStatus)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st.ullTotalPhys, st.ullAvailPhys, st.dwMemoryLoad


# ---------------------------------------------------------------- терминал

def open_terminal(create_window, open_crash_func):
    win = create_window("GFENX Терминал", 720, 460)
    if not win:
        return

    win.configure(bg="black")
    input_frame = tk.Frame(win, bg="black")
    input_frame.pack(side="bottom", fill="x")

    output = scrolledtext.ScrolledText(
        win, wrap=tk.WORD, bg="black", fg="#00ff00",
        font=("Consolas", 11), insertbackground="#00ff00",
        state="disabled"
    )
    output.pack(padx=10, pady=10, fill=tk.BOTH, expand=True)

    prompt_frame = tk.Frame(input_frame, bg="black")
    prompt_frame.pack(fill="x", padx=10, pady=5)

    prompt_label = tk.Label(
        prompt_frame, text="root@gfenx:/# ", bg="black", fg="#00ff00",
        font=("Consolas", 11)
    )
    prompt_label.pack(side="left")

    entry = tk.Entry(
        prompt_frame, bg="black", fg="#00ff00", font=("Consolas", 11),
        insertbackground="white", relief="flat"
    )
    entry.pack(side="left", fill="x", expand=True)

    banner = (
        "╔══════════════════════════════════════════╗\n"
        "║   GFENX Terminal v2.1 (Real FS + Full)   ║\n"
        "╚══════════════════════════════════════════╝\n"
        "Введите 'help' для списка команд. Tab — автодополнение, Ctrl+C — прервать.\n\n"
        "Все права принадлежат Yarden Corporation с дочерней компанией GFENX.\n\n"
    )

    # --- Состояние сессии ---
    state = {
        "cwd": ROOT_DIR,
        "history": [],
        "hist_index": 0,
        "aliases": {},
        "matrix_job": None,
        "color": "#00ff00",
        "bg": "black",
        "user": "root",
        "start_time": time.time(),
        "alive": True,
        "capture": None,     # список строк, если вывод перенаправлен в файл
        "gen": 0,            # растёт при Ctrl+C: отменяет фоновые результаты
    }
    after_jobs = set()
    results = queue.Queue()
    orig_close = win.protocol("WM_DELETE_WINDOW")  # штатное закрытие из create_window

    # --- Вывод ---
    def write(text):
        if state["capture"] is not None:
            state["capture"].append(text)
            return
        if not state["alive"]:
            return
        output.configure(state="normal")
        output.insert(tk.END, text)
        total = int(output.index("end-1c").split(".")[0])
        if total > MAX_LINES:
            output.delete("1.0", f"{total - MAX_LINES}.0")
        output.configure(state="disabled")
        output.see(tk.END)

    def writeln(text=""):
        write(text + "\n")

    write(banner)

    # --- Таймеры и фоновые задачи ---
    def later(ms, fn):
        """after() с защитой: не срабатывает после закрытия окна и отменяется по Ctrl+C."""
        job = None

        def run():
            after_jobs.discard(job)
            if state["alive"]:
                try:
                    fn()
                except Exception as e:
                    writeln(f"Ошибка: {e}")

        job = win.after(ms, run)
        after_jobs.add(job)
        return job

    def cancel_all():
        had = bool(after_jobs) or state["matrix_job"] is not None
        state["gen"] += 1
        for job in list(after_jobs):
            try:
                win.after_cancel(job)
            except Exception:
                pass
        after_jobs.clear()
        state["matrix_job"] = None
        return had

    def run_async(work, done):
        """Выполняет work() в потоке, done(kind, value) — в главном потоке. Окно не зависает."""
        gen = state["gen"]

        def worker():
            try:
                res = ("ok", work())
            except Exception as e:
                res = ("err", e)
            results.put((gen, res, done))

        threading.Thread(target=worker, daemon=True).start()

    poll_job = [None]

    def poll():
        if not state["alive"]:
            return
        try:
            while True:
                gen, (kind, value), done = results.get_nowait()
                if gen == state["gen"]:
                    try:
                        done(kind, value)
                    except Exception as e:
                        writeln(f"Ошибка: {e}")
        except queue.Empty:
            pass
        poll_job[0] = win.after(100, poll)

    poll_job[0] = win.after(100, poll)

    # --- Оформление ---
    def set_prompt():
        rel_path = _get_relative_path(state["cwd"])
        prompt_label.config(text=f"{state['user']}@gfenx:{rel_path}# ")

    def set_color(fg, bg=None):
        state["color"] = fg
        output.configure(fg=fg)
        entry.configure(fg=fg, insertbackground=fg)
        prompt_label.configure(fg=fg)
        if bg:
            state["bg"] = bg
            output.configure(bg=bg)
            entry.configure(bg=bg)
            input_frame.configure(bg=bg)
            prompt_frame.configure(bg=bg)
            prompt_label.configure(bg=bg)

    def stop_matrix():
        job = state["matrix_job"]
        if job is not None:
            try:
                win.after_cancel(job)
            except Exception:
                pass
            after_jobs.discard(job)
            state["matrix_job"] = None

    # --- Справка ---
    HELP_ROWS = [
        ("help [cmd]", "список команд / справка по команде"),
        ("ls / dir [-l] [path]", "содержимое директории"),
        ("cd <dir>", "перейти (/ — корень GFENX, .. — выше)"),
        ("pwd", "текущий путь"),
        ("cat <file>", "показать файл"),
        ("head/tail [-n N] <f>", "начало / конец файла"),
        ("wc <file>", "строки, слова, символы"),
        ("grep [-i -r] <t> [p]", "поиск текста в файлах"),
        ("find <маска> [path]", "поиск файлов по имени"),
        ("mkdir [-p] <dir>", "создать директорию"),
        ("touch <file>", "создать пустой файл"),
        ("cp [-r -f] <a> <b>", "копировать"),
        ("mv [-f] <a> <b>", "переместить / переименовать"),
        ("rm [-r] <path>", "удалить файл (-r — папку)"),
        ("edit <file>", "открыть файл в Блокноте"),
        ("tree [глубина]", "дерево файлов"),
        ("ping [host]", "настоящий ping"),
        ("ipconfig", "IP-адреса и имя хоста"),
        ("dns <host>", "резолв домена"),
        ("curl <url>", "GET-запрос"),
        ("color <name>", "green/red/blue/yellow/white/amber/cyan/matrix"),
        ("ver", "версия ядра"),
        ("time/date", "дата и время"),
        ("sysinfo", "информация о системе"),
        ("mem", "информация о памяти"),
        ("disk", "информация о диске"),
        ("uptime", "время работы сессии"),
        ("whoami", "текущий пользователь"),
        ("login <user>", "сменить пользователя"),
        ("history [clear]", "история команд"),
        ("!!  /  !n", "повторить последнюю / n-ю команду"),
        ("alias a=cmd / unalias", "алиасы (alias без аргументов — список)"),
        ("echo <text>", "вывести текст"),
        ("cmd > file, cmd >> f", "перенаправить вывод в файл"),
        ("calc <expr>", "калькулятор (sqrt, sin, pi, e ...)"),
        ("base64 enc|dec <t>", "base64"),
        ("hash <algo> <t>", "md5/sha1/sha256"),
        ("hex <n> / bin <n>", "конвертация"),
        ("uuid", "сгенерировать UUID"),
        ("random <min> <max>", "случайное число"),
        ("countdown <n>", "таймер"),
        ("dice / coin", "кубик / монета"),
        ("8ball <question>", "магический шар"),
        ("cowsay <text>", "корова с текстом"),
        ("fortune", "случайная цитата"),
        ("matrix", "поток данных (stop / Ctrl+C)"),
        ("hack", "симуляция взлома"),
        ("banner", "показать логотип"),
        ("save", "сохранить лог в файл"),
        ("export", "экспорт истории"),
        ("clear / cls", "очистить экран (Ctrl+L)"),
        ("crash", "симулятор ошибки"),
        ("exit", "закрыть терминал"),
    ]

    def cmd_help(args):
        if args:
            q = args[0].lower()
            rows = [r for r in HELP_ROWS if q in re.split(r"[\s/|<>\[\]]+", r[0].lower())]
            if not rows:
                writeln(f"help: нет справки по '{args[0]}'")
                return
        else:
            writeln("Доступные команды GFENX:")
            rows = HELP_ROWS
        for name, desc in rows:
            write(f"  {name:<22} - {desc}\n")
        writeln()

    # --- Файловые команды ---
    def cmd_ls(args):
        flags, rest = _split_flags(args)
        target = rest[0] if rest else "."
        path = _safe_path(target, state["cwd"])
        if not path:
            writeln("ls: доступ запрещен (выход за пределы системы)")
            return
        if not os.path.exists(path):
            writeln(f"ls: '{target}': нет такого файла или директории")
            return
        if os.path.isfile(path):
            writeln(_get_relative_path(path))
            return

        writeln(f"Содержимое {_get_relative_path(path)}:")
        try:
            with os.scandir(path) as it:
                entries = sorted(it, key=lambda e: (not e.is_dir(), e.name.lower()))
        except Exception as e:
            writeln(f"ls: ошибка: {e}")
            return
        if not entries:
            writeln("  (пусто)")
        for e in entries:
            is_dir = e.is_dir()
            tag = "[DIR] " if is_dir else "[FILE]"
            name = e.name + ("/" if is_dir else "")
            if "l" in flags:
                try:
                    st = e.stat()
                    size = "" if is_dir else _fmt_size(st.st_size)
                    when = time.strftime("%d.%m.%Y %H:%M", time.localtime(st.st_mtime))
                except OSError:
                    size, when = "", ""
                writeln(f"  {tag}  {size:>10}  {when}  {name}")
            else:
                writeln(f"  {tag}  {name}")

    def cmd_cd(args):
        if not args:
            state["cwd"] = ROOT_DIR
            set_prompt()
            return
        target = args[0]
        path = _safe_path(target, state["cwd"])
        if not path:
            writeln("cd: доступ запрещен (выход за пределы системы)")
            return
        if not os.path.exists(path):
            writeln(f"cd: '{target}': нет такого пути")
            return
        if not os.path.isdir(path):
            writeln(f"cd: '{target}': это не директория")
            return
        state["cwd"] = path
        set_prompt()

    def cmd_pwd(args):
        writeln(_get_relative_path(state["cwd"]))

    def _resolve_file(cmd, name):
        path = _safe_path(name, state["cwd"])
        if not path or not os.path.isfile(path):
            writeln(f"{cmd}: '{name}': нет такого файла")
            return None
        return path

    def cmd_cat(args):
        if not args:
            writeln("cat: не указан файл")
            return
        for name in args:
            path = _resolve_file("cat", name)
            if not path:
                continue
            try:
                text, truncated = _read_text(path, MAX_CAT_BYTES)
                writeln(text.rstrip("\n"))
                if truncated:
                    writeln(f"... (файл обрезан, показано {_fmt_size(MAX_CAT_BYTES)})")
            except Exception as e:
                writeln(f"cat: '{name}': {e}")

    def _parse_n(args):
        n, rest, i = 10, [], 0
        while i < len(args):
            if args[i] == "-n" and i + 1 < len(args):
                try:
                    n = max(1, int(args[i + 1]))
                except ValueError:
                    pass
                i += 2
            else:
                rest.append(args[i])
                i += 1
        return n, rest

    def cmd_head(args):
        n, rest = _parse_n(args)
        if not rest:
            writeln("Использование: head [-n N] <файл>")
            return
        path = _resolve_file("head", rest[0])
        if path:
            try:
                text, _ = _read_text(path, MAX_CAT_BYTES)
                writeln("\n".join(text.splitlines()[:n]))
            except Exception as e:
                writeln(f"head: {e}")

    def cmd_tail(args):
        n, rest = _parse_n(args)
        if not rest:
            writeln("Использование: tail [-n N] <файл>")
            return
        path = _resolve_file("tail", rest[0])
        if path:
            try:
                text, _ = _read_text(path)
                writeln("\n".join(text.splitlines()[-n:]))
            except Exception as e:
                writeln(f"tail: {e}")

    def cmd_wc(args):
        if not args:
            writeln("Использование: wc <файл>")
            return
        path = _resolve_file("wc", args[0])
        if path:
            try:
                text, _ = _read_text(path)
                writeln(f"  строк: {len(text.splitlines())}  слов: {len(text.split())}  "
                        f"символов: {len(text)}  размер: {_fmt_size(os.path.getsize(path))}")
            except Exception as e:
                writeln(f"wc: {e}")

    def cmd_mkdir(args):
        flags, rest = _split_flags(args)
        if not rest:
            writeln("mkdir: не указано имя")
            return
        for name in rest:
            path = _safe_path(name, state["cwd"])
            if not path:
                writeln(f"mkdir: '{name}': доступ запрещен")
                continue
            try:
                if "p" in flags:
                    os.makedirs(path, exist_ok=True)
                else:
                    os.mkdir(path)
                writeln(f"Создана директория: {name}")
            except FileExistsError:
                writeln(f"mkdir: '{name}': уже существует")
            except Exception as e:
                writeln(f"mkdir: ошибка: {e}")

    def cmd_touch(args):
        if not args:
            writeln("touch: не указано имя")
            return
        for name in args:
            path = _safe_path(name, state["cwd"])
            if not path:
                writeln(f"touch: '{name}': доступ запрещен")
                continue
            try:
                with open(path, "a", encoding="utf-8"):
                    os.utime(path, None)
                writeln(f"Файл готов: {name}")
            except Exception as e:
                writeln(f"touch: ошибка: {e}")

    def _protected(path):
        """Нельзя трогать корень системы и любую папку, в которой мы сейчас находимся."""
        return _same_or_inside(state["cwd"], path)

    def cmd_rm(args):
        flags, rest = _split_flags(args)
        if not rest:
            writeln("rm: не указан файл")
            return
        for name in rest:
            path = _safe_path(name, state["cwd"])
            if not path:
                writeln(f"rm: '{name}': доступ запрещен")
                continue
            if _protected(path):
                writeln(f"rm: '{name}': нельзя удалить корень системы или текущую директорию")
                continue
            if not os.path.exists(path):
                writeln(f"rm: '{name}': нет такого файла или директории")
                continue
            try:
                if os.path.isdir(path):
                    if "r" not in flags:
                        writeln(f"rm: '{name}': это директория (используйте rm -r)")
                        continue
                    shutil.rmtree(path)
                    writeln(f"Удалена директория: {name}")
                else:
                    os.remove(path)
                    writeln(f"Удалено: {name}")
            except Exception as e:
                writeln(f"rm: ошибка: {e}")

    def _two_paths(cmd, rest):
        if len(rest) != 2:
            writeln(f"Использование: {cmd} <откуда> <куда>")
            return None
        src = _safe_path(rest[0], state["cwd"])
        dst = _safe_path(rest[1], state["cwd"])
        if not src or not dst:
            writeln(f"{cmd}: доступ запрещен")
            return None
        if not os.path.exists(src):
            writeln(f"{cmd}: '{rest[0]}': нет такого файла или директории")
            return None
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src.rstrip("\\/")))
            if not _same_or_inside(dst, ROOT_DIR):
                writeln(f"{cmd}: доступ запрещен")
                return None
        return src, dst

    def cmd_cp(args):
        flags, rest = _split_flags(args)
        paths = _two_paths("cp", rest)
        if not paths:
            return
        src, dst = paths
        if os.path.exists(dst) and "f" not in flags:
            writeln("cp: назначение уже существует (используйте -f для перезаписи)")
            return
        try:
            if os.path.isdir(src):
                if "r" not in flags:
                    writeln("cp: это директория (используйте cp -r)")
                    return
                if _same_or_inside(dst, src):
                    writeln("cp: нельзя копировать папку саму в себя")
                    return
                shutil.copytree(src, dst, dirs_exist_ok="f" in flags)
            else:
                shutil.copy2(src, dst)
            writeln(f"Скопировано: {_get_relative_path(dst)}")
        except Exception as e:
            writeln(f"cp: ошибка: {e}")

    def cmd_mv(args):
        flags, rest = _split_flags(args)
        paths = _two_paths("mv", rest)
        if not paths:
            return
        src, dst = paths
        if _protected(src):
            writeln("mv: нельзя переместить корень системы или текущую директорию")
            return
        try:
            if os.path.exists(dst):
                if "f" not in flags:
                    writeln("mv: назначение уже существует (используйте -f для перезаписи)")
                    return
                if os.path.isfile(src) and os.path.isfile(dst):
                    os.replace(src, dst)
                else:
                    writeln("mv: нельзя перезаписать директорию")
                    return
            else:
                shutil.move(src, dst)
            writeln(f"Перемещено: {_get_relative_path(dst)}")
        except Exception as e:
            writeln(f"mv: ошибка: {e}")

    def cmd_find(args):
        if not args:
            writeln("Использование: find <имя или маска> [папка]")
            return
        start = _safe_path(args[1], state["cwd"]) if len(args) > 1 else state["cwd"]
        if not start or not os.path.isdir(start):
            writeln("find: неверная папка")
            return
        pat = args[0] if any(ch in args[0] for ch in "*?[") else f"*{args[0]}*"
        pat = pat.lower()
        found = scanned = 0
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in dirnames + filenames:
                scanned += 1
                if fnmatch.fnmatch(name.lower(), pat):
                    full = os.path.join(dirpath, name)
                    writeln(_get_relative_path(full) + ("/" if os.path.isdir(full) else ""))
                    found += 1
                    if found >= 200:
                        writeln("... (показаны первые 200)")
                        return
            if scanned > 50000:
                writeln("... (поиск остановлен: слишком много файлов)")
                break
        if not found:
            writeln("Ничего не найдено.")

    def cmd_grep(args):
        flags, rest = _split_flags(args)
        if not rest:
            writeln("Использование: grep [-i] [-r] <текст> [файл|папка]")
            return
        needle = rest[0].lower() if "i" in flags else rest[0]
        path = _safe_path(rest[1] if len(rest) > 1 else ".", state["cwd"])
        if not path or not os.path.exists(path):
            writeln("grep: неверный путь")
            return
        files = []
        if os.path.isfile(path):
            files = [path]
        elif "r" in flags:
            for dirpath, dirnames, filenames in os.walk(path):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                files.extend(os.path.join(dirpath, f) for f in filenames)
                if len(files) > 2000:
                    break
        else:
            writeln("grep: это директория (используйте grep -r)")
            return
        count = 0
        for f in files:
            try:
                text, _ = _read_text(f, 1024 * 1024)
            except Exception:
                continue
            for ln, line in enumerate(text.splitlines(), 1):
                hay = line.lower() if "i" in flags else line
                if needle in hay:
                    writeln(f"{_get_relative_path(f)}:{ln}: {line.strip()[:200]}")
                    count += 1
                    if count >= 200:
                        writeln("... (показаны первые 200 совпадений)")
                        return
        if not count:
            writeln("Совпадений нет.")

    def cmd_edit(args):
        if not args:
            writeln("edit: не указан файл")
            return
        path = _safe_path(args[0], state["cwd"])
        if not path:
            writeln("edit: доступ запрещен")
            return
        if os.path.isdir(path):
            writeln("edit: это директория")
            return
        try:
            from System import notepad
            notepad.open_notepad(create_window, filepath=path, filename=os.path.basename(path))
            writeln(f"Открытие в блокноте: {args[0]}")
        except ImportError:
            writeln("edit: модуль Блокнота не найден")
        except Exception as e:
            writeln(f"edit: ошибка: {e}")

    def cmd_tree(args):
        depth = 4
        if args:
            try:
                depth = max(1, int(args[0]))
            except ValueError:
                writeln("tree: глубина должна быть числом")
                return
        writeln(_get_relative_path(state["cwd"]))
        for line in _tree_lines(state["cwd"], depth=depth):
            writeln(line)

    # --- Сетевые команды (в фоне, чтобы окно не зависало) ---
    def cmd_ping(args):
        host = args[0] if args else "8.8.8.8"
        if not re.fullmatch(r"[A-Za-z0-9._:\-]+", host) or host.startswith("-"):
            writeln("ping: недопустимое имя хоста")
            return
        writeln(f"Пинг {host}... (Ctrl+C — отмена)")

        def work():
            win32 = sys.platform == "win32"
            cmd = ["ping", "-n" if win32 else "-c", "4", host]
            flags = subprocess.CREATE_NO_WINDOW if win32 else 0
            p = subprocess.run(cmd, capture_output=True, timeout=20, creationflags=flags)
            return p.stdout.decode("cp866" if win32 else "utf-8", errors="replace")

        def done(kind, value):
            if kind == "ok":
                writeln(value.strip())
            elif isinstance(value, FileNotFoundError):
                writeln("ping: команда ping не найдена в системе")
            else:
                writeln(f"ping: ошибка: {value}")

        run_async(work, done)

    def cmd_ipconfig(args):
        def work():
            host = socket.gethostname()
            return host, socket.gethostbyname_ex(host)[2]

        def done(kind, value):
            if kind == "ok":
                host, ips = value
                writeln(f"Hostname: {host}")
                for ip in ips:
                    writeln(f"IPv4: {ip}")
            else:
                writeln(f"ipconfig: ошибка: {value}")

        run_async(work, done)

    def cmd_dns(args):
        if not args:
            writeln("dns: укажите домен")
            return
        host = args[0]

        def done(kind, value):
            if kind == "ok":
                for ip in value:
                    writeln(f"{host} -> {ip}")
            else:
                writeln(f"dns: ошибка: {value}")

        run_async(lambda: socket.gethostbyname_ex(host)[2], done)

    def cmd_curl(args):
        if not args:
            writeln("curl: укажите URL")
            return
        url = args[0]
        if not re.match(r"^https?://", url):
            url = "http://" + url

        def work():
            req = urllib.request.Request(url, headers={"User-Agent": "GFENX-Terminal/2.1"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.status, resp.read(2000).decode(charset, errors="replace")

        def done(kind, value):
            if kind == "ok":
                status, data = value
                writeln(f"HTTP {status}")
                writeln(data[:1500])
            elif isinstance(value, urllib.error.HTTPError):
                writeln(f"curl: HTTP {value.code} {value.reason}")
            else:
                writeln(f"curl: ошибка: {value}")

        run_async(work, done)

    ASYNC_CMDS = {"ping", "ipconfig", "ifconfig", "dns", "curl"}

    # --- Системные команды ---
    def cmd_color(args):
        palette = {
            "green":  ("#00ff00", "black"),
            "red":    ("#ff5555", "black"),
            "blue":   ("#66aaff", "black"),
            "yellow": ("#ffdd55", "black"),
            "white":  ("#f0f0f0", "black"),
            "amber":  ("#ffb000", "black"),
            "cyan":   ("#00e5ff", "black"),
            "matrix": ("#00ff66", "#001100"),
        }
        if not args:
            writeln(f"Использование: color <{'|'.join(palette)}>")
            return
        name = args[0].lower()
        if name not in palette:
            writeln(f"color: неизвестная схема '{name}'")
            return
        fg, bg = palette[name]
        set_color(fg, bg)
        writeln(f"Цветовая схема изменена на {name.capitalize()}.")

    def cmd_ver(args):
        writeln("GFENX OS Core Build 2026.11 [Real FS Edition]")
        writeln("Терминал: v2.1 (command registry + VFS)")

    def cmd_time(args):
        writeln(f"Системное время: {time.strftime('%H:%M:%S %d.%m.%Y')}")

    def cmd_sysinfo(args):
        writeln(f"OS: GFENX OS (base: {platform.system()})")
        writeln(f"Host: {platform.node()}")
        writeln(f"Architecture: {platform.architecture()[0]} | Python v{platform.python_version()}")
        writeln(f"CPU: {platform.processor() or 'Generic x86_64'}")
        writeln(f"Root FS: {ROOT_DIR}")

    def cmd_mem(args):
        mb = 1024 ** 2
        try:
            import psutil
            vm = psutil.virtual_memory()
            writeln(f"Память: всего={vm.total // mb} MB, использовано={vm.used // mb} MB, "
                    f"свободно={vm.available // mb} MB ({vm.percent}%)")
            return
        except ImportError:
            pass
        except Exception as e:
            writeln(f"mem: ошибка: {e}")
            return
        if sys.platform == "win32":
            try:
                total, avail, load = _win_memory()
                writeln(f"Память: всего={total // mb} MB, использовано={(total - avail) // mb} MB, "
                        f"свободно={avail // mb} MB ({load}%)")
                return
            except Exception as e:
                writeln(f"mem: ошибка: {e}")
                return
        writeln("mem: модуль psutil не установлен (pip install psutil)")

    def cmd_disk(args):
        try:
            total, used, free = shutil.disk_usage(ROOT_DIR)
            writeln(f"Диск: всего={_fmt_size(total)}, использовано={_fmt_size(used)}, "
                    f"свободно={_fmt_size(free)}")
        except Exception as e:
            writeln(f"disk: ошибка: {e}")

    def cmd_uptime(args):
        uptime_sec = int(time.time() - state["start_time"])
        h, rem = divmod(uptime_sec, 3600)
        m, s = divmod(rem, 60)
        writeln(f"Аптайм сессии: {h:02d}:{m:02d}:{s:02d}")

    def cmd_whoami(args):
        writeln(f"{state['user']}@gfenx-kirmia [Mr_Yaroslavchik]")

    def cmd_login(args):
        if not args:
            writeln(f"Текущий пользователь: {state['user']}")
            return
        state["user"] = args[0][:24]
        set_prompt()
        writeln(f"Вы вошли как {state['user']}")

    def cmd_history(args):
        if args and args[0] == "clear":
            state["history"].clear()
            state["hist_index"] = 0
            writeln("История очищена.")
            return
        writeln("История сессии:")
        if not state["history"]:
            writeln("  (пусто)")
            return
        for i, c in enumerate(state["history"], 1):
            writeln(f"  {i}. {c}")

    # --- Утилиты ---
    def cmd_echo(args):
        writeln(" ".join(args))

    def cmd_calc(args):
        expr = " ".join(args)
        if not expr:
            writeln("calc: укажите пример, например: calc 2+2*2 или calc sqrt(16)*pi")
            return
        try:
            result = _safe_eval(expr)
            if isinstance(result, float):
                result = round(result, 12)
            writeln(f"Результат: {result}")
        except ZeroDivisionError:
            writeln("Ошибка: деление на ноль.")
        except (ValueError, SyntaxError, OverflowError, TypeError) as e:
            writeln(f"Ошибка: {e}" if isinstance(e, ValueError) else "Ошибка: неверный математический пример.")

    def cmd_base64(args):
        if len(args) < 2 or args[0] not in ("enc", "dec"):
            writeln("Использование: base64 enc <text> | base64 dec <base64>")
            return
        mode, payload = args[0], " ".join(args[1:])
        try:
            if mode == "enc":
                result = base64.b64encode(payload.encode()).decode()
            else:
                result = base64.b64decode(payload.encode()).decode()
            writeln(result)
        except Exception as e:
            writeln(f"base64: ошибка: {e}")

    def cmd_hash(args):
        if len(args) < 2:
            writeln("Использование: hash <md5|sha1|sha256> <text>")
            return
        algo, payload = args[0].lower(), " ".join(args[1:])
        if algo not in ("md5", "sha1", "sha256"):
            writeln("hash: доступно: md5, sha1, sha256")
            return
        writeln(hashlib.new(algo, payload.encode()).hexdigest())

    def cmd_hex(args):
        try:
            writeln(hex(int(args[0])))
        except Exception:
            writeln("hex: укажите целое число")

    def cmd_bin(args):
        try:
            writeln(bin(int(args[0])))
        except Exception:
            writeln("bin: укажите целое число")

    def cmd_uuid(args):
        writeln(str(uuid.uuid4()))

    def cmd_random(args):
        try:
            lo = int(args[0]) if args else 0
            hi = int(args[1]) if len(args) > 1 else 100
            writeln(str(random.randint(lo, hi)))
        except Exception:
            writeln("random: используйте random <min> <max>")

    def cmd_countdown(args):
        try:
            n = int(args[0])
        except Exception:
            writeln("countdown: укажите число секунд")
            return
        if n <= 0 or n > 60:
            writeln("countdown: допустимо 1..60")
            return
        writeln(f"Отсчёт с {n}...")

        def tick(rem):
            if rem <= 0:
                writeln("🚀 Пуск!")
                return
            writeln(f"  {rem}")
            later(1000, lambda: tick(rem - 1))
        tick(n)

    # --- Развлечения ---
    def cmd_dice(args):
        writeln(f"🎲 Выпало: {random.randint(1, 6)}")

    def cmd_coin(args):
        writeln("🪙 " + random.choice(["Орёл", "Решка"]))

    def cmd_8ball(args):
        if not args:
            writeln("8ball: задайте вопрос")
            return
        answers = [
            "Да", "Нет", "Возможно", "Определённо да",
            "Скорее всего нет", "Спроси позже", "Не могу предсказать",
        ]
        writeln(f"🎱 {random.choice(answers)}")

    def cmd_cowsay(args):
        text = " ".join(args) or "GFENX OS"
        lines = [text[i:i + 30] for i in range(0, len(text), 30)]
        width = max(len(l) for l in lines)
        writeln(" " + "_" * (width + 2))
        for l in lines:
            writeln(f"< {l.ljust(width)} >")
        writeln(" " + "-" * (width + 2))
        writeln("        \\   ^__^")
        writeln("         \\  (oo)\\_______")
        writeln("            (__)\\       )\\/\\")
        writeln("                ||----w |")
        writeln("                ||     ||")

    def cmd_fortune(args):
        quotes = [
            "Код — это поэзия, которую понимает только машина.",
            "Сначала работает, потом оптимизируем.",
            "Каждая ошибка — шаг к решению.",
            "Не бойся рефакторить.",
            "Простота — высшая степень искусства.",
        ]
        writeln(f"💬 {random.choice(quotes)}")

    def _matrix_tick():
        if state["matrix_job"] is None:
            return
        writeln("".join(random.choice("01") for _ in range(60)))
        state["matrix_job"] = later(120, _matrix_tick)

    def cmd_matrix(args):
        stop_matrix()
        writeln("01000111 01000110 01000101 01001110 01011000 00100000 01001111 01010011")
        writeln("Поток запущен. Введите 'stop' или нажмите Ctrl+C, чтобы остановить.")
        state["matrix_job"] = later(200, _matrix_tick)

    def cmd_stop(args):
        if cancel_all():
            writeln("Остановлено.")
        else:
            writeln("Нечего останавливать.")

    def cmd_hack(args):
        steps = [
            "Сканирование портов...", "Обход firewall...", "Подбор ключа...",
            "Инъекция payload...", "Получение root-доступа...", "Стирание следов...",
        ]
        writeln("⚠️  Инициация взлома (симуляция)")
        for i, s in enumerate(steps, 1):
            later(i * 400, lambda step=s, idx=i: writeln(f"[{idx}/{len(steps)}] {step}"))
        later((len(steps) + 1) * 400, lambda: writeln("✅ Доступ получен (шутка)."))

    def cmd_banner(args):
        writeln(banner.rstrip("\n"))

    def cmd_save(args):
        path = filedialog.asksaveasfilename(
            parent=win, title="Сохранить лог терминала", defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(output.get("1.0", "end-1c"))
            writeln(f"Лог сохранён: {path}")
        except Exception as e:
            writeln(f"save: ошибка: {e}")

    def cmd_export(args):
        path = filedialog.asksaveasfilename(
            parent=win, title="Экспорт истории", defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                for i, c in enumerate(state["history"], 1):
                    f.write(f"{i}. {c}\n")
            writeln(f"История сохранена: {path}")
        except Exception as e:
            writeln(f"export: ошибка: {e}")

    def cmd_clear(args):
        output.configure(state="normal")
        output.delete("1.0", tk.END)
        output.configure(state="disabled")

    def cmd_crash(args):
        writeln("Внимание! Инициация Kernel Panic...")
        later(500, open_crash_func)

    def cmd_exit(args):
        if orig_close:
            win.tk.call(orig_close)   # штатное закрытие: убирает и кнопку с панели задач
        else:
            win.destroy()

    def cmd_alias(args):
        if not args:
            if not state["aliases"]:
                writeln("Алиасов нет. Пример: alias ll=ls -l")
            for k, v in state["aliases"].items():
                writeln(f"  {k} = {v}")
            return
        raw = " ".join(args)
        if "=" not in raw:
            writeln("Использование: alias ll=ls -l")
            return
        name, value = raw.split("=", 1)
        name, value = name.strip(), value.strip()
        if not name or not value or " " in name:
            writeln("Использование: alias ll=ls -l")
            return
        state["aliases"][name.lower()] = value
        writeln(f"Алиас '{name}' -> '{value}' создан.")

    def cmd_unalias(args):
        if not args:
            writeln("Использование: unalias <имя>")
        elif state["aliases"].pop(args[0].lower(), None) is None:
            writeln(f"unalias: '{args[0]}' не найден")
        else:
            writeln(f"Алиас '{args[0]}' удалён.")

    # --- РЕЕСТР КОМАНД ---
    COMMANDS = {
        "help": cmd_help, "ls": cmd_ls, "dir": cmd_ls, "cd": cmd_cd,
        "pwd": cmd_pwd, "cat": cmd_cat, "head": cmd_head, "tail": cmd_tail, "wc": cmd_wc,
        "mkdir": cmd_mkdir, "touch": cmd_touch, "rm": cmd_rm, "cp": cmd_cp, "mv": cmd_mv,
        "rename": cmd_mv, "find": cmd_find, "grep": cmd_grep, "edit": cmd_edit, "tree": cmd_tree,
        "ping": cmd_ping, "ipconfig": cmd_ipconfig, "ifconfig": cmd_ipconfig, "dns": cmd_dns,
        "curl": cmd_curl, "color": cmd_color, "ver": cmd_ver, "about": cmd_ver,
        "time": cmd_time, "date": cmd_time, "sysinfo": cmd_sysinfo, "mem": cmd_mem,
        "free": cmd_mem, "disk": cmd_disk, "uptime": cmd_uptime, "whoami": cmd_whoami,
        "login": cmd_login, "history": cmd_history, "echo": cmd_echo, "calc": cmd_calc,
        "base64": cmd_base64, "hash": cmd_hash, "hex": cmd_hex, "bin": cmd_bin,
        "uuid": cmd_uuid, "random": cmd_random, "countdown": cmd_countdown,
        "dice": cmd_dice, "coin": cmd_coin, "8ball": cmd_8ball, "cowsay": cmd_cowsay,
        "fortune": cmd_fortune, "matrix": cmd_matrix, "stop": cmd_stop,
        "hack": cmd_hack, "banner": cmd_banner, "save": cmd_save, "export": cmd_export,
        "clear": cmd_clear, "cls": cmd_clear, "crash": cmd_crash, "exit": cmd_exit,
        "alias": cmd_alias, "unalias": cmd_unalias,
    }

    # --- Диспетчер ---
    def redirect_to_file(target, mode, text):
        path = _safe_path(target, state["cwd"])
        if not path or os.path.isdir(path):
            writeln(f"Ошибка перенаправления: недопустимый файл '{target}'")
            return
        try:
            with open(path, mode, encoding="utf-8") as f:
                f.write(text)
        except Exception as e:
            writeln(f"Ошибка записи в '{target}': {e}")

    def dispatch(raw_input, depth=0, record=True):
        raw_input = raw_input.strip()
        if not raw_input:
            return

        if record:
            typed = raw_input
            resolved = None
            if raw_input == "!!":
                resolved = state["history"][-1] if state["history"] else None
            elif re.fullmatch(r"!\d+", raw_input):
                idx = int(raw_input[1:]) - 1
                resolved = state["history"][idx] if 0 <= idx < len(state["history"]) else None
            if raw_input.startswith("!") and re.fullmatch(r"!!|!\d+", raw_input):
                write(f"\n{prompt_label.cget('text')}{typed}\n")
                if resolved is None:
                    writeln(f"{typed}: нет такой команды в истории")
                    return
                writeln(f"[история] {resolved}")
                raw_input = resolved  # в историю попадает сама команда, а не '!!' (иначе рекурсия)
            else:
                write(f"\n{prompt_label.cget('text')}{raw_input}\n")
            state["history"].append(raw_input)
            state["hist_index"] = len(state["history"])

        tokens = _tokenize(raw_input)
        if not tokens:
            return
        cmd = tokens[0][0].lower()

        # алиасы (с защитой от alias a=a)
        if cmd in state["aliases"]:
            if depth >= MAX_ALIAS_DEPTH:
                writeln(f"alias: слишком глубокая вложенность у '{cmd}'")
                return
            parts = raw_input.split(None, 1)
            expanded = state["aliases"][cmd] + (" " + parts[1] if len(parts) > 1 else "")
            writeln(f"[alias] {cmd} -> {expanded}")
            dispatch(expanded, depth + 1, record=False)
            return

        # перенаправление вывода: cmd > file / cmd >> file
        redirect = None
        for i in range(len(tokens) - 1, -1, -1):
            if tokens[i][0] in (">", ">>") and not tokens[i][1]:
                if i + 1 >= len(tokens):
                    writeln("Синтаксическая ошибка: не указан файл после '>'")
                    return
                redirect = (tokens[i + 1][0], "a" if tokens[i][0] == ">>" else "w")
                tokens = tokens[:i] + tokens[i + 2:]
                break

        args = [t[0] for t in tokens[1:]]
        handler = COMMANDS.get(cmd)
        if handler is None:
            writeln(f"{cmd}: команда не найдена. Введите 'help'.")
            return

        if redirect and cmd in ASYNC_CMDS:
            writeln("(для этой команды перенаправление не поддерживается)")
            redirect = None

        if redirect:
            state["capture"] = []
        try:
            handler(args)
        except Exception as e:
            writeln(f"Ошибка выполнения '{cmd}': {e}")
        finally:
            captured, state["capture"] = state["capture"], None
        if redirect and captured is not None:
            redirect_to_file(redirect[0], redirect[1], "".join(captured))

    def on_enter(event):
        raw = entry.get().strip()
        entry.delete(0, tk.END)
        if raw:
            dispatch(raw)

    def on_up(event):
        if not state["history"]:
            return "break"
        if state["hist_index"] > 0:
            state["hist_index"] -= 1
            entry.delete(0, tk.END)
            entry.insert(0, state["history"][state["hist_index"]])
        return "break"

    def on_down(event):
        if not state["history"]:
            return "break"
        if state["hist_index"] < len(state["history"]) - 1:
            state["hist_index"] += 1
            entry.delete(0, tk.END)
            entry.insert(0, state["history"][state["hist_index"]])
        else:
            state["hist_index"] = len(state["history"])
            entry.delete(0, tk.END)
        return "break"

    # --- Автодополнение по Tab ---
    def path_candidates(token):
        quoted = token.startswith('"')
        token = token.lstrip('"')
        cut = max(token.rfind("/"), token.rfind("\\")) + 1
        head, tail = token[:cut], token[cut:]
        dirpath = _safe_path(head or ".", state["cwd"])
        names = []
        if dirpath and os.path.isdir(dirpath):
            try:
                for name in os.listdir(dirpath):
                    if name.lower().startswith(tail.lower()) and name not in SKIP_DIRS:
                        names.append(name + ("/" if os.path.isdir(os.path.join(dirpath, name)) else ""))
            except OSError:
                pass
        return quoted, head, sorted(names, key=str.lower)

    def on_tab(event):
        text = entry.get()
        cursor = entry.index(tk.INSERT)
        before, after_text = text[:cursor], text[cursor:]
        start = before.rfind(" ") + 1
        token = before[start:]

        if start == 0:
            pool = sorted(set(COMMANDS) | set(state["aliases"]))
            names = [c for c in pool if c.startswith(token.lower())]
            head, quoted = "", False
        else:
            quoted, head, names = path_candidates(token)
        if not names:
            return "break"

        common = os.path.commonprefix([n.lower() for n in names])
        completed = names[0][:len(common)] if len(names) > 1 else names[0]
        new_token = head + completed
        needs_quote = quoted or " " in new_token
        if needs_quote and start != 0:
            new_token = '"' + new_token
        single = len(names) == 1
        tail_char = ""
        if single and not completed.endswith("/"):
            tail_char = ('"' if needs_quote and start != 0 else "") + " "
        entry.delete(0, tk.END)
        entry.insert(0, text[:start] + new_token + tail_char + after_text)
        entry.icursor(len(text[:start] + new_token + tail_char))
        if not single and len(common) <= len(token.lstrip('"')) - len(head):
            write("\n" + "  ".join(names) + "\n")
        return "break"

    # --- Горячие клавиши (работают и на русской раскладке) ---
    def on_ctrl(event):
        if event.state & 0x20000:  # AltGr
            return None
        if sys.platform == "win32" and 65 <= event.keycode <= 90:
            key = chr(event.keycode).lower()
        else:
            key = event.keysym.lower()
        latin = event.keysym.lower() == key
        if key == "c":
            if entry.selection_present():
                if latin:
                    return None
                entry.event_generate("<<Copy>>")
            else:
                if cancel_all():
                    writeln("^C")
            return "break"
        if key in ("v", "x") and not latin:
            entry.event_generate("<<Paste>>" if key == "v" else "<<Cut>>")
            return "break"
        if key == "l":
            cmd_clear([])
            return "break"
        return None

    def focus_entry_after_click(event):
        if not output.tag_ranges("sel"):   # если ничего не выделяли — возвращаем фокус на ввод
            entry.focus_set()

    def on_destroy(event):
        if event.widget is win:
            state["alive"] = False
            cancel_all()
            if poll_job[0]:
                try:
                    win.after_cancel(poll_job[0])
                except Exception:
                    pass

    entry.bind("<Return>", on_enter)
    entry.bind("<Up>", on_up)
    entry.bind("<Down>", on_down)
    entry.bind("<Tab>", on_tab)
    entry.bind("<Control-KeyPress>", on_ctrl)
    output.bind("<ButtonRelease-1>", focus_entry_after_click)
    win.bind("<Destroy>", on_destroy, add="+")

    win.lift()
    win.focus_force()
    entry.focus_set()
    set_prompt()