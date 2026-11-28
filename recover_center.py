"""GFENX OS — Среда восстановления (Recovery Center).

Отдельная программа: использует только стандартную библиотеку и не импортирует System/*,
поэтому запускается, даже если система сломана.

Запуск:
    python recover_center.py              — графическая среда восстановления
    python recover_center.py --check      — проверка в консоли (код возврата 1 при критичных проблемах)
    python recover_center.py --snapshot   — тихо создать точку восстановления (если система исправна)
"""
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox, scrolledtext, ttk

VERSION = "1.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SYSTEM_DIR = os.path.join(BASE_DIR, "System")
RECOVERY_DIR = os.path.join(BASE_DIR, "Recovery")
POINTS_DIR = os.path.join(RECOVERY_DIR, "points")
QUARANTINE_DIR = os.path.join(RECOVERY_DIR, "quarantine")
LOG_FILE = os.path.join(RECOVERY_DIR, "recovery.log")
MAX_POINTS = 5

# Без этих файлов система не стартует (список загрузчика + сам загрузчик)
CRITICAL = [
    "YSO_Loader.py",
    "System/main.py",
    "System/errors.py",
    "System/notepad.py",
    "System/explorer.py",
    "System/settings.py",
    "System/task_manager.py",
]
SYSTEM_OPTIONAL = ["System/terminal.py", "System/yarden.py"]
APP_FILES = [
    "Apps/calculator.py", "Apps/game.py", "Apps/browser.py",
    "Apps/database.py", "Apps/yardenofy.py",
]

SETTINGS_FILES = [
    os.path.join(SYSTEM_DIR, "theme_config.json"),
    os.path.join(SYSTEM_DIR, "theme_config.txt"),
    os.path.join(BASE_DIR, "theme_config.json"),
    os.path.join(BASE_DIR, "theme_config.txt"),
]

STATUS_TEXT = {
    "OK": "✔ Исправен",
    "MISSING": "✖ Отсутствует",
    "EMPTY": "✖ Пустой файл",
    "SYNTAX": "✖ Ошибка синтаксиса",
    "CHANGED": "● Изменён",
}
BAD_STATUSES = {"MISSING", "EMPTY", "SYNTAX"}


# ================================================================ ядро (без GUI)

def abs_path(rel):
    return os.path.join(BASE_DIR, *rel.split("/"))


def rel_path(full):
    return os.path.relpath(full, BASE_DIR).replace("\\", "/")


def log(msg):
    try:
        os.makedirs(RECOVERY_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except OSError:
        pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def kind_of(rel):
    if rel == "YSO_Loader.py":
        return "Загрузчик"
    if rel == "System/main.py":
        return "Ядро"
    if rel in CRITICAL:
        return "Критичный"
    if rel in SYSTEM_OPTIONAL:
        return "Системный"
    if rel.startswith("Apps/"):
        return "Приложение"
    return "Файл"


def check_python(path):
    """None, если файл компилируется; иначе текст ошибки."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        compile(data, path, "exec", dont_inherit=True)
    except SyntaxError as e:
        return f"строка {e.lineno}: {e.msg}"
    except (ValueError, MemoryError, RecursionError) as e:
        return f"файл повреждён ({type(e).__name__})"
    except OSError as e:
        return f"не читается: {e}"
    return None


def tracked_files():
    """Файлы, которые входят в точку восстановления."""
    out = []
    if os.path.isfile(abs_path("YSO_Loader.py")):
        out.append("YSO_Loader.py")
    for folder in ("System", "Apps"):
        for dirpath, dirnames, filenames in os.walk(os.path.join(BASE_DIR, folder)):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                if name.endswith(".py"):
                    out.append(rel_path(os.path.join(dirpath, name)))
    return sorted(out)


# ---- точки восстановления

def list_points():
    """Новые сверху."""
    points = []
    if not os.path.isdir(POINTS_DIR):
        return points
    for name in sorted(os.listdir(POINTS_DIR), reverse=True):
        path = os.path.join(POINTS_DIR, name)
        try:
            with open(os.path.join(path, "manifest.json"), encoding="utf-8") as f:
                data = json.load(f)
            files = data.get("files", {})
            if isinstance(files, dict):
                points.append({"name": name, "path": path, "label": data.get("label", ""),
                               "created": data.get("created", name), "files": files})
        except (OSError, ValueError):
            continue
    return points


def latest_point():
    points = list_points()
    return points[0] if points else None


def point_file(point, rel):
    return os.path.join(point["path"], "files", *rel.split("/"))


def create_point(label="Вручную"):
    files = tracked_files()
    if not files:
        raise RuntimeError("не найдено файлов для сохранения")
    now = time.time()
    name = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
    dest = os.path.join(POINTS_DIR, name)
    while os.path.exists(dest):  # на случай двух точек в одну миллисекунду
        name += "x"
        dest = os.path.join(POINTS_DIR, name)
    manifest = {}
    try:
        for rel in files:
            dst = os.path.join(dest, "files", *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(abs_path(rel), dst)
            manifest[rel] = sha256_file(dst)
        with open(os.path.join(dest, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"label": label, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "files": manifest}, f, ensure_ascii=False, indent=2)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)  # не оставляем недоделанную точку
        raise
    for old in list_points()[MAX_POINTS:]:
        shutil.rmtree(old["path"], ignore_errors=True)
    name = os.path.basename(dest)
    log(f"Создана точка восстановления {name} ({len(files)} файлов, «{label}»)")
    return name, len(files)


def delete_point(name):
    path = os.path.join(POINTS_DIR, name)
    if os.path.isdir(path) and os.path.dirname(os.path.abspath(path)) == os.path.abspath(POINTS_DIR):
        shutil.rmtree(path)
        log(f"Удалена точка восстановления {name}")
        return True
    return False


# ---- проверка

@dataclass
class Item:
    rel: str
    kind: str
    status: str
    detail: str
    critical: bool
    in_point: bool

    @property
    def bad(self):
        return self.status in BAD_STATUSES

    @property
    def repairable(self):
        return self.bad and self.in_point


def scan_files(point="latest"):
    if point == "latest":
        point = latest_point()
    manifest = point["files"] if point else {}
    paths = list(dict.fromkeys(CRITICAL + SYSTEM_OPTIONAL + APP_FILES + sorted(manifest)))
    items = []
    for rel in paths:
        full = abs_path(rel)
        status, detail = "OK", ""
        if not os.path.isfile(full):
            status, detail = "MISSING", "файл не найден"
        else:
            try:
                size = os.path.getsize(full)
            except OSError:
                size = -1
            if size == 0:
                status, detail = "EMPTY", "размер 0 байт"
            elif size < 0:
                status, detail = "MISSING", "файл недоступен"
            else:
                err = check_python(full) if rel.endswith(".py") else None
                if err:
                    status, detail = "SYNTAX", err
                elif rel in manifest and sha256_file(full) != manifest[rel]:
                    status, detail = "CHANGED", "отличается от точки восстановления"
        items.append(Item(rel, kind_of(rel), status, detail, rel in CRITICAL, rel in manifest))
    order = {"MISSING": 0, "EMPTY": 0, "SYNTAX": 0, "CHANGED": 1, "OK": 2}
    items.sort(key=lambda i: (order[i.status], not i.critical, i.rel.lower()))
    return items


def summarize(items):
    crit = sum(1 for i in items if i.bad and i.critical)
    other = sum(1 for i in items if i.bad and not i.critical)
    changed = sum(1 for i in items if i.status == "CHANGED")
    return crit, other, changed


def quarantine(rel):
    """Сохраняет текущую (битую/изменённую) версию, прежде чем её заменить."""
    src = abs_path(rel)
    if not os.path.isfile(src):
        return None
    dst = os.path.join(QUARANTINE_DIR, time.strftime("%Y-%m-%d_%H-%M-%S"), *rel.split("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    return dst


def repair(items, point):
    """Возвращает (восстановлено, не удалось: [(rel, причина)])."""
    restored, failed = [], []
    for it in items:
        if not it.bad:
            continue
        if not point or it.rel not in point["files"]:
            failed.append((it.rel, "нет копии в точке восстановления"))
            continue
        src = point_file(point, it.rel)
        if not os.path.isfile(src):
            failed.append((it.rel, "копия повреждена"))
            continue
        try:
            quarantine(it.rel)
            dst = abs_path(it.rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            restored.append(it.rel)
        except OSError as e:
            failed.append((it.rel, str(e)))
    if restored:
        log(f"Восстановлено файлов: {len(restored)} ({', '.join(restored)})")
    return restored, failed


def restore_all(point):
    """Полный откат к точке: перезаписывает отличающиеся файлы (старые версии — в карантин)."""
    count = 0
    for rel, digest in point["files"].items():
        src = point_file(point, rel)
        dst = abs_path(rel)
        if not os.path.isfile(src):
            continue
        if os.path.isfile(dst):
            try:
                if sha256_file(dst) == digest:
                    continue
            except OSError:
                pass
            quarantine(rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        count += 1
    log(f"Откат к точке {point['name']}: изменено файлов {count}")
    return count


def reset_settings():
    removed = []
    for path in SETTINGS_FILES:
        if os.path.isfile(path):
            try:
                os.remove(path)
                removed.append(rel_path(path))
            except OSError:
                pass
    log(f"Сброс настроек: удалено {len(removed)} файл(ов)")
    return removed


def launch_system(safe=False):
    """Возвращает None при успехе или текст ошибки."""
    main_path = os.path.join(SYSTEM_DIR, "main.py")
    if not os.path.isfile(main_path):
        return "System/main.py отсутствует — сначала восстановите файлы."
    env = dict(os.environ)
    if safe:
        env["GFENX_SAFE_MODE"] = "1"
    try:
        subprocess.Popen([sys.executable, main_path], cwd=SYSTEM_DIR, env=env)
    except OSError as e:
        return str(e)
    log("Запуск GFENX OS" + (" (безопасный режим)" if safe else ""))
    return None


def format_report(items):
    lines = []
    for it in items:
        mark = STATUS_TEXT[it.status]
        extra = f" — {it.detail}" if it.detail else ""
        if it.bad and not it.in_point:
            extra += " [копии нет]"
        lines.append(f"{mark:<22} {it.rel}{extra}")
    crit, other, changed = summarize(items)
    lines.append("")
    lines.append(f"Критичных проблем: {crit} | Прочих: {other} | Изменённых: {changed}")
    return lines


# ================================================================ мини-оболочка

TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


def tokenize(line):
    return [a or b or c for a, b, c in TOKEN_RE.findall(line) if a or b or c]


class Shell:
    """Командная строка среды восстановления. Не зависит от GUI — всё через колбэки."""

    def __init__(self, write, clear, confirm, set_prompt, boot):
        self.write, self.clear, self.confirm = write, clear, confirm
        self.set_prompt, self.boot = set_prompt, boot
        self.cwd = BASE_DIR
        self.bg = None  # устанавливает GUI: self.bg(fn, done)
        self.commands = {
            "help": self.c_help, "ver": self.c_ver, "cls": self.c_clear, "clear": self.c_clear,
            "pwd": self.c_pwd, "cd": self.c_cd, "ls": self.c_ls, "dir": self.c_ls,
            "cat": self.c_cat, "type": self.c_cat, "hash": self.c_hash,
            "copy": self.c_copy, "cp": self.c_copy, "del": self.c_del, "rm": self.c_del,
            "mkdir": self.c_mkdir, "check": self.c_check, "repair": self.c_repair,
            "point": self.c_point, "restore": self.c_restore, "reset": self.c_reset,
            "pycheck": self.c_pycheck, "trace": self.c_trace, "log": self.c_log,
            "safe": self.c_safe, "boot": self.c_boot, "exit": self.c_exit,
        }
        self.exit_requested = False

    def w(self, text=""):
        self.write(text + "\n")

    def prompt_text(self):
        rel = rel_path(self.cwd)
        return f"X:\\{'' if rel == '.' else rel.replace('/', chr(92))}> "

    def resolve(self, target):
        if target.startswith(("/", "\\")):
            path = os.path.join(BASE_DIR, target.lstrip("/\\"))
        else:
            path = os.path.join(self.cwd, target)
        path = os.path.abspath(path)
        base = os.path.normcase(os.path.realpath(BASE_DIR))
        real = os.path.normcase(os.path.realpath(path))
        try:
            return path if os.path.commonpath([base, real]) == base else None
        except ValueError:
            return None

    def in_recovery(self, path):
        rec = os.path.normcase(os.path.realpath(RECOVERY_DIR))
        real = os.path.normcase(os.path.realpath(path))
        try:
            return os.path.commonpath([rec, real]) == rec
        except ValueError:
            return False

    def run(self, line):
        tokens = tokenize(line)
        if not tokens:
            return
        cmd, args = tokens[0].lower(), tokens[1:]
        handler = self.commands.get(cmd)
        if handler is None:
            self.w(f"'{cmd}' не является командой. Введите help.")
            return
        try:
            handler(args)
        except Exception as e:
            self.w(f"Ошибка: {type(e).__name__}: {e}")
        self.set_prompt(self.prompt_text())

    # --- справка
    def c_help(self, args):
        rows = [
            ("check", "проверить целостность, показать чего не хватает"),
            ("repair", "восстановить битые/отсутствующие файлы из точки"),
            ("point create [метка]", "создать точку восстановления"),
            ("point list", "список точек"),
            ("restore [имя|latest]", "полный откат к точке (без имени — список)"),
            ("reset", "сбросить настройки (тема, обои, автозапуск)"),
            ("pycheck [файл]", "проверить синтаксис Python-файла"),
            ("trace <модуль>", "проверить импорт модуля и показать ошибку"),
            ("log [N]", "последние записи журнала восстановления"),
            ("boot / safe", "запустить GFENX OS / в безопасном режиме"),
            ("ls, cd, pwd, cat", "просмотр файлов (только внутри GFENXOSPYTHON)"),
            ("hash <файл>", "SHA-256 файла"),
            ("copy [-f] <а> <б>", "копировать файл"),
            ("del <файл>, mkdir", "удалить файл / создать папку"),
            ("cls, ver, exit", "очистить экран, версия, назад в меню"),
        ]
        for name, desc in rows:
            self.w(f"  {name:<24} {desc}")

    def c_ver(self, args):
        self.w(f"GFENXOS Recovery Center {VERSION}  (корень: {BASE_DIR})")

    def c_clear(self, args):
        self.clear()

    def c_exit(self, args):
        self.exit_requested = True

    # --- файлы
    def c_pwd(self, args):
        self.w(self.cwd)

    def c_cd(self, args):
        if not args:
            self.cwd = BASE_DIR
            return
        path = self.resolve(args[0])
        if not path:
            self.w("Доступ запрещён (за пределами GFENXOSPYTHON).")
        elif not os.path.isdir(path):
            self.w("Путь не найден.")
        else:
            self.cwd = path

    def c_ls(self, args):
        path = self.resolve(args[0]) if args else self.cwd
        if not path or not os.path.isdir(path):
            self.w("Путь не найден или доступ запрещён.")
            return
        with os.scandir(path) as it:
            entries = sorted(it, key=lambda e: (not e.is_dir(), e.name.lower()))
        for e in entries:
            if e.is_dir():
                self.w(f"  <DIR>        {e.name}")
            else:
                try:
                    size = e.stat().st_size
                except OSError:
                    size = 0
                self.w(f"  {size:>10}   {e.name}")
        if not entries:
            self.w("  (пусто)")

    def file_arg(self, args, usage):
        if not args:
            self.w(f"Использование: {usage}")
            return None
        path = self.resolve(args[0])
        if not path or not os.path.isfile(path):
            self.w("Файл не найден или доступ запрещён.")
            return None
        return path

    def c_cat(self, args):
        path = self.file_arg(args, "cat <файл>")
        if not path:
            return
        with open(path, "rb") as f:
            raw = f.read(200_000)
        if b"\x00" in raw[:4096]:
            self.w("Бинарный файл.")
            return
        for enc in ("utf-8-sig", "cp1251"):
            try:
                self.w(raw.decode(enc).rstrip("\n"))
                break
            except UnicodeDecodeError:
                continue
        else:
            self.w(raw.decode("latin-1"))

    def c_hash(self, args):
        path = self.file_arg(args, "hash <файл>")
        if path:
            self.w(sha256_file(path))

    def c_copy(self, args):
        force = "-f" in args
        rest = [a for a in args if a != "-f"]
        if len(rest) != 2:
            self.w("Использование: copy [-f] <откуда> <куда>")
            return
        src, dst = self.resolve(rest[0]), self.resolve(rest[1])
        if not src or not dst or not os.path.isfile(src):
            self.w("Файл не найден или доступ запрещён.")
            return
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src))
        if self.in_recovery(dst):
            self.w("Папка Recovery защищена.")
            return
        if os.path.exists(dst) and not force:
            self.w("Файл уже существует (используйте -f).")
            return
        shutil.copy2(src, dst)
        self.w("Скопировано.")

    def c_del(self, args):
        path = self.file_arg(args, "del <файл>")
        if not path:
            return
        if self.in_recovery(path):
            self.w("Папка Recovery защищена.")
            return
        if not self.confirm(f"Удалить файл {rel_path(path)}?"):
            return
        quarantine(rel_path(path))  # копия в карантин на случай ошибки
        os.remove(path)
        self.w("Удалено (копия сохранена в Recovery/quarantine).")

    def c_mkdir(self, args):
        if not args:
            self.w("Использование: mkdir <папка>")
            return
        path = self.resolve(args[0])
        if not path or self.in_recovery(path):
            self.w("Доступ запрещён.")
            return
        os.makedirs(path, exist_ok=True)
        self.w("Готово.")

    # --- восстановление
    def c_check(self, args):
        items = scan_files()
        point = latest_point()
        self.w(f"Точка восстановления: {point['name'] if point else 'нет'}")
        for line in format_report(items):
            self.w(line)
        missing = [i.rel for i in items if i.bad and not i.in_point]
        if missing:
            self.w("Нет копии для: " + ", ".join(missing))
        if not point:
            self.w("Совет: когда система исправна, выполните 'point create'.")

    def c_repair(self, args):
        items = scan_files()
        bad = [i for i in items if i.bad]
        if not bad:
            self.w("Проблем не найдено.")
            return
        point = latest_point()
        restored, failed = repair(items, point)
        for rel in restored:
            self.w(f"  ✔ восстановлен {rel}")
        for rel, why in failed:
            self.w(f"  ✖ {rel}: {why}")
        self.w(f"Итого: восстановлено {len(restored)}, не удалось {len(failed)}.")

    def c_point(self, args):
        sub = args[0].lower() if args else "list"
        if sub == "create":
            label = " ".join(args[1:]) or "Вручную"
            crit, other, _ = summarize(scan_files())
            if crit or other:
                if not self.confirm("В системе есть проблемы — точка сохранит и их. Продолжить?"):
                    return
            name, count = create_point(label)
            self.w(f"Создана точка {name}: {count} файлов.")
        elif sub == "list":
            points = list_points()
            if not points:
                self.w("Точек восстановления нет.")
            for p in points:
                self.w(f"  {p['name']}  {p['created']}  файлов: {len(p['files']):<3} {p['label']}")
        else:
            self.w("Использование: point create [метка] | point list")

    def c_restore(self, args):
        points = list_points()
        if not args:
            self.c_point(["list"])
            self.w("Использование: restore <имя|latest>")
            return
        if not points:
            self.w("Точек восстановления нет.")
            return
        point = points[0] if args[0] == "latest" else next((p for p in points if p["name"] == args[0]), None)
        if not point:
            self.w("Точка не найдена.")
            return
        if not self.confirm(f"Откатить файлы к точке {point['name']}?\nИзменённые файлы будут заменены "
                            "(старые версии сохранятся в Recovery/quarantine)."):
            return
        self.w(f"Откат завершён, заменено файлов: {restore_all(point)}.")

    def c_reset(self, args):
        if not self.confirm("Сбросить настройки (тема, обои, автозапуск, размер иконок)?"):
            return
        removed = reset_settings()
        self.w(f"Удалено файлов настроек: {len(removed)}. При следующем запуске — значения по умолчанию.")

    def c_pycheck(self, args):
        if args:
            path = self.file_arg(args, "pycheck <файл>")
            if path:
                err = check_python(path)
                self.w("OK: ошибок синтаксиса нет." if err is None else f"Ошибка: {err}")
            return
        found = False
        for it in scan_files(point=None):
            if it.status == "SYNTAX":
                self.w(f"  ✖ {it.rel}: {it.detail}")
                found = True
        if not found:
            self.w("Ошибок синтаксиса не найдено.")

    def c_trace(self, args):
        if not args or not re.fullmatch(r"[A-Za-z_][\w.]*", args[0]):
            self.w("Использование: trace <модуль>   например: trace System.settings")
            return
        module = args[0]
        if module.split(".")[-1] == "main":
            self.w("main запускает окно ОС — проверьте его через 'pycheck System/main.py'.")
            return
        self.w(f"Импорт {module}...")

        def work():
            env = dict(os.environ, PYTHONPATH=BASE_DIR)
            code = "import importlib,sys; importlib.import_module(sys.argv[1])"
            p = subprocess.run([sys.executable, "-c", code, module], cwd=BASE_DIR, env=env,
                               capture_output=True, text=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return p.returncode, (p.stderr or "").strip()

        def done(kind, value):
            if kind != "ok":
                self.w(f"Не удалось проверить: {value}")
            elif value[0] == 0:
                self.w("✔ Модуль импортируется без ошибок.")
            else:
                self.w(value[1][-1500:])

        if self.bg:
            self.bg(work, done)
        else:
            try:
                done("ok", work())
            except Exception as e:
                done("err", e)

    def c_log(self, args):
        try:
            n = int(args[0]) if args else 20
        except ValueError:
            n = 20
        try:
            with open(LOG_FILE, encoding="utf-8") as f:
                lines = f.read().splitlines()[-n:]
        except OSError:
            lines = []
        for line in lines or ["Журнал пуст."]:
            self.w(line)

    def c_safe(self, args):
        self.boot(True)

    def c_boot(self, args):
        self.boot(False)


# ================================================================ GUI

BG = "#12355b"
TILE = "#1f5c99"
TILE_HOVER = "#2a74bb"
MUTED = "#b8d0e8"
OK_COLOR, BAD_COLOR, WARN_COLOR = "#7ddc8a", "#ff8a8a", "#ffd36b"
FONT = "Segoe UI"


class RecoveryApp:
    def __init__(self, root):
        self.root = root
        root.title("GFENX OS — Среда восстановления")
        w, h = 1000, 680
        root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")
        root.configure(bg=BG)
        root.minsize(820, 560)
        root.bind("<F11>", lambda e: root.attributes("-fullscreen", not root.attributes("-fullscreen")))
        root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))

        self.results = queue.Queue()
        self.pages = {}
        self.current = None
        self.on_show = {}
        self.history = []
        self.hist_idx = 0

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Rec.Treeview", background="#0e2a49", foreground="white",
                        fieldbackground="#0e2a49", rowheight=26, font=(FONT, 10), borderwidth=0)
        style.configure("Rec.Treeview.Heading", background="#1b4a7a", foreground="white",
                        font=(FONT, 10, "bold"))
        style.map("Rec.Treeview", background=[("selected", "#2a74bb")])

        tk.Label(root, text="GFENX OS  •  Среда восстановления", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(anchor="w", padx=24, pady=(14, 0))
        self.container = tk.Frame(root, bg=BG)
        self.container.pack(fill="both", expand=True, padx=24, pady=8)

        self.build_home()
        self.build_tools()
        self.build_integrity()
        self.build_points()
        self.build_cmd()
        self.show("home")
        self.poll()

    # ---- общее
    def poll(self):
        try:
            while True:
                done, kind, value = self.results.get_nowait()
                done(kind, value)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def run_bg(self, work, done):
        def worker():
            try:
                res = ("ok", work())
            except Exception as e:
                res = ("err", e)
            self.results.put((done, *res))
        threading.Thread(target=worker, daemon=True).start()

    def page(self, name, title, back="home"):
        f = tk.Frame(self.container, bg=BG)
        self.pages[name] = f
        head = tk.Frame(f, bg=BG)
        head.pack(fill="x", pady=(0, 10))
        if back:
            tk.Button(head, text="←", font=(FONT, 14), bg=TILE, fg="white", relief="flat", width=3,
                      activebackground=TILE_HOVER, activeforeground="white", cursor="hand2",
                      command=lambda: self.show(back)).pack(side="left", padx=(0, 12))
        tk.Label(head, text=title, bg=BG, fg="white", font=(FONT, 22)).pack(side="left")
        return f

    def show(self, name):
        if self.current:
            self.pages[self.current].pack_forget()
        self.current = name
        self.pages[name].pack(fill="both", expand=True)
        hook = self.on_show.get(name)
        if hook:
            hook()

    def tile(self, parent, icon, title, desc, command):
        f = tk.Frame(parent, bg=TILE, cursor="hand2", padx=16, pady=12)
        ic = tk.Label(f, text=icon, font=("Segoe UI Emoji", 22), bg=TILE, fg="white", width=2)
        ic.pack(side="left")
        box = tk.Frame(f, bg=TILE)
        box.pack(side="left", fill="x", expand=True, padx=(8, 0))
        t = tk.Label(box, text=title, font=(FONT, 13, "bold"), bg=TILE, fg="white", anchor="w")
        t.pack(fill="x")
        d = tk.Label(box, text=desc, font=(FONT, 9), bg=TILE, fg=MUTED, anchor="w", justify="left")
        d.pack(fill="x")
        widgets = (f, ic, box, t, d)

        def paint(color):
            for w in widgets:
                w.configure(bg=color)

        for w in widgets:
            w.bind("<Enter>", lambda e: paint(TILE_HOVER))
            w.bind("<Leave>", lambda e: paint(TILE))
            w.bind("<Button-1>", lambda e: command())
        return f

    def button(self, parent, text, command, color=TILE, **kw):
        return tk.Button(parent, text=text, command=command, bg=color, fg="white", relief="flat",
                         font=(FONT, 10), padx=14, pady=6, activebackground=TILE_HOVER,
                         activeforeground="white", cursor="hand2", **kw)

    # ---- главное меню
    def build_home(self):
        f = self.page("home", "Выберите действие", back=None)
        col = tk.Frame(f, bg=BG)
        col.pack(anchor="w", pady=10)
        for icon, title, desc, cmd in (
            ("▶", "Продолжить", "Выйти и запустить GFENX OS", lambda: self.boot(False)),
            ("🔧", "Устранение неполадок", "Проверка, восстановление, командная строка, сброс", lambda: self.show("tools")),
            ("⏻", "Выключить компьютер", "Закрыть среду восстановления", self.shutdown),
        ):
            self.tile(col, icon, title, desc, cmd).pack(fill="x", pady=6, ipadx=120)

    def shutdown(self):
        if messagebox.askyesno("Выключение", "Закрыть среду восстановления?", parent=self.root):
            self.root.destroy()

    def boot(self, safe):
        crit, _, _ = summarize(scan_files())
        if crit and not messagebox.askyesno(
                "Есть критичные проблемы",
                f"Найдено критичных проблем: {crit}. Система может не запуститься.\nЗапустить всё равно?",
                parent=self.root):
            return None
        err = launch_system(safe)
        if err:
            messagebox.showerror("Не удалось запустить", err, parent=self.root)
            return err
        self.root.destroy()
        return None

    # ---- устранение неполадок
    def build_tools(self):
        f = self.page("tools", "Устранение неполадок")
        grid = tk.Frame(f, bg=BG)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure((0, 1), weight=1, uniform="c")
        items = (
            ("🔍", "Проверка целостности", "Что отсутствует, пусто или сломано", lambda: self.show("integrity")),
            ("🛠", "Восстановить файлы", "Вернуть недостающее из точки", self.quick_repair),
            ("🕘", "Точки восстановления", "Создать, откатить, удалить", lambda: self.show("points")),
            ("⌨", "Командная строка", "Консоль среды восстановления", lambda: self.show("cmd")),
            ("🛡", "Безопасный режим", "Запуск ОС без автозапуска и тем", lambda: self.boot(True)),
            ("♻", "Сбросить настройки", "Тема, обои, автозапуск, иконки", self.reset_settings),
        )
        for i, (icon, title, desc, cmd) in enumerate(items):
            self.tile(grid, icon, title, desc, cmd).grid(row=i // 2, column=i % 2, sticky="ew",
                                                          padx=6, pady=6)

    def reset_settings(self):
        if messagebox.askyesno("Сброс настроек", "Сбросить тему, обои, автозапуск и размер иконок "
                               "к значениям по умолчанию?", parent=self.root):
            removed = reset_settings()
            messagebox.showinfo("Готово", f"Удалено файлов настроек: {len(removed)}.", parent=self.root)

    def quick_repair(self):
        self.show("integrity")
        self.do_repair()

    # ---- проверка целостности
    def build_integrity(self):
        f = self.page("integrity", "Проверка целостности", back="tools")
        self.int_summary = tk.Label(f, text="", bg=BG, fg=MUTED, font=(FONT, 11), anchor="w", justify="left")
        self.int_summary.pack(fill="x")

        wrap = tk.Frame(f, bg=BG)
        wrap.pack(fill="both", expand=True, pady=8)
        cols = ("file", "kind", "status", "detail")
        self.int_tree = ttk.Treeview(wrap, columns=cols, show="headings", style="Rec.Treeview",
                                     selectmode="browse")
        for col, text, width, anchor in (("file", "Файл", 230, "w"), ("kind", "Тип", 100, "w"),
                                         ("status", "Состояние", 170, "w"), ("detail", "Сведения", 380, "w")):
            self.int_tree.heading(col, text=text)
            self.int_tree.column(col, width=width, anchor=anchor)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.int_tree.yview)
        self.int_tree.configure(yscrollcommand=vsb.set)
        self.int_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.int_tree.tag_configure("bad", foreground=BAD_COLOR)
        self.int_tree.tag_configure("warn", foreground=WARN_COLOR)
        self.int_tree.tag_configure("ok", foreground=OK_COLOR)

        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x")
        self.button(bar, "🔄 Проверить снова", self.refresh_integrity).pack(side="left", padx=(0, 8))
        self.button(bar, "🛠 Восстановить найденное", self.do_repair).pack(side="left", padx=(0, 8))
        self.on_show["integrity"] = self.refresh_integrity

    def refresh_integrity(self):
        items = scan_files()
        self.int_items = items
        point = latest_point()
        self.int_tree.delete(*self.int_tree.get_children())
        for it in items:
            tag = "bad" if it.bad else ("warn" if it.status == "CHANGED" else "ok")
            detail = it.detail + (" • копии нет" if it.bad and not it.in_point else "")
            self.int_tree.insert("", "end", values=(it.rel, it.kind, STATUS_TEXT[it.status], detail),
                                 tags=(tag,))
        crit, other, changed = summarize(items)
        missing = [i.rel for i in items if i.bad and not i.in_point]
        text = f"Критичных проблем: {crit}   Прочих: {other}   Изменённых после точки: {changed}\n"
        if point:
            text += f"Точка восстановления: {point['created']}"
        else:
            text += "Точек восстановления нет — создайте точку, пока система исправна."
        if missing:
            text += f"\nНевозможно восстановить (нет копии): {', '.join(missing)}"
        self.int_summary.config(text=text, fg=BAD_COLOR if crit else (WARN_COLOR if other else OK_COLOR))

    def do_repair(self):
        items = scan_files()
        bad = [i for i in items if i.bad]
        if not bad:
            messagebox.showinfo("Восстановление", "Проблем не найдено.", parent=self.root)
            self.refresh_integrity()
            return
        point = latest_point()
        fixable = [i.rel for i in bad if i.repairable]
        lost = [i.rel for i in bad if not i.repairable]
        if not fixable:
            messagebox.showwarning("Восстановление", "Восстановить нечем: нет копий для\n" + "\n".join(lost),
                                   parent=self.root)
            return
        msg = f"Будут восстановлены из точки {point['name']}:\n" + "\n".join(fixable)
        if lost:
            msg += "\n\nНельзя восстановить (нет копии):\n" + "\n".join(lost)
        if not messagebox.askyesno("Восстановить файлы?", msg + "\n\nПродолжить?", parent=self.root):
            return
        restored, failed = repair(items, point)
        text = f"Восстановлено файлов: {len(restored)}."
        if failed:
            text += "\nНе удалось:\n" + "\n".join(f"{r}: {w}" for r, w in failed)
        messagebox.showinfo("Восстановление", text, parent=self.root)
        self.refresh_integrity()

    # ---- точки восстановления
    def build_points(self):
        f = self.page("points", "Точки восстановления", back="tools")
        tk.Label(f, text="Точка хранит копию всех .py-файлов System и Apps. Максимум "
                 f"{MAX_POINTS} точек, старые удаляются.", bg=BG, fg=MUTED, font=(FONT, 10),
                 anchor="w").pack(fill="x")
        wrap = tk.Frame(f, bg=BG)
        wrap.pack(fill="both", expand=True, pady=8)
        self.pt_tree = ttk.Treeview(wrap, columns=("name", "files", "label"), show="headings",
                                    style="Rec.Treeview", selectmode="browse")
        for col, text, width in (("name", "Дата и время", 240), ("files", "Файлов", 90), ("label", "Метка", 400)):
            self.pt_tree.heading(col, text=text)
            self.pt_tree.column(col, width=width, anchor="w")
        self.pt_tree.pack(side="left", fill="both", expand=True)
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x")
        self.button(bar, "➕ Создать точку", self.make_point).pack(side="left", padx=(0, 8))
        self.button(bar, "⏪ Откатить к выбранной", self.rollback).pack(side="left", padx=(0, 8))
        self.button(bar, "🗑 Удалить", self.remove_point, color="#8b2b2b").pack(side="left")
        self.on_show["points"] = self.refresh_points

    def refresh_points(self):
        self.pt_tree.delete(*self.pt_tree.get_children())
        for p in list_points():
            self.pt_tree.insert("", "end", iid=p["name"], values=(p["created"], len(p["files"]), p["label"]))

    def selected_point(self):
        sel = self.pt_tree.selection()
        if not sel:
            messagebox.showinfo("Точки восстановления", "Выберите точку в списке.", parent=self.root)
            return None
        return next((p for p in list_points() if p["name"] == sel[0]), None)

    def make_point(self):
        crit, other, _ = summarize(scan_files())
        if (crit or other) and not messagebox.askyesno(
                "В системе есть проблемы", "Точка сохранит и сломанные файлы.\nВсё равно создать?",
                parent=self.root):
            return
        try:
            name, count = create_point("Вручную")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e), parent=self.root)
            return
        messagebox.showinfo("Готово", f"Точка {name} создана ({count} файлов).", parent=self.root)
        self.refresh_points()

    def rollback(self):
        p = self.selected_point()
        if p and messagebox.askyesno(
                "Откат", f"Откатить файлы к точке {p['name']}?\nИзменённые файлы будут заменены, "
                "старые версии сохранятся в Recovery/quarantine.", parent=self.root):
            count = restore_all(p)
            messagebox.showinfo("Готово", f"Заменено файлов: {count}.", parent=self.root)

    def remove_point(self):
        p = self.selected_point()
        if p and messagebox.askyesno("Удаление", f"Удалить точку {p['name']}?", parent=self.root):
            delete_point(p["name"])
            self.refresh_points()

    # ---- командная строка
    def build_cmd(self):
        f = self.page("cmd", "Командная строка", back="tools")
        self.term = scrolledtext.ScrolledText(f, bg="#0c0c0c", fg="#cccccc", font=("Consolas", 11),
                                              insertbackground="white", relief="flat", state="disabled",
                                              wrap="word")
        self.term.pack(fill="both", expand=True)
        row = tk.Frame(f, bg="#0c0c0c")
        row.pack(fill="x")
        self.prompt = tk.Label(row, text="", bg="#0c0c0c", fg="#cccccc", font=("Consolas", 11))
        self.prompt.pack(side="left")
        self.entry = tk.Entry(row, bg="#0c0c0c", fg="white", insertbackground="white",
                              font=("Consolas", 11), relief="flat")
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)

        self.shell = Shell(self.term_write, self.term_clear,
                           lambda text: messagebox.askyesno("Подтверждение", text, parent=self.root),
                           self.set_prompt_text, self.boot)
        self.shell.bg = self.run_bg
        self.entry.bind("<Return>", self.term_enter)
        self.entry.bind("<Up>", lambda e: self.term_hist(-1))
        self.entry.bind("<Down>", lambda e: self.term_hist(1))
        self.entry.bind("<Tab>", self.term_tab)
        self.term.bind("<ButtonRelease-1>", lambda e: None if self.term.tag_ranges("sel") else self.entry.focus_set())
        self.on_show["cmd"] = self.entry.focus_set
        self.term_write(f"GFENX Recovery Center {VERSION}\nВведите help для списка команд.\n\n")
        self.prompt.config(text=self.shell.prompt_text())

    def set_prompt_text(self, text):
        try:
            self.prompt.config(text=text)
        except tk.TclError:  # окно уже закрыто (например, после boot)
            pass

    def term_write(self, text):
        self.term.configure(state="normal")
        self.term.insert("end", text)
        if int(self.term.index("end-1c").split(".")[0]) > 2000:
            self.term.delete("1.0", "500.0")
        self.term.configure(state="disabled")
        self.term.see("end")

    def term_clear(self):
        self.term.configure(state="normal")
        self.term.delete("1.0", "end")
        self.term.configure(state="disabled")

    def term_enter(self, event):
        line = self.entry.get().strip()
        self.entry.delete(0, "end")
        if not line:
            return
        self.history.append(line)
        self.hist_idx = len(self.history)
        self.term_write(self.prompt.cget("text") + line + "\n")
        self.shell.run(line)
        if self.shell.exit_requested:
            self.shell.exit_requested = False
            self.show("tools")

    def term_hist(self, step):
        if not self.history:
            return "break"
        self.hist_idx = max(0, min(len(self.history), self.hist_idx + step))
        self.entry.delete(0, "end")
        if self.hist_idx < len(self.history):
            self.entry.insert(0, self.history[self.hist_idx])
        return "break"

    def term_tab(self, event):
        text = self.entry.get()
        if " " not in text:
            names = sorted(c for c in self.shell.commands if c.startswith(text.lower()))
            if len(names) == 1:
                self.entry.delete(0, "end")
                self.entry.insert(0, names[0] + " ")
            elif names:
                self.term_write("\n" + "  ".join(names) + "\n")
        return "break"


# ================================================================ точка входа

def cli_check():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    items = scan_files()
    print("\n".join(format_report(items)))
    return 1 if summarize(items)[0] else 0


def cli_snapshot():
    items = scan_files()
    if any(i.bad for i in items):
        print("Снимок не создан: в системе есть проблемы.")
        return 1
    name, count = create_point("Автоматически")
    print(f"Создана точка {name} ({count} файлов).")
    return 0


def main():
    args = sys.argv[1:]
    if "--check" in args:
        sys.exit(cli_check())
    if "--snapshot" in args:
        sys.exit(cli_snapshot())
    root = tk.Tk()
    RecoveryApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()