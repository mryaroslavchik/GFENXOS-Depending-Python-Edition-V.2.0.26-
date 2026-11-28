import tkinter as tk

def open_calculator(create_window):
    win = create_window("Калькулятор", 300, 400)
    if not win: return
    
    display = tk.Entry(win, font=("Arial", 20), bg="#333333", fg="white", justify="right", bd=10, relief="flat")
    display.pack(fill="x", padx=10, pady=10)
    
    def button_click(item):
        display.insert(tk.END, str(item))
    def button_clear():
        display.delete(0, tk.END)
    def button_equal():
        try:
            result = str(eval(display.get()))
            display.delete(0, tk.END)
            display.insert(0, result)
        except Exception:
            display.delete(0, tk.END)
            display.insert(0, "Ошибка")
            
    btn_frame = tk.Frame(win, bg="#1e1e1e")
    btn_frame.pack(fill="both", expand=True)
    buttons = [('7', 1, 0), ('8', 1, 1), ('9', 1, 2), ('/', 1, 3), 
               ('4', 2, 0), ('5', 2, 1), ('6', 2, 2), ('*', 2, 3),
               ('1', 3, 0), ('2', 3, 1), ('3', 3, 2), ('-', 3, 3), 
               ('C', 4, 0), ('0', 4, 1), ('=', 4, 2), ('+', 4, 3)]
    
    for i in range(4):
        btn_frame.grid_columnconfigure(i, weight=1)
        btn_frame.grid_rowconfigure(i+1, weight=1)
        
    for (text, row, col) in buttons:
        if text == '=': btn = tk.Button(btn_frame, text=text, font=("Arial", 16, "bold"), bg="#4CAF50", fg="white", command=button_equal)
        elif text == 'C': btn = tk.Button(btn_frame, text=text, font=("Arial", 16, "bold"), bg="#f44336", fg="white", command=button_clear)
        else: btn = tk.Button(btn_frame, text=text, font=("Arial", 16), bg="#444444", fg="white", command=lambda t=text: button_click(t))
        btn.grid(row=row, column=col, sticky="nsew", padx=2, pady=2)