"""GFENX OS — загрузчик (YSO Loader).

Что делает:
  1. проверяет целостность системы (через Центр восстановления, а если его нет — своей проверкой);
  2. при критичных проблемах или нескольких неудачных запусках подряд открывает среду восстановления;
  3. запускает ядро (System/main.py) и следит, что оно не упало сразу после старта;
  4. при первой удачной загрузке сам создаёт точку восстановления.

Клавиши во время загрузки:  F8 — среда восстановления,  F9 — безопасный режим.
Параметры запуска:  --recovery   --safe   --skip-check   --console   --help
"""
import ctypes
import json
import os
import platform
import subprocess
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field
from functools import lru_cache
from tkinter import messagebox

try:
    import winreg
except ImportError:
    winreg = None

# ---------------------------------------------------------------- пути и настройки

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

SYSTEM_DIR = os.path.join(BASE_DIR, "System")
MAIN_PATH = os.path.join(SYSTEM_DIR, "main.py")
RECOVERY_SCRIPT = os.path.join(BASE_DIR, "recover_center.py")
RECOVERY_DIR = os.path.join(BASE_DIR, "Recovery")          # общая папка с Центром восстановления
BOOT_STATE_FILE = os.path.join(RECOVERY_DIR, "boot_state.json")
BOOT_LOG_FILE = os.path.join(RECOVERY_DIR, "boot.log")
LAST_BOOT_LOG = os.path.join(RECOVERY_DIR, "last_boot.log")  # stderr последнего запуска ядра

OS_VERSION = "GFENXOS V.1.0.23"
KERNEL_VERSION = "GFENXOS Kernel V.1.0.12"

BOOT_HOLD_MS = 1200         # сколько показывать подсказку про F8/F9 перед проверкой
SUCCESS_WINDOW_SEC = 6.0    # ядро, прожившее столько секунд, считается запущенным успешно
MAX_FAILED_BOOTS = 2        # столько неудач подряд — и загрузчик сам открывает восстановление

REQUIRED_PATHS = [
    os.path.join("System", "main.py"),
    os.path.join("System", "errors.py"),
    os.path.join("System", "notepad.py"),
    os.path.join("System", "explorer.py"),
    os.path.join("System", "settings.py"),
    os.path.join("System", "task_manager.py"),
]

USAGE = """Использование: python YSO_Loader.py [параметры]
  --recovery     сразу открыть среду восстановления
  --safe         запустить ОС в безопасном режиме
  --skip-check   пропустить проверку целостности (для отладки)
  --console      не перехватывать stderr ядра: ошибки идут прямо в терминал
  --help         эта справка"""


# ---------------------------------------------------------------- журнал

def boot_log(message):
    """Пишет в Recovery/boot.log и в консоль (видно в терминале VS Code)."""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(f"[boot] {message}", flush=True)
    try:
        os.makedirs(RECOVERY_DIR, exist_ok=True)
        with open(BOOT_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- мягкие импорты
# Загрузчик обязан работать, даже если errors.py или Центр восстановления пропали/сломаны.

try:
    from System.errors import show_kernel_red_sim
except Exception as _err:
    show_kernel_red_sim = None
    print(f"[boot] System.errors недоступен: {_err!r}", flush=True)

try:
    import recover_center as rc
except Exception as _err:
    rc = None
    print(f"[boot] recover_center недоступен: {_err!r}", flush=True)


# ---------------------------------------------------------------- состояние загрузок

def load_boot_state():
    state = {"failed_boots": 0, "last_failure": None, "last_success": None}
    try:
        with open(BOOT_STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            state.update(data)
    except (OSError, ValueError):
        pass
    return state


def save_boot_state(state):
    try:
        os.makedirs(RECOVERY_DIR, exist_ok=True)
        tmp = BOOT_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, BOOT_STATE_FILE)   # атомарно: файл не повредится при сбое
    except OSError:
        pass


def record_failure(code, tail):
    state = load_boot_state()
    state["failed_boots"] = int(state.get("failed_boots") or 0) + 1
    state["last_failure"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "code": code, "tail": tail}
    save_boot_state(state)
    return state["failed_boots"]


def record_success():
    state = load_boot_state()
    state["failed_boots"] = 0
    state["last_success"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_boot_state(state)


def reset_failed_boots():
    """Вызывается при передаче управления восстановлению, чтобы не зациклиться на нём."""
    state = load_boot_state()
    state["failed_boots"] = 0
    save_boot_state(state)


# ---------------------------------------------------------------- проверка целостности

@dataclass
class BootCheck:
    critical: list = field(default_factory=list)   # [(файл, описание)] — с этим ОС не запустится
    warnings: list = field(default_factory=list)   # необязательные файлы
    engine: str = "basic"                          # кто проверял: recovery-center / basic

    @property
    def clean(self):
        return not self.critical and not self.warnings


def check_integrity(base_dir, required_paths):
    """Старый интерфейс: список отсутствующих файлов."""
    missing = []
    for rel_path in required_paths:
        full_path = os.path.join(base_dir, rel_path)
        if not os.path.exists(full_path):
            missing.append(rel_path)
    return missing


def _syntax_error(path):
    try:
        with open(path, "rb") as f:
            compile(f.read(), path, "exec", dont_inherit=True)
    except SyntaxError as e:
        return f"ошибка синтаксиса, строка {e.lineno}"
    except (ValueError, MemoryError, RecursionError):
        return "файл повреждён"
    except OSError:
        return "файл не читается"
    return None


def _basic_check():
    result = BootCheck(engine="basic")
    for rel in REQUIRED_PATHS:
        full = os.path.join(BASE_DIR, rel)
        if not os.path.isfile(full):
            result.critical.append((rel.replace("\\", "/"), "файл не найден"))
        elif os.path.getsize(full) == 0:
            result.critical.append((rel.replace("\\", "/"), "пустой файл"))
        else:
            err = _syntax_error(full)
            if err:
                result.critical.append((rel.replace("\\", "/"), err))
    return result


def run_integrity_check():
    """Использует Центр восстановления (хеши, синтаксис, точки); без него — своя проверка."""
    if rc is not None:
        try:
            result = BootCheck(engine="recovery-center")
            for item in rc.scan_files():
                if not item.bad:
                    continue
                text = item.detail or rc.STATUS_TEXT.get(item.status, item.status)
                (result.critical if item.critical else result.warnings).append((item.rel, text))
            return result
        except Exception as e:
            boot_log(f"Центр восстановления не смог проверить систему ({e!r}), использую базовую проверку")
    return _basic_check()


# ---------------------------------------------------------------- сведения о системе

@lru_cache(maxsize=1)
def _get_cpu_name() -> str:
    if winreg is not None:
        try:
            key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if val and str(val).strip():
                    return " ".join(str(val).split())
        except Exception:
            pass
    return platform.processor() or "Unknown CPU"


def _get_memory_mib() -> tuple[int, int]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_mib = int(stat.ullTotalPhys // (1024 * 1024))
            used_mib = int((stat.ullTotalPhys - stat.ullAvailPhys) // (1024 * 1024))
            return used_mib, total_mib
    except Exception:
        pass
    return 0, 0


@lru_cache(maxsize=1)
def _get_gpu_names() -> tuple:
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ' | '",
        ]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or "").strip()
        if out:
            return tuple(g.strip() for g in out.split("|") if g.strip())
    except Exception:
        pass
    return ("Unknown GPU",)


def collect_real_specs(widget=None) -> dict[str, str]:
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    host = os.environ.get("COMPUTERNAME") or platform.node() or "pc"
    gpus = _get_gpu_names()
    used_mib, total_mib = _get_memory_mib()

    res_str = "Unknown"
    if widget is not None:
        try:
            res_str = f"{widget.winfo_screenwidth()}x{widget.winfo_screenheight()}"
        except Exception:
            pass

    mem_str = f"{used_mib}MiB / {total_mib}MiB" if total_mib > 0 else "Unknown"

    return {
        "user_host": f"{user}@{host}",
        "OS": OS_VERSION,
        "Host": host,
        "Kernel": KERNEL_VERSION,
        "Resolution": res_str,
        "Python": platform.python_version(),
        "CPU": _get_cpu_name(),
        "GPU": gpus[0] if len(gpus) == 1 else ", ".join(gpus),
        "Memory": mem_str,
    }


def format_neofetch_text(widget=None) -> str:
    specs = collect_real_specs(widget)

    art_lines = [
        "       /\\       ",
        "      /  \\      ",
        "     / /\\ \\     ",
        "    / ____ \\    ",
        "   /_/    \\_\\   ",
        "  GFENX OS        ",
    ]

    info_lines = [
        specs["user_host"],
        "-" * len(specs["user_host"]),
        f"OS: {specs['OS']}",
        f"Host: {specs['Host']}",
        f"Kernel: {specs['Kernel']}",
        f"Resolution: {specs['Resolution']}",
        f"Python: {specs['Python']}",
        f"CPU: {specs['CPU']}",
        f"GPU: {specs['GPU']}",
        f"Memory: {specs['Memory']}",
    ]

    rows = max(len(art_lines), len(info_lines))
    pad_w = len(art_lines[0])
    out = []
    for i in range(rows):
        left = art_lines[i] if i < len(art_lines) else " " * pad_w
        right = info_lines[i] if i < len(info_lines) else ""
        out.append(f"{left}   {right}")
    return "\n".join(out)


def print_sysinfo_vscode(widget=None):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    text = format_neofetch_text(widget)
    print(f"\n{text}\n", flush=True)


def open_neofetch_window(parent):
    text = format_neofetch_text(parent)

    top = tk.Toplevel(parent)
    top.title("GFENX OS — System Fetch")
    top.configure(bg="#121212")
    top.geometry("760x320")

    txt = tk.Text(
        top,
        bg="#121212",
        fg="#e5e5e5",
        font=("Consolas", 11),
        relief="flat",
        bd=0,
        highlightthickness=0,
        wrap="none",
    )
    txt.pack(fill="both", expand=True, padx=16, pady=16)
    txt.insert("1.0", text)
    txt.configure(state="disabled")


# ---------------------------------------------------------------- запуск ядра и восстановления

def read_tail(path, lines=12):
    """Последние строки лог-файла (stderr ядра)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "\n".join(f.read().strip().splitlines()[-lines:])
    except OSError:
        return ""


def launch_system(safe=False, capture=True):
    """Запускает ядро. По умолчанию stderr пишется в файл — по нему видно, почему ядро упало."""
    env = dict(os.environ)
    if safe:
        env["GFENX_SAFE_MODE"] = "1"   # main.py должен учитывать эту переменную
    err_file = None
    if capture:
        try:
            os.makedirs(RECOVERY_DIR, exist_ok=True)
            err_file = open(LAST_BOOT_LOG, "w", encoding="utf-8")
        except OSError:
            pass
    try:
        return subprocess.Popen([sys.executable, MAIN_PATH], cwd=SYSTEM_DIR, env=env, stderr=err_file)
    finally:
        if err_file:
            err_file.close()   # у дочернего процесса своя копия дескриптора


def launch_recovery(reason=""):
    if not os.path.isfile(RECOVERY_SCRIPT):
        boot_log("recover_center.py не найден — среда восстановления недоступна")
        return False
    env = dict(os.environ)
    if reason:
        env["GFENX_RECOVERY_REASON"] = reason   # Центр восстановления может показать причину
    try:
        subprocess.Popen([sys.executable, RECOVERY_SCRIPT], cwd=BASE_DIR, env=env)
    except OSError as e:
        boot_log(f"Не удалось запустить среду восстановления: {e}")
        return False
    boot_log(f"Запущена среда восстановления: {reason or 'без указания причины'}")
    return True


# ---------------------------------------------------------------- окно загрузчика

class BootLoader:
    def __init__(self, safe=False, force_recovery=False, skip_check=False, console=False):
        self.safe, self.skip_check = safe, skip_check
        self.capture = not console
        self.mode = "recovery" if force_recovery else None   # меняется клавишами F8/F9
        self.proc = None
        self.launched_at = 0.0
        self.check = None
        self.progress = self.target = 0.0

        self.root = tk.Tk()
        self.root.title("GFENX OS Bootloader")
        w, h = 450, 200
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.configure(bg="#111111")
        self.root.resizable(False, False)

        tk.Label(self.root, text="GFENX OS", font=("Consolas", 16, "bold"),
                 fg="#00ff00", bg="#111111").pack(pady=(18, 2))
        self.status = tk.Label(self.root, text="Загрузка, пожалуйста подождите...",
                               font=("Consolas", 11), fg="#00ff00", bg="#111111")
        self.status.pack(pady=4)
        self.bar = tk.Canvas(self.root, width=360, height=10, bg="#222222", highlightthickness=0)
        self.bar.pack(pady=8)
        self.fill = self.bar.create_rectangle(0, 0, 0, 10, fill="#00ff00", width=0)
        tk.Label(self.root, text="F8 — восстановление    F9 — безопасный режим",
                 font=("Consolas", 9), fg="#666666", bg="#111111").pack(pady=(6, 0))

        self.root.bind("<F8>", lambda e: self.request("recovery"))
        self.root.bind("<F9>", lambda e: self.request("safe"))
        self.root.focus_force()

    # --- оформление
    def set_status(self, text, color="#00ff00"):
        self.status.config(text=text, fg=color)

    def set_target(self, fraction):
        self.target = max(self.target, min(1.0, fraction))

    def animate(self):
        """Плавное заполнение полосы к целевому значению."""
        self.progress += (self.target - self.progress) * 0.2
        self.bar.coords(self.fill, 0, 0, int(360 * self.progress), 10)
        self.root.after(30, self.animate)

    def request(self, mode):
        """F8/F9 работают только до запуска ядра."""
        if self.proc is not None:
            return
        self.mode = mode
        self.set_status("Выбрано: " + ("среда восстановления" if mode == "recovery"
                                       else "безопасный режим"), "#ffd36b")

    # --- этапы загрузки
    def run(self):
        self.animate()
        self.set_target(0.25)
        self.root.after(BOOT_HOLD_MS, self.stage_check)
        self.root.mainloop()

    def stage_check(self):
        if self.mode == "recovery":
            self.open_recovery("запрошено вручную (F8 или --recovery)")
            return
        if self.mode == "safe":
            self.safe = True
        self.set_status("Проверка целостности системы...")
        self.set_target(0.5)
        self.root.update_idletasks()

        if self.skip_check:
            boot_log("Проверка целостности пропущена (--skip-check)")
        else:
            self.check = run_integrity_check()
            boot_log(f"Проверка ({self.check.engine}): критичных {len(self.check.critical)}, "
                     f"прочих {len(self.check.warnings)}")
            for name, why in self.check.warnings:
                boot_log(f"  предупреждение: {name} — {why}")
            if self.check.critical:
                for name, why in self.check.critical:
                    boot_log(f"  критично: {name} — {why}")
                names = ", ".join(n for n, _ in self.check.critical)
                self.set_status(f"Проблемы в системе: {len(self.check.critical)}", "#ff7b7b")
                self.root.after(1500, lambda: self.open_recovery(f"повреждены или отсутствуют: {names}"))
                return

        failed = int(load_boot_state().get("failed_boots") or 0)
        if failed >= MAX_FAILED_BOOTS and not self.safe:
            self.set_status(f"Неудачных запусков подряд: {failed}", "#ff7b7b")
            self.root.after(1500, lambda: self.open_recovery(f"неудачных запусков подряд: {failed}"))
            return
        self.stage_launch()

    def stage_launch(self):
        self.set_status("Запуск ядра" + (" (безопасный режим)..." if self.safe else "..."))
        self.set_target(0.8)
        try:
            self.proc = launch_system(self.safe, self.capture)
        except OSError as e:
            boot_log(f"Не удалось запустить ядро: {e}")
            self.handle_crash(-1, str(e))
            return
        self.launched_at = time.time()
        boot_log(f"Ядро запущено (PID {self.proc.pid}){', безопасный режим' if self.safe else ''}")
        self.monitor()

    def monitor(self):
        """Ждёт SUCCESS_WINDOW_SEC: если ядро не упало — загрузка удалась."""
        code = self.proc.poll()
        elapsed = time.time() - self.launched_at
        if code is not None:
            if code == 0:
                boot_log("Ядро завершилось штатно (код 0)")
                record_success()
                self.root.destroy()
            else:
                self.handle_crash(code, read_tail(LAST_BOOT_LOG))
        elif elapsed >= SUCCESS_WINDOW_SEC:
            self.on_success()
        else:
            self.set_target(0.8 + 0.2 * elapsed / SUCCESS_WINDOW_SEC)
            self.root.after(200, self.monitor)

    def on_success(self):
        record_success()
        self.set_status("Система запущена")
        self.set_target(1.0)
        boot_log("Загрузка успешна")
        self.auto_snapshot()
        self.root.after(400, self.root.destroy)

    def auto_snapshot(self):
        """Первая удачная загрузка → точка восстановления, чтобы было из чего восстанавливаться."""
        if rc is None or self.check is None or not self.check.clean:
            return
        try:
            if rc.latest_point() is None:
                name, count = rc.create_point("Автоматически (первая загрузка)")
                boot_log(f"Создана точка восстановления {name} ({count} файлов)")
        except Exception as e:
            boot_log(f"Не удалось создать точку восстановления: {e!r}")

    # --- сбои
    def handle_crash(self, code, tail):
        failures = record_failure(code, tail)
        boot_log(f"Ядро аварийно завершилось (код {code}), неудач подряд: {failures}")
        if tail:
            print("----- stderr ядра -----\n" + tail + "\n-----------------------", flush=True)
        self.proc = None
        self.set_status(f"Ядро упало (код {code})", "#ff7b7b")

        if failures >= MAX_FAILED_BOOTS:
            self.root.after(1200, lambda: self.open_recovery(
                f"ядро аварийно завершилось, неудач подряд: {failures} (код {code})"))
            return
        short = "\n".join(tail.splitlines()[-6:]) if tail else (
            "(вывод ошибок пуст)" if self.capture else "(ошибки выведены в консоль)")
        answer = messagebox.askyesnocancel(
            "GFENX OS",
            f"Ядро аварийно завершилось (код {code}).\n\n{short}\n\n"
            "Да — повторить запуск\nНет — открыть среду восстановления\nОтмена — выход",
            parent=self.root,
        )
        if answer is None:
            self.root.destroy()
        elif answer:
            self.progress = self.target = 0.25
            self.stage_launch()
        else:
            self.open_recovery(f"выбрано вручную после сбоя ядра (код {code})")

    def open_recovery(self, reason):
        reset_failed_boots()   # иначе после «Продолжить» в восстановлении снова попадём туда же
        if launch_recovery(reason):
            self.root.destroy()
            return
        # Центра восстановления нет — старое поведение: красный экран ядра
        names = ", ".join(n for n, _ in self.check.critical) if self.check and self.check.critical else reason
        print("Отсутствуют файлы:", names, flush=True)
        if show_kernel_red_sim is not None:
            try:
                show_kernel_red_sim(self.root)
                return
            except Exception as e:
                boot_log(f"show_kernel_red_sim завершился ошибкой: {e!r}")
        messagebox.showerror("GFENX OS", f"Система не может быть запущена.\n\n{reason}", parent=self.root)
        self.root.destroy()


def run_bootloader(safe=False, force_recovery=False, skip_check=False, console=False):
    BootLoader(safe, force_recovery, skip_check, console).run()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return
    print(f"""{OS_VERSION}
# Yarden Depending GFENXOS EDITION
Enjoy our OS!""", flush=True)
    # сведения о ПК собираются в фоне: PowerShell для GPU может занять пару секунд
    threading.Thread(target=print_sysinfo_vscode, daemon=True).start()
    run_bootloader(safe="--safe" in argv, force_recovery="--recovery" in argv,
                   skip_check="--skip-check" in argv, console="--console" in argv)


if __name__ == "__main__":
    main()