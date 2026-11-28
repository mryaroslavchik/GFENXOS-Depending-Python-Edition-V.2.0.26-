import tkinter as tk
from tkinter import messagebox, simpledialog
import random

def open_game(create_window):
    win = create_window("Мини-Игра", 300, 180)
    if not win: return
    
    tk.Label(win, text="Угадай число от 1 до 100").pack(pady=10)
    
    def play():
        cislo1 = random.randint(1, 100)
        while True:
            input_cislo = simpledialog.askinteger("Угадай число", "Введите число:")
            if input_cislo is None: break
            if input_cislo == cislo1:
                messagebox.showinfo("Победа!", "Поздравляю! Вы угадали число!")
                break
            elif input_cislo < cislo1:
                messagebox.showwarning("Мимо!", "Моё число БОЛЬШЕ!")
            else:
                messagebox.showwarning("Мимо!", "Моё число МЕНЬШЕ!")
                
    tk.Button(win, text="Начать игру", command=play, width=20).pack(pady=20)