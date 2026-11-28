import tkinter as tk
from tkinter import messagebox
import os
import shutil

# --- НАСТРОЙКИ ПУТЕЙ ---
PATH_RU = r"C:\GFENXOSPYTHON"
PATH_EN = r"C:\GFENXOSPYTHON-EN"

def install_os(lang):
    # Определяем, куда ставить
    target_dir = PATH_RU if lang == "RU" else PATH_EN
    
    try:
        status_label.config(text="Установка... Пожалуйста, подождите.", fg="#00ff00")
        root.update()

        # Создаем папки, если их нет
        os.makedirs(os.path.join(target_dir, "Apps"), exist_ok=True)
        os.makedirs(os.path.join(target_dir, "System"), exist_ok=True)
        os.makedirs(os.path.join(target_dir, "Code"), exist_ok=True)
        os.makedirs(os.path.join(target_dir, "PC", "GFENXOS_USER"), exist_ok=True)

        # Берем файлы из папки, где лежит установщик
        source_dir = os.path.dirname(os.path.abspath(__file__))
        
        # Копируем файлы и папки
        items_to_copy = ["main.py", "System", "Apps", "Code"]
        for item in items_to_copy:
            src = os.path.join(source_dir, item)
            dst = os.path.join(target_dir, item)
            if os.path.exists(src):
                if os.path.isdir(src):
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                else:
                    shutil.copy(src, dst)

        # Создаем ярлык для запуска (.bat)
        bat_name = "Запустить GFENX OS.bat" if lang == "RU" else "Start GFENX OS.bat"
        bat_path = os.path.join(target_dir, bat_name)
        with open(bat_path, "w", encoding="utf-8") as f:
            f.write(f'@echo off\ncd /d "{target_dir}"\npython main.py')

        status_label.config(text="Установка успешно завершена!", fg="#00ff00")
        messagebox.showinfo("Успех", f"GFENX OS ({lang}) установлена в:\n{target_dir}")

    except Exception as e:
        status_label.config(text="Ошибка установки!", fg="red")
        messagebox.showerror("Ошибка", f"Не удалось установить: {e}")

# --- ИНТЕРФЕЙС ---
root = tk.Tk()
root.title("GFENX OS Installer")
root.geometry("500x350")
root.configure(bg="#1e1e1e")
root.resizable(False, False)

# Заголовок
tk.Label(root, text="GFENX OS", font=("Arial", 24, "bold"), fg="#00ff00", bg="#1e1e1e").pack(pady=(20, 5))
tk.Label(root, text="Выберите версию для установки:", font=("Arial", 12), fg="white", bg="#1e1e1e").pack(pady=10)

# Рамка для кнопок
btn_frame = tk.Frame(root, bg="#1e1e1e")
btn_frame.pack(pady=20)

# Кнопки установки
btn_ru = tk.Button(btn_frame, text="🇷🇺 Установить Русскую версию", font=("Arial", 12, "bold"), 
                   bg="#0055aa", fg="white", width=30, height=2, relief="flat",
                   command=lambda: install_os("RU"))
btn_ru.pack(pady=10)

btn_en = tk.Button(btn_frame, text="🇬🇧 Install English Version", font=("Arial", 12, "bold"), 
                   bg="#0055aa", fg="white", width=30, height=2, relief="flat",
                   command=lambda: install_os("EN"))
btn_en.pack(pady=10)

# Статус бар
status_label = tk.Label(root, text="Ожидание выбора...", font=("Arial", 10), fg="#aaaaaa", bg="#1e1e1e")
status_label.pack(side="bottom", pady=15)

root.mainloop()