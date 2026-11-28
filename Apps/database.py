from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
import uuid

BASE_DIR = Path(__file__).resolve().parent
DB_FILE = str(BASE_DIR / "kirminia.db")


def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS citizens (
            uuid TEXT PRIMARY KEY,
            last_name TEXT,
            first_name TEXT,
            birth_date TEXT,
            address TEXT,
            status TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def add_citizen(last_name, first_name, birth_date, address, status="Законопослушный"):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    new_uuid = str(uuid.uuid4())
    cursor.execute(
        "INSERT INTO citizens VALUES (?, ?, ?, ?, ?, ?)",
        (new_uuid, last_name, first_name, birth_date, address, status),
    )
    conn.commit()
    conn.close()
    return new_uuid


def delete_citizen(citizen_uuid):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM citizens WHERE uuid = ?", (citizen_uuid,))
    conn.commit()
    conn.close()


def update_citizen(citizen_uuid, last_name, first_name, birth_date, address, status):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE citizens
        SET last_name=?, first_name=?, birth_date=?, address=?, status=?
        WHERE uuid=?
        """,
        (last_name, first_name, birth_date, address, status, citizen_uuid),
    )
    conn.commit()
    conn.close()


def open_database(create_window):
    win = create_window("МВД Кирминии - База данных", 1000, 650)
    if not win:
        return

    win.configure(bg="#1e1e1e")
    init_db()

    frame_search = tk.Frame(win, bg="#1e1e1e")
    frame_search.pack(pady=5, padx=10, fill="x")

    tk.Label(frame_search, text="🔍 Поиск (Фамилия/Имя):", bg="#1e1e1e", fg="white").pack(side="left")
    entry_search = tk.Entry(frame_search, bg="#333333", fg="white", insertbackground="white", width=30)
    entry_search.pack(side="left", padx=10)

    frame_form = tk.Frame(win, bg="#1e1e1e")
    frame_form.pack(pady=5, padx=10, fill="x")

    entry_style = {"bg": "#333333", "fg": "white", "insertbackground": "white"}
    label_style = {"bg": "#1e1e1e", "fg": "white"}

    tk.Label(frame_form, text="Фамилия:", **label_style).grid(row=0, column=0, sticky="w")
    entry_last = tk.Entry(frame_form, **entry_style)
    entry_last.grid(row=0, column=1, padx=5, pady=2)

    tk.Label(frame_form, text="Имя:", **label_style).grid(row=0, column=2, sticky="w")
    entry_first = tk.Entry(frame_form, **entry_style)
    entry_first.grid(row=0, column=3, padx=5, pady=2)

    tk.Label(frame_form, text="Дата рожд. (ГГГГ-ММ-ДД):", **label_style).grid(row=1, column=0, sticky="w")
    entry_birth = tk.Entry(frame_form, **entry_style)
    entry_birth.grid(row=1, column=1, padx=5, pady=2)

    tk.Label(frame_form, text="Адрес:", **label_style).grid(row=1, column=2, sticky="w")
    entry_address = tk.Entry(frame_form, **entry_style)
    entry_address.grid(row=1, column=3, padx=5, pady=2)

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "Kirminia.Treeview",
        background="#2d2d2d",
        foreground="white",
        fieldbackground="#2d2d2d",
        rowheight=25,
    )
    style.configure(
        "Kirminia.Treeview.Heading",
        background="#444444",
        foreground="white",
        font=("Arial", 10, "bold"),
    )
    style.map("Kirminia.Treeview", background=[("selected", "#0055aa")])

    columns = ("uuid", "last", "first", "birth", "address", "status")
    tree = ttk.Treeview(win, columns=columns, show="headings", height=15, style="Kirminia.Treeview")

    tree.heading("uuid", text="UUID")
    tree.heading("last", text="Фамилия")
    tree.heading("first", text="Имя")
    tree.heading("birth", text="Дата рожд.")
    tree.heading("address", text="Адрес")
    tree.heading("status", text="Статус")

    tree.column("uuid", width=250)
    tree.column("last", width=100)
    tree.column("first", width=100)
    tree.column("birth", width=100)
    tree.column("address", width=150)
    tree.column("status", width=120)

    tree.pack(fill="both", expand=True, padx=10, pady=10)

    def refresh_table(search_query=""):
        if not tree.winfo_exists():
            return
        for item in tree.get_children():
            tree.delete(item)
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()

        if search_query:
            cursor.execute(
                "SELECT * FROM citizens WHERE last_name LIKE ? OR first_name LIKE ?",
                (f"%{search_query}%", f"%{search_query}%"),
            )
        else:
            cursor.execute("SELECT * FROM citizens")

        for row in cursor.fetchall():
            tree.insert("", "end", values=row)
        conn.close()

    def on_search(event=None):
        query = entry_search.get().strip()
        refresh_table(query)

    def on_add():
        last = entry_last.get().strip()
        first = entry_first.get().strip()
        birth = entry_birth.get().strip()
        address = entry_address.get().strip()

        if last and first and birth and address:
            new_id = add_citizen(last, first, birth, address)
            messagebox.showinfo("МВД", f"Гражданин добавлен!\nUUID: {new_id}", parent=win)
            entry_last.delete(0, tk.END)
            entry_first.delete(0, tk.END)
            entry_birth.delete(0, tk.END)
            entry_address.delete(0, tk.END)
            refresh_table(entry_search.get().strip())
        else:
            messagebox.showerror("Ошибка", "Заполните все поля!", parent=win)

    def on_delete():
        selected = tree.selection()
        if not selected:
            messagebox.showwarning("Внимание", "Выберите гражданина в таблице!", parent=win)
            return

        item = tree.item(selected[0])
        values = item.get("values")
        if not values:
            return

        if messagebox.askyesno("Подтверждение", "Удалить этого гражданина из базы?", parent=win):
            delete_citizen(values[0])
            refresh_table(entry_search.get().strip())

    def edit_window(parent, values):
        edit_win = tk.Toplevel(parent)
        edit_win.title("Редактирование записи")
        edit_win.geometry("400x300")
        edit_win.configure(bg="#1e1e1e")
        edit_win.grab_set()

        tk.Label(edit_win, text=f"UUID: {values[0]}", bg="#1e1e1e", fg="#aaaaaa").pack(pady=5)

        tk.Label(edit_win, text="Фамилия:", bg="#1e1e1e", fg="white").pack(anchor="w", padx=20)
        e_last = tk.Entry(edit_win, bg="#333333", fg="white", insertbackground="white")
        e_last.insert(0, values[1])
        e_last.pack(fill="x", padx=20)

        tk.Label(edit_win, text="Имя:", bg="#1e1e1e", fg="white").pack(anchor="w", padx=20)
        e_first = tk.Entry(edit_win, bg="#333333", fg="white", insertbackground="white")
        e_first.insert(0, values[2])
        e_first.pack(fill="x", padx=20)

        tk.Label(edit_win, text="Дата рожд.:", bg="#1e1e1e", fg="white").pack(anchor="w", padx=20)
        e_birth = tk.Entry(edit_win, bg="#333333", fg="white", insertbackground="white")
        e_birth.insert(0, values[3])
        e_birth.pack(fill="x", padx=20)

        tk.Label(edit_win, text="Адрес:", bg="#1e1e1e", fg="white").pack(anchor="w", padx=20)
        e_address = tk.Entry(edit_win, bg="#333333", fg="white", insertbackground="white")
        e_address.insert(0, values[4])
        e_address.pack(fill="x", padx=20)

        tk.Label(edit_win, text="Статус:", bg="#1e1e1e", fg="white").pack(anchor="w", padx=20)
        status_var = tk.StringVar(value=values[5])
        status_menu = ttk.Combobox(
            edit_win,
            textvariable=status_var,
            values=["Законопослушный", "В розыске", "Арестован", "Подозреваемый"],
            state="readonly",
        )
        status_menu.pack(fill="x", padx=20, pady=5)

        def save_changes():
            update_citizen(
                values[0],
                e_last.get().strip(),
                e_first.get().strip(),
                e_birth.get().strip(),
                e_address.get().strip(),
                status_var.get(),
            )
            messagebox.showinfo("МВД", "Данные обновлены!", parent=edit_win)
            edit_win.destroy()
            refresh_table(entry_search.get().strip())

        tk.Button(
            edit_win,
            text="Сохранить",
            command=save_changes,
            bg="#0055aa",
            fg="white",
            font=("Arial", 10, "bold"),
        ).pack(pady=15)

    def on_double_click(event):
        selected = tree.selection()
        if not selected:
            return
        values = tree.item(selected[0]).get("values")
        if values:
            edit_window(win, values)

    entry_search.bind("<Return>", on_search)
    entry_search.bind("<KeyRelease>", on_search)
    tree.bind("<Double-1>", on_double_click)

    frame_buttons = tk.Frame(win, bg="#1e1e1e")
    frame_buttons.pack(pady=5, fill="x")

    tk.Button(
        frame_buttons,
        text="Добавить в базу",
        command=on_add,
        bg="#0055aa",
        fg="white",
        font=("Arial", 10, "bold"),
        relief="flat",
    ).pack(side="left", padx=10)

    tk.Button(
        frame_buttons,
        text="Удалить выбранного",
        command=on_delete,
        bg="#aa0000",
        fg="white",
        font=("Arial", 10, "bold"),
        relief="flat",
    ).pack(side="right", padx=10)

    refresh_table()


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()

    def test_create_window(title, width, height):
        w = tk.Toplevel(root)
        w.title(title)
        w.geometry(f"{width}x{height}")
        return w

    open_database(test_create_window)
    root.mainloop()