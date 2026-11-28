import tkinter as tk
from tkinter import scrolledtext
import webbrowser
from webless import search_sync

# ЧЕРНЫЙ СПИСОК (что блокировать)
BLACKLIST = [
    "porn", "xxx", "sex", "adult", "casino", "bet", "viagra", 
    "hack", "crack", "warez", "torrent", "drugs"
]

def open_browser(create_window):
    win = create_window("GFENX Browser", 700, 500)
    if not win: return
    
    win.configure(bg="#1e1e1e")
    
    # Верхняя панель с поиском
    top_frame = tk.Frame(win, bg="#1e1e1e")
    top_frame.pack(fill="x", padx=10, pady=10)
    
    tk.Label(top_frame, text="Поиск в интернете:", bg="#1e1e1e", fg="white", font=("Arial", 12)).pack(side="left")
    
    search_entry = tk.Entry(top_frame, width=50, font=("Arial", 12))
    search_entry.pack(side="left", padx=10)
    
    # Окно вывода результатов
    output_area = scrolledtext.ScrolledText(win, wrap=tk.WORD, bg="#1e1e1e", fg="white", font=("Arial", 10))
    output_area.pack(padx=10, pady=10, fill=tk.BOTH, expand=True)
    output_area.insert(tk.END, "=== GFENXOS BROWSER ===\nВведите запрос выше и нажмите Enter.\n\nПосле поиска нажмите цифру [1-5] на клавиатуре, чтобы открыть ссылку.\n\nВсе права принадлежат Yarden Corporation с дочерней компанией GFENX.")
    
    # Словарь для хранения ссылок
    links = {}
    
    def perform_search(event=None):
        query = search_entry.get().strip()
        if not query: return
        
        output_area.insert(tk.END, f"\n🔎 Ищу: {query}...\n")
        output_area.see(tk.END)
        win.update()
        
        try:
            # Ищем по всему интернету
            results = search_sync(query, limit=10) # Берем 10 ссылок, чтобы после фильтрации осталось 5
            
            if not results:
                output_area.insert(tk.END, "❌ Ничего не найдено.\n")
            else:
                output_area.insert(tk.END, "📋 Найдено (нажми цифру, чтобы открыть):\n")
                links.clear()
                count = 1
                
                for hit in results:
                    if count > 5: break # Нам нужно только 5 хороших ссылок
                    
                    url_lower = hit.url.lower()
                    title_lower = hit.title.lower()
                    
                    # ПРОВЕРКА НА ЧЕРНЫЙ СПИСОК
                    is_blocked = False
                    for bad_word in BLACKLIST:
                        if bad_word in url_lower or bad_word in title_lower:
                            is_blocked = True
                            break
                    
                    if is_blocked:
                        continue # Пропускаем плохую ссылку
                        
                    # Если ссылка чистая - выводим
                    links[str(count)] = hit.url
                    output_area.insert(tk.END, f"\n[{count}] {hit.title}\n")
                    output_area.insert(tk.END, f"    Ссылка: {hit.url}\n")
                    output_area.insert(tk.END, f"    Описание: {hit.snippet[:150]}...\n")
                    count += 1
                    
                if count == 1:
                    output_area.insert(tk.END, "❌ Все найденные результаты заблокированы фильтром.\n")
                    
        except Exception as e:
            output_area.insert(tk.END, f"❌ Ошибка: {e}\n")
            
        output_area.see(tk.END)
        search_entry.delete(0, tk.END)
        
    search_entry.bind("<Return>", perform_search)
    
    # Функция для открытия ссылки по цифре
    def on_key(event):
        key = event.char
        if key in links:
            url = links[key]
            webbrowser.open(url)
            output_area.insert(tk.END, f"\n🌐 Открываю в браузере: {url}\n")
            output_area.see(tk.END)
            
    # Привязываем клавиши к окну
    win.bind("<Key>", on_key)