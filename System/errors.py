import tkinter as tk
import time
# Глобальные переменные (мы будем их заполнять из главного файла)
taskbar_buttons = {}
open_windows = {}

def clear_sim_root(sim_window):
    for widget in sim_window.winfo_children():
        widget.destroy()

def close_sim_window(sim_window):
    if "Симулятор ошибок" in taskbar_buttons:
        taskbar_buttons["Симулятор ошибок"].destroy()
        del taskbar_buttons["Симулятор ошибок"]
    if "Симулятор ошибок" in open_windows:
        del open_windows["Симулятор ошибок"]
    sim_window.attributes("-fullscreen", False)
    sim_window.destroy()

def create_fullscreen_error(sim_window, bg_color, title_text, code_text, button_text, text_color="white", extra_text=""):
    clear_sim_root(sim_window)
    sim_window.configure(bg=bg_color)
    sim_window.attributes("-fullscreen", True)
    
    if extra_text:
        tk.Label(sim_window, text=extra_text, font=("Arial", 14), fg=text_color, bg=bg_color, justify="center").pack(pady=20)
    else:
        tk.Label(sim_window, text=":(", font=("Arial", 48, "bold"), fg=text_color, bg=bg_color).pack(pady=(80, 20))
        tk.Label(sim_window, text=title_text, font=("Arial", 20), fg=text_color, bg=bg_color, justify="center").pack(pady=10)
        tk.Label(sim_window, text=f"Код ошибки: {code_text}", font=("Consolas", 16), fg=text_color, bg=bg_color).pack(pady=10)
    
    tk.Button(sim_window, text=button_text, font=("Arial", 14, "bold"), bg="white", fg="black", width=20, 
              command=lambda: close_sim_window(sim_window)).pack(pady=30)

def show_menu_in_sim(sim_window):
    clear_sim_root(sim_window)
    sim_window.attributes("-fullscreen", False)
    sim_window.geometry("600x650")
    sim_window.configure(bg="#1e1e1e")
    sim_window.title("GFENXOS Error Simulator")
    
    tk.Label(sim_window, text="GFENXOS ERROR SIMULATOR", font=("Arial", 18, "bold"), fg="white", bg="#1e1e1e").pack(pady=10)
    
    btn_style = {"font": ("Arial", 10), "width": 45, "height": 1}
    
    tk.Button(sim_window, text="🔵 Синий экран (BSOD)", bg="#0078D7", fg="white", command=lambda: show_bsod_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🔴 Красный экран (RSOD)", bg="#8B0000", fg="white", command=lambda: show_rsod_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="⚫ Черный (Kernel Panic)", bg="#000000", fg="white", command=lambda: show_kernel_white_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🟥 Черный (Critical - Красный)", bg="#000000", fg="red", command=lambda: show_kernel_red_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="👁️ Ошибка кодировки", bg="#000000", fg="#ff4444", command=lambda: show_unicode_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🧠 Ошибка памяти (RAM)", bg="#004080", fg="white", command=lambda: show_ram_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🔊 Ошибка звука (Soundpad)", bg="#4B0082", fg="white", command=lambda: show_sound_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="☠️ ВИРУС (Your PC is cooked)", bg="#111111", fg="#ff0000", command=lambda: show_cooked_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🐈 Кот на клавиатуре", bg="#FFA500", fg="black", command=lambda: show_cat_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🔥 Перегрев (CPU OVERHEAT)", bg="#FF4500", fg="white", command=lambda: show_heat_error_sim(sim_window), **btn_style).pack(pady=1)
    tk.Button(sim_window, text="🔄 Сбой шрифта (Перемешанный)", bg="#FFFFFF", fg="black", command=lambda: show_scrambled_font_sim(sim_window), **btn_style).pack(pady=1)

def show_bsod_sim(w): create_fullscreen_error(w, "#0078D7", "Ваш компьютер столкнулся с проблемой.", "DRIVER_NOT_FOUND_OR_MISSING", "Перезагрузить")
def show_rsod_sim(w): create_fullscreen_error(w, "#8B0000", "СИСТЕМА НЕ МОЖЕТ БЫТЬ ЗАГРУЖЕНА", "CRITICAL_SYSTEM_ERROR", "Выключить")
def show_kernel_white_sim(w): create_fullscreen_error(w, "#000000", "KERNEL PANIC - Ядро повреждено.", "KERNEL_DAMAGE_DETECTED", "Выход")
def show_kernel_red_sim(w): create_fullscreen_error(w, "#000000", "КРИТИЧЕСКАЯ ОШИБКА ЯДРА", "CRITICAL_FILES_NOT_FOUND", "Выход", text_color="red")
def show_ram_error_sim(w): create_fullscreen_error(w, "#004080", "Обнаружена критическая ошибка в оперативной памяти.", "RAM_DAMAGED_OR_MISSING", "Перезагрузить")
def show_sound_error_sim(w): create_fullscreen_error(w, "#4B0082", "ОШИБКА ЗВУКОВОЙ СИСТЕМЫ", "SOUNDPAD_DAMAGED_OR_MISSING", "Выход", text_color="#FFD700")
def show_cooked_error_sim(w): create_fullscreen_error(w, "#000000", "ВАШ КОМПЬЮТЕР ЗАЛЕЗ В ПРОБЛЕМУ", "YOUR_PC_IS_COOKED_GG_BROTHER", "Принять судьбу", text_color="#ff0000")
def show_cat_error_sim(w): create_fullscreen_error(w, "#FFA500", "ОБНАРУЖЕНО ПОСТОРОННЕЕ ВМЕШАТЕЛЬСТВО", "CAT_ON_KEYBOARD_DETECTED", "Прогнать кота", text_color="black")

def show_scrambled_font_sim(w): 
    clear_sim_root(w)
    w.configure(bg="#FFFFFF")
    w.attributes("-fullscreen", True)
    tk.Label(w, text="):", font=("Arial", 48, "bold"), fg="black", bg="#FFFFFF").pack(pady=(80, 20))
    tk.Label(w, text="STYMES RORRE", font=("Arial", 24, "bold"), fg="black", bg="#FFFFFF").pack(pady=10)
    tk.Label(w, text="UPSDIE_DWON_RORRE", font=("Consolas", 18), fg="black", bg="#FFFFFF").pack(pady=10)
    tk.Button(w, text="ВХЫОД", font=("Arial", 14, "bold"), bg="black", fg="white", width=20, command=lambda: close_sim_window(w)).pack(pady=30)

def show_unicode_error_sim(w):
    cuneiform = "𒈾𒄿𒁲𒂊𒈾 𒆠𒊑𒋾𒅋𒅋𒄿𒅗 𒄷𒇻𒌒𒌈 𒄿𒈾 𒉺𒅆𒅕𒌈 𒋗𒌒𒊏 𒀀𒈾 𒇻𒁍𒌈 𒋗𒌒𒊏 𒆠𒈠 𒀀𒈾 𒇻𒁍𒌈 𒋗𒌒𒊏\n\n" * 5
    create_fullscreen_error(w, "#000000", "ОШИБКА КОДИРОВКИ", "", "Выход", text_color="#ff4444", extra_text=cuneiform + "\n\nWRONG_UTF_OR_NOT_EQUAL")

def show_heat_error_sim(w):
    clear_sim_root(w)
    w.configure(bg="#FF4500")
    w.attributes("-fullscreen", True)
    tk.Label(w, text="🔥", font=("Arial", 72, "bold"), fg="white", bg="#FF4500").pack(pady=(60, 10))
    tk.Label(w, text="КРИТИЧЕСКИЙ ПЕРЕГРЕВ ПРОЦЕССОРА", font=("Arial", 24, "bold"), fg="white", bg="#FF4500").pack(pady=10)
    tk.Label(w, text="Температура достигла 100°C.\nСистема будет отключена через:", font=("Arial", 16), fg="white", bg="#FF4500").pack(pady=10)
    timer_label = tk.Label(w, text="5", font=("Arial", 48, "bold"), fg="white", bg="#FF4500")
    timer_label.pack(pady=10)
    tk.Label(w, text="Код ошибки: CPU_OVERHEAT_CRITICAL", font=("Consolas", 16), fg="white", bg="#FF4500").pack(pady=10)
    def countdown(count):
        if count > 0:
            timer_label.config(text=str(count))
            w.after(1000, countdown, count - 1)
        else:
            timer_label.config(text="СИСТЕМА ОТКЛЮЧЕНА")
            time.sleep(1)
            close_sim_window(w)
    countdown(5)
    tk.Button(w, text="Экстренное охлаждение", font=("Arial", 14, "bold"), bg="white", fg="black", width=20, command=lambda: close_sim_window(w)).pack(pady=20)

def open_crash_sim(create_window):
    win = create_window("Симулятор ошибок", 600, 650)
    if win:
        show_menu_in_sim(win)