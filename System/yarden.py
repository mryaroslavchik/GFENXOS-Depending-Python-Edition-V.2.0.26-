import tkinter as tk

def open_yarden(create_window):
    win = create_window("Yarden", 300, 150)
    if win:
        tk.Label(win, text="Добро пожаловать в сервисный центр Yarden!\nВсе системы в норме.", font=("Arial", 10)).pack(pady=30)