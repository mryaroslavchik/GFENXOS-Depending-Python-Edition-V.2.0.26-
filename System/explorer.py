import os
from pathlib import Path
import shutil
import tkinter as tk
from tkinter import messagebox, simpledialog

FALLBACK_ROOT = Path(r"C:\GFENXOSPYTHON")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ROOT_PATH = PROJECT_ROOT if PROJECT_ROOT.exists() else FALLBACK_ROOT


def open_explorer(create_window, apply_wallpaper_func, open_notepad_func):
    win = create_window("Проводник", 580, 480)
    if not win:
        return

    current_path = [ROOT_PATH.resolve()]

    # --- НАСТРОЙКИ БЕЗОПАСНОСТИ ---
    PROTECTED_FOLDERS = {"System"}
    TRUSTED_PASSWORD = "trusted*"
    is_trusted = [False]

    path_label = tk.Label(
        win,
        text=f"Папка: {current_path[0]}",
        font=("Arial", 10, "bold"),
        fg="#333",
    )
    path_label.pack(pady=5)

    listbox = tk.Listbox(
        win,
        font=("Arial", 12),
        selectbackground="#444444",
        selectforeground="white",
    )
    listbox.pack(padx=10, pady=8, fill=tk.BOTH, expand=True)

    status_label = tk.Label(win, text="", font=("Arial", 9), fg="#555", anchor="w")
    status_label.pack(fill="x", padx=12, pady=(0, 4))

    def _is_inside_root(path_obj: Path) -> bool:
        try:
            return path_obj.resolve().is_relative_to(ROOT_PATH.resolve())
        except Exception:
            return False

    def _is_protected_context(target_name: str | None = None) -> bool:
        if is_trusted[0]:
            return False
        if current_path[0].name in PROTECTED_FOLDERS:
            return True
        if target_name in PROTECTED_FOLDERS:
            return True
        return False

    def _get_selected_name() -> str | None:
        selection = listbox.curselection()
        if not selection:
            return None
        raw_text = listbox.get(selection[0])
        if raw_text in ("Папка пуста...", "") or raw_text.startswith("Ошибка:"):
            return None
        return raw_text.split(" ", 1)[1] if " " in raw_text else raw_text

    def _format_size(num_bytes: int) -> str:
        if num_bytes < 1024:
            return f"{num_bytes} Б"
        if num_bytes < 1024**2:
            return f"{num_bytes / 1024:.1f} КБ"
        return f"{num_bytes / (1024**2):.1f} МБ"

    def update_status(event=None):
        try:
            items = list(current_path[0].iterdir())
            dirs_cnt = sum(1 for i in items if i.is_dir())
            files_cnt = len(items) - dirs_cnt
            base_info = f"Папок: {dirs_cnt} | Файлов: {files_cnt}"
        except Exception:
            base_info = "Нет доступа"

        selected_name = _get_selected_name()
        if selected_name:
            target_path = current_path[0] / selected_name
            if target_path.is_file():
                try:
                    size_str = _format_size(target_path.stat().st_size)
                    status_label.config(text=f"{base_info}  —  {selected_name} ({size_str})")
                    return
                except Exception:
                    pass
        status_label.config(text=base_info)

    def refresh_files():
        listbox.delete(0, tk.END)
        lock_suffix = ""
        if current_path[0].name in PROTECTED_FOLDERS:
            lock_suffix = " 🔓" if is_trusted[0] else " 🔒"
        path_label.config(text=f"Папка: {current_path[0]}{lock_suffix}")

        try:
            entries = sorted(current_path[0].iterdir(), key=lambda p: p.name.lower())
            if not entries:
                listbox.insert(tk.END, "Папка пуста...")
                update_status()
                return

            folders = [p for p in entries if p.is_dir()]
            files_only = [p for p in entries if not p.is_dir()]

            for folder in folders:
                if folder.name in PROTECTED_FOLDERS and not is_trusted[0]:
                    listbox.insert(tk.END, "🔒 " + folder.name)
                else:
                    listbox.insert(tk.END, "📁 " + folder.name)

            for file_obj in files_only:
                low = file_obj.name.lower()
                if low.endswith(".py"):
                    listbox.insert(tk.END, "🐍 " + file_obj.name)
                elif low.endswith((".txt", ".md", ".json")):
                    listbox.insert(tk.END, "📄 " + file_obj.name)
                elif low.endswith((".png", ".jpg", ".jpeg", ".bmp")):
                    listbox.insert(tk.END, "🖼️ " + file_obj.name)
                else:
                    listbox.insert(tk.END, "📦 " + file_obj.name)
        except Exception as e:
            listbox.insert(tk.END, f"Ошибка: {e}")

        update_status()

    refresh_files()

    def request_access() -> bool:
        pwd = simpledialog.askstring(
            "Доступ ограничен",
            "Введите пароль Trusted User для доступа к системным файлам:",
            show="*",
            parent=win,
        )
        if pwd == TRUSTED_PASSWORD:
            is_trusted[0] = True
            messagebox.showinfo(
                "Доступ разрешен",
                "Вы вошли как Trusted User. Будьте осторожны!",
                parent=win,
            )
            refresh_files()
            return True
        if pwd is not None:
            messagebox.showerror("Отказано", "Неверный пароль. Попробуйте еще раз.", parent=win)
        return False

    def go_back():
        if current_path[0].resolve() == ROOT_PATH.resolve():
            messagebox.showinfo("Проводник", "Вы уже в корневой папке проекта.", parent=win)
            return
        parent = current_path[0].parent.resolve()
        if _is_inside_root(parent):
            current_path[0] = parent
            refresh_files()

    def go_root():
        current_path[0] = ROOT_PATH.resolve()
        refresh_files()

    def create_new_item(is_folder: bool = False):
        if _is_protected_context():
            messagebox.showwarning(
                "Защита",
                "Сначала получите доступ Trusted User (двойной клик по защищенной папке).",
                parent=win,
            )
            return

        title = "Создать папку" if is_folder else "Создать файл"
        prompt = "Введите имя папки:" if is_folder else "Введите имя файла (например, script.py):"
        name = simpledialog.askstring(title, prompt, parent=win)

        if name:
            clean_name = name.strip()
            if not clean_name or "/" in clean_name or "\\" in clean_name:
                messagebox.showerror("Ошибка", "Некорректное имя объекта.", parent=win)
                return

            target = current_path[0] / clean_name
            try:
                if is_folder:
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.write_text("", encoding="utf-8")
                refresh_files()
            except Exception as e:
                messagebox.showerror("Ошибка", str(e), parent=win)

    def rename_selected():
        selected_text = _get_selected_name()
        if not selected_text:
            return

        if _is_protected_context(selected_text):
            messagebox.showwarning(
                "Защита",
                "У вас нет прав на переименование системных объектов!",
                parent=win,
            )
            return

        new_name = simpledialog.askstring(
            "Переименовать",
            f"Новое имя для '{selected_text}':",
            initialvalue=selected_text,
            parent=win,
        )
        if not new_name or new_name == selected_text:
            return

        clean_new = new_name.strip()
        if not clean_new or "/" in clean_new or "\\" in clean_new:
            messagebox.showerror("Ошибка", "Некорректное новое имя.", parent=win)
            return

        old_path = current_path[0] / selected_text
        new_path = current_path[0] / clean_new
        try:
            old_path.rename(new_path)
            refresh_files()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось переименовать: {e}", parent=win)

    def delete_selected():
        selected_text = _get_selected_name()
        if not selected_text:
            return

        if _is_protected_context(selected_text):
            messagebox.showwarning(
                "Защита",
                "У вас нет прав на удаление системных файлов или папок!",
                parent=win,
            )
            return

        filepath = current_path[0] / selected_text
        if filepath.resolve() == ROOT_PATH.resolve():
            messagebox.showwarning("Защита", "Нельзя удалить корневую папку системы!", parent=win)
            return

        if messagebox.askyesno(
            "Удалить",
            f"Вы уверены, что хотите удалить:\n{selected_text}?",
            parent=win,
        ):
            try:
                if filepath.is_dir():
                    shutil.rmtree(filepath)
                else:
                    filepath.unlink()
                refresh_files()
            except Exception as e:
                messagebox.showerror("Ошибка", f"Не удалось удалить: {e}", parent=win)

    def open_selected(event):
        selected_text = _get_selected_name()
        if not selected_text:
            return

        filepath = current_path[0] / selected_text
        low = selected_text.lower()

        if filepath.is_dir():
            if selected_text in PROTECTED_FOLDERS and not is_trusted[0]:
                if request_access():
                    current_path[0] = filepath.resolve()
                    refresh_files()
                return

            current_path[0] = filepath.resolve()
            refresh_files()

        elif low.endswith(".py"):
            if selected_text in {"notepad.py", "calculator.py", "game.py", "browser.py"}:
                open_notepad_func(str(filepath), selected_text)
            else:
                try:
                    os.startfile(str(filepath))
                except Exception as e:
                    messagebox.showerror(
                        "Ошибка запуска",
                        f"Не удалось запустить файл:\n{e}",
                        parent=win,
                    )

        elif low.endswith((".txt", ".md", ".json")):
            open_notepad_func(str(filepath), selected_text)

        elif low.endswith((".png", ".jpg", ".jpeg", ".bmp")):
            if messagebox.askyesno("Обои", f"Сделать {selected_text} обоями?", parent=win):
                apply_wallpaper_func(str(filepath))
        else:
            try:
                size_bytes = filepath.stat().st_size
            except Exception:
                size_bytes = 0
            messagebox.showinfo(
                "Проводник",
                f"Файл: {selected_text}\nРазмер: {size_bytes} байт",
                parent=win,
            )

    listbox.bind("<<ListboxSelect>>", update_status)
    listbox.bind("<Double-Button-1>", open_selected)

    btn_frame = tk.Frame(win)
    btn_frame.pack(fill="x", pady=6, padx=10)

    tk.Button(btn_frame, text="⬅ Назад", command=go_back, bg="#e0e0e0", width=8).pack(side="left")
    tk.Button(btn_frame, text="🏠 Корень", command=go_root, bg="#e0e0e0", width=8).pack(
        side="left", padx=(4, 0)
    )
    tk.Button(
        btn_frame,
        text="📁 Папка",
        command=lambda: create_new_item(True),
        bg="#2196F3",
        fg="white",
        width=8,
    ).pack(side="left", padx=4)
    tk.Button(
        btn_frame,
        text="📄 Файл",
        command=lambda: create_new_item(False),
        bg="#4CAF50",
        fg="white",
        width=8,
    ).pack(side="left")
    tk.Button(
        btn_frame,
        text="✏️ Имя",
        command=rename_selected,
        bg="#FF9800",
        fg="white",
        width=7,
    ).pack(side="left", padx=4)
    tk.Button(
        btn_frame,
        text="🗑️ Удалить",
        command=delete_selected,
        bg="#f44336",
        fg="white",
        width=9,
    ).pack(side="right")