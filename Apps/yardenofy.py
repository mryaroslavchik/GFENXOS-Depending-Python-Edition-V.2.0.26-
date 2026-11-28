import json
import random
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

try:
    import pygame

    pygame.mixer.init()
    HAS_PYGAME = True
except Exception:
    pygame = None
    HAS_PYGAME = False

try:
    from mutagen import File as MutagenFile  # необязательно: теги и точная длительность
except Exception:
    MutagenFile = None

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MUSIC_DIR = BASE_DIR / "Music"
SETTINGS_FILE = Path(__file__).with_name("yardenofy_settings.json")
SUPPORTED_EXTS = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".mp4")

BG = "#121212"
PANEL = "#181818"
ACCENT = "#1DB954"
TEXT = "#e5e5e5"
MUTED = "#999999"
EQ_CHARS = "▁▂▃▄▅▆▇█"
REPEAT_MODES = ("off", "all", "one")
REPEAT_LABELS = {"off": "Повтор: выкл", "all": "Повтор: все", "one": "Повтор: трек"}


def _format_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    return f"{sec // 60:02d}:{sec % 60:02d}"


class Yardenofy:
    def __init__(self, win):
        self.win = win
        self.alive = True

        self.tracks: list[Path] = []
        self.view: list[int] = []          # индексы треков, видимых после фильтра
        self.meta_cache: dict[Path, dict] = {}
        self.history: list[int] = []

        self.current_idx = -1
        self.is_playing = False
        self.is_paused = False
        self.start_ts = 0.0
        self.offset = 0.0
        self.duration = 180.0
        self.volume = 0.75
        self.prev_volume = 0.75
        self.shuffle = False
        self.repeat = "off"
        self.seeking = False
        self.programmatic = False

        self._load_settings()
        self._build_ui()
        self._bind_keys()
        self._scan_folder(DEFAULT_MUSIC_DIR, add_missing=True)
        self.refresh_playlist()
        self._apply_volume()

        win.bind("<Destroy>", self._on_destroy, add="+")
        self._tick()

    # ------------------------------------------------------------------ настройки
    def _load_settings(self):
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        self.volume = float(data.get("volume", self.volume))
        self.shuffle = bool(data.get("shuffle", False))
        rep = data.get("repeat", "off")
        self.repeat = rep if rep in REPEAT_MODES else "off"
        for raw in data.get("tracks", []):
            p = Path(raw)
            if p.is_file() and p not in self.tracks:
                self.tracks.append(p)

    def _save_settings(self):
        try:
            SETTINGS_FILE.write_text(
                json.dumps(
                    {
                        "volume": self.volume,
                        "shuffle": self.shuffle,
                        "repeat": self.repeat,
                        "tracks": [str(p) for p in self.tracks],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    # ------------------------------------------------------------------ UI
    def _btn(self, parent, text, cmd, width=3, fg=TEXT, font=("Segoe UI Symbol", 13)):
        return tk.Button(
            parent, text=text, command=cmd, width=width, bg=PANEL, fg=fg,
            activebackground="#282828", activeforeground=ACCENT, relief="flat",
            bd=0, highlightthickness=0, font=font, cursor="hand2", takefocus=0,
        )

    def _build_ui(self):
        win = self.win
        win.configure(bg=BG)
        try:
            win.minsize(640, 460)
        except Exception:
            pass

        # шапка
        header = tk.Frame(win, bg=PANEL, height=52)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, text="YARDENOFY", bg=PANEL, fg=ACCENT,
                 font=("Arial", 15, "bold")).pack(side="left", padx=16)
        engine = "Pygame Mixer: OK" if HAS_PYGAME else "Demo Mode (нет pygame)"
        tk.Label(header, text=engine, bg=PANEL, fg="#888888",
                 font=("Arial", 9)).pack(side="right", padx=16)

        # нижняя панель — пакуем до центра, чтобы её не выдавливало
        bottom = tk.Frame(win, bg=PANEL, height=120)
        bottom.pack(side="bottom", fill="x")
        bottom.pack_propagate(False)

        progress = tk.Frame(bottom, bg=PANEL)
        progress.pack(fill="x", padx=20, pady=(8, 2))
        self.time_cur = tk.Label(progress, text="00:00", bg=PANEL, fg="#aaaaaa", font=("Arial", 9))
        self.time_cur.pack(side="left")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.seek_slider = tk.Scale(
            progress, from_=0, to=100, orient="horizontal", showvalue=False,
            variable=self.progress_var, command=self._on_slider_move,
            bg=PANEL, fg=ACCENT, activebackground=ACCENT, troughcolor="#333333",
            highlightthickness=0, bd=0, takefocus=0,
        )
        self.seek_slider.pack(side="left", fill="x", expand=True, padx=10)
        self.seek_slider.bind("<ButtonPress-1>", lambda e: setattr(self, "seeking", True))
        self.seek_slider.bind("<ButtonRelease-1>", self._on_slider_release)
        self.time_tot = tk.Label(progress, text="00:00", bg=PANEL, fg="#aaaaaa", font=("Arial", 9))
        self.time_tot.pack(side="right")

        controls = tk.Frame(bottom, bg=PANEL)
        controls.pack(fill="x", padx=20, pady=(2, 8))

        left_ctrl = tk.Frame(controls, bg=PANEL)
        left_ctrl.pack(side="left")
        self.shuffle_btn = self._btn(left_ctrl, "Shuffle", self.toggle_shuffle, width=8,
                                     font=("Arial", 9, "bold"))
        self.shuffle_btn.pack(side="left", padx=2)
        self.repeat_btn = self._btn(left_ctrl, REPEAT_LABELS[self.repeat], self.cycle_repeat,
                                    width=13, font=("Arial", 9, "bold"))
        self.repeat_btn.pack(side="left", padx=2)

        center = tk.Frame(controls, bg=PANEL)
        center.place(relx=0.5, rely=0.5, anchor="center")
        self._btn(center, "⏮", self.prev_track).pack(side="left", padx=2)
        self._btn(center, "-10", lambda: self.seek_by(-10), width=3,
                  font=("Arial", 9, "bold")).pack(side="left", padx=2)
        self.play_btn = self._btn(center, "▶", self.toggle_play, width=4, fg=ACCENT,
                                  font=("Segoe UI Symbol", 17))
        self.play_btn.pack(side="left", padx=4)
        self._btn(center, "+10", lambda: self.seek_by(10), width=3,
                  font=("Arial", 9, "bold")).pack(side="left", padx=2)
        self._btn(center, "⏭", self.next_track).pack(side="left", padx=2)
        self._btn(center, "⏹", self.stop).pack(side="left", padx=2)

        vol = tk.Frame(controls, bg=PANEL)
        vol.pack(side="right")
        self.mute_btn = self._btn(vol, "🔊", self.toggle_mute, width=3)
        self.mute_btn.pack(side="left")
        self.vol_var = tk.DoubleVar(value=self.volume * 100)
        self.vol_slider = tk.Scale(
            vol, from_=0, to=100, orient="horizontal", showvalue=False, length=100,
            variable=self.vol_var, command=self._on_volume, bg=PANEL, fg=ACCENT,
            activebackground=ACCENT, troughcolor="#333333", highlightthickness=0,
            bd=0, takefocus=0,
        )
        self.vol_slider.pack(side="left")

        # центр
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=10)

        left = tk.Frame(body, bg=PANEL)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))

        top = tk.Frame(left, bg=PANEL)
        top.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(top, text="Плейлист", bg=PANEL, fg="white",
                 font=("Arial", 12, "bold")).pack(side="left")
        self._btn(top, "Очистить", self.clear_playlist, width=8,
                  font=("Arial", 9)).pack(side="right", padx=2)
        self._btn(top, "+ Папка", self.add_folder, width=8,
                  font=("Arial", 9)).pack(side="right", padx=2)
        self._btn(top, "+ Файлы", self.add_files, width=8, fg=ACCENT,
                  font=("Arial", 9, "bold")).pack(side="right", padx=2)

        search_row = tk.Frame(left, bg=PANEL)
        search_row.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(search_row, text="Поиск:", bg=PANEL, fg=MUTED,
                 font=("Arial", 9)).pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_playlist())
        self.search_entry = tk.Entry(
            search_row, textvariable=self.search_var, bg="#242424", fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Arial", 10),
        )
        self.search_entry.pack(side="left", fill="x", expand=True, padx=6, ipady=3)

        list_wrap = tk.Frame(left, bg=PANEL)
        list_wrap.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        scroll = tk.Scrollbar(list_wrap)
        scroll.pack(side="right", fill="y")
        self.listbox = tk.Listbox(
            list_wrap, bg=PANEL, fg=TEXT, selectbackground="#282828",
            selectforeground=ACCENT, font=("Arial", 11), relief="flat",
            highlightthickness=0, activestyle="none", yscrollcommand=scroll.set,
            selectmode="extended",
        )
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.listbox.yview)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        self.listbox.bind("<Return>", self._on_double_click)
        self.listbox.bind("<Delete>", lambda e: self.remove_selected())
        self.listbox.bind("<Button-3>", self._on_right_click)

        self.menu = tk.Menu(self.win, tearoff=0)
        self.menu.add_command(label="Играть", command=self._play_selected)
        self.menu.add_command(label="Удалить из плейлиста", command=self.remove_selected)

        right = tk.Frame(body, bg=PANEL, width=270)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)

        cover = tk.Canvas(right, width=160, height=160, bg="#242424",
                          highlightthickness=1, highlightbackground="#333333")
        cover.pack(pady=(18, 10))
        cover.create_oval(30, 30, 130, 130, fill=ACCENT, outline="")
        cover.create_oval(68, 68, 92, 92, fill=PANEL, outline="")
        cover.create_text(80, 148, text="YARDEN AUDIO", fill="#b3b3b3", font=("Arial", 8, "bold"))

        self.title_lbl = tk.Label(right, text="Трек не выбран", bg=PANEL, fg="white",
                                  font=("Arial", 11, "bold"), wraplength=240, justify="center")
        self.title_lbl.pack(padx=10, pady=(2, 2))
        self.sub_lbl = tk.Label(right, text="Добавь треки в папку Music", bg=PANEL, fg=MUTED,
                                font=("Arial", 9), wraplength=240, justify="center")
        self.sub_lbl.pack(padx=10)
        self.eq_lbl = tk.Label(right, text=EQ_CHARS[0] * 7, bg=PANEL, fg=ACCENT,
                               font=("Consolas", 18, "bold"))
        self.eq_lbl.pack(pady=14)
        self.count_lbl = tk.Label(right, text="", bg=PANEL, fg="#666666", font=("Arial", 9))
        self.count_lbl.pack(side="bottom", pady=8)

        self._update_toggle_buttons()

    def _bind_keys(self):
        w = self.win

        def guard(fn):
            def handler(event):
                if isinstance(self.win.focus_get(), tk.Entry):
                    return
                fn()
                return "break"
            return handler

        w.bind("<space>", guard(self.toggle_play))
        w.bind("<Left>", guard(lambda: self.seek_by(-5)))
        w.bind("<Right>", guard(lambda: self.seek_by(5)))
        w.bind("<Up>", guard(lambda: self._nudge_volume(5)))
        w.bind("<Down>", guard(lambda: self._nudge_volume(-5)))
        w.bind("<n>", guard(self.next_track))
        w.bind("<p>", guard(self.prev_track))
        w.bind("<m>", guard(self.toggle_mute))
        w.bind("<Control-f>", lambda e: (self.search_entry.focus_set(), "break")[1])
        w.bind("<Escape>", lambda e: (self.search_var.set(""), self.win.focus_set()))

    # ------------------------------------------------------------------ метаданные
    def meta(self, path: Path) -> dict:
        cached = self.meta_cache.get(path)
        if cached:
            return cached
        info = {"title": path.stem, "artist": "", "length": None}
        if MutagenFile is not None:
            try:
                audio = MutagenFile(str(path), easy=True)
                if audio is not None:
                    if audio.info and getattr(audio.info, "length", 0) > 0:
                        info["length"] = float(audio.info.length)
                    tags = audio.tags or {}
                    t = tags.get("title")
                    a = tags.get("artist")
                    if t:
                        info["title"] = str(t[0])
                    if a:
                        info["artist"] = str(a[0])
            except Exception:
                pass
        if info["length"] is None and HAS_PYGAME:
            try:
                if path.stat().st_size < 30 * 1024 * 1024:  # не грузим огромные файлы в память
                    length = float(pygame.mixer.Sound(str(path)).get_length())
                    if length > 0:
                        info["length"] = length
            except Exception:
                pass
        self.meta_cache[path] = info
        return info

    def display_name(self, path: Path) -> str:
        m = self.meta(path)
        return f"{m['artist']} — {m['title']}" if m["artist"] else m["title"]

    # ------------------------------------------------------------------ плейлист
    def _scan_folder(self, folder: Path, add_missing=False, recursive=False):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            it = folder.rglob("*") if recursive else folder.iterdir()
            found = sorted(
                (p for p in it if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS),
                key=lambda p: p.name.lower(),
            )
        except Exception:
            return 0
        known = {p.resolve() for p in self.tracks}
        added = 0
        for p in found:
            if p.resolve() not in known:
                self.tracks.append(p)
                known.add(p.resolve())
                added += 1
        return added

    def refresh_playlist(self):
        query = self.search_var.get().strip().lower() if hasattr(self, "search_var") else ""
        self.listbox.delete(0, tk.END)
        self.view = []
        if not self.tracks:
            self.listbox.insert(tk.END, "  [Плейлист пуст — нажми '+ Файлы' или '+ Папка']")
            self.count_lbl.config(text="")
            return
        for idx, path in enumerate(self.tracks):
            name = self.display_name(path)
            if query and query not in name.lower():
                continue
            marker = "▶ " if idx == self.current_idx and self.is_playing else f"{idx + 1:02d}. "
            self.listbox.insert(tk.END, marker + name)
            self.view.append(idx)
        self.count_lbl.config(text=f"Треков: {len(self.tracks)}")
        if self.current_idx in self.view:
            pos = self.view.index(self.current_idx)
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(pos)
            self.listbox.see(pos)
        self._save_settings()

    def add_files(self):
        paths = filedialog.askopenfilenames(
            parent=self.win, title="Выберите аудиофайлы",
            filetypes=[("Аудио / медиа", "*.mp3 *.wav *.ogg *.flac *.m4a *.mp4"),
                       ("Все файлы", "*.*")],
        )
        if not paths:
            return
        known = {p.resolve() for p in self.tracks}
        for raw in paths:
            p = Path(raw)
            if p.resolve() not in known:
                self.tracks.append(p)
                known.add(p.resolve())
        self.refresh_playlist()

    def add_folder(self):
        folder = filedialog.askdirectory(parent=self.win, title="Выберите папку с музыкой")
        if not folder:
            return
        added = self._scan_folder(Path(folder), recursive=True)
        if not added:
            messagebox.showinfo("Yardenofy", "Новых аудиофайлов не найдено.", parent=self.win)
        self.refresh_playlist()

    def remove_selected(self):
        sel = self.listbox.curselection()
        if not self.view or not sel:
            return
        to_remove = sorted({self.view[i] for i in sel if i < len(self.view)}, reverse=True)
        for idx in to_remove:
            if idx == self.current_idx:
                self.stop()
                self.current_idx = -1
            elif idx < self.current_idx:
                self.current_idx -= 1
            del self.tracks[idx]
        self.history.clear()
        self.refresh_playlist()

    def clear_playlist(self):
        if self.tracks and not messagebox.askyesno("Yardenofy", "Очистить весь плейлист?",
                                                  parent=self.win):
            return
        self.stop()
        self.tracks.clear()
        self.history.clear()
        self.current_idx = -1
        self.title_lbl.config(text="Трек не выбран")
        self.sub_lbl.config(text="Добавь треки в папку Music")
        self.refresh_playlist()

    def _selected_track_index(self):
        sel = self.listbox.curselection()
        if self.view and sel and sel[0] < len(self.view):
            return self.view[sel[0]]
        return None

    def _on_double_click(self, _event=None):
        self._play_selected()

    def _play_selected(self):
        idx = self._selected_track_index()
        if idx is not None:
            self.play_index(idx)

    def _on_right_click(self, event):
        i = self.listbox.nearest(event.y)
        if 0 <= i < self.listbox.size():
            if i not in self.listbox.curselection():
                self.listbox.selection_clear(0, tk.END)
                self.listbox.selection_set(i)
            self.menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------------------------------ воспроизведение
    def position(self) -> float:
        if self.is_playing and not self.is_paused:
            return min(self.duration, self.offset + (time.time() - self.start_ts))
        return self.offset

    def _pg_play_from(self, sec: float):
        try:
            pygame.mixer.music.play(start=sec)
        except Exception:
            pygame.mixer.music.play()
            if sec > 0:
                try:
                    pygame.mixer.music.set_pos(sec)
                except Exception:
                    pass

    def play_index(self, index: int, push_history=True):
        if not self.tracks:
            messagebox.showinfo("Yardenofy", "Сначала добавь треки в плейлист.", parent=self.win)
            return
        index %= len(self.tracks)
        path = self.tracks[index]
        if not path.is_file():
            self.sub_lbl.config(text="Файл не найден")
            return

        if push_history and self.current_idx >= 0 and self.current_idx != index:
            self.history.append(self.current_idx)
            del self.history[:-100]

        m = self.meta(path)
        self.duration = m["length"] or 180.0

        if HAS_PYGAME:
            try:
                pygame.mixer.music.load(str(path))
                self._pg_play_from(0.0)
                self._apply_volume()
            except Exception:
                self.is_playing = False
                self.is_paused = False
                self.current_idx = index
                self.title_lbl.config(text=self.display_name(path))
                self.sub_lbl.config(text=f"Не удалось воспроизвести ({path.suffix.upper().lstrip('.')} не поддерживается?)")
                self.play_btn.config(text="▶")
                self.refresh_playlist()
                return

        self.current_idx = index
        self.offset = 0.0
        self.start_ts = time.time()
        self.is_playing = True
        self.is_paused = False
        self.seeking = False

        self._set_slider(0.0)
        self.time_cur.config(text="00:00")
        self.time_tot.config(text=_format_time(self.duration))
        self.title_lbl.config(text=m["title"])
        sub = f"{m['artist']} • " if m["artist"] else ""
        self.sub_lbl.config(text=f"{sub}Формат: {path.suffix.upper().lstrip('.')}")
        self.play_btn.config(text="⏸")
        self.refresh_playlist()

    def toggle_play(self):
        if not self.tracks:
            self.add_files()
            return
        if self.current_idx < 0 or not self.is_playing:
            sel = self._selected_track_index()
            self.play_index(sel if sel is not None else max(0, self.current_idx))
            return
        if self.is_paused:
            self.is_paused = False
            self.start_ts = time.time()
            if HAS_PYGAME:
                pygame.mixer.music.unpause()
            self.play_btn.config(text="⏸")
        else:
            self.offset = self.position()
            self.is_paused = True
            if HAS_PYGAME:
                pygame.mixer.music.pause()
            self.play_btn.config(text="▶")

    def stop(self):
        if HAS_PYGAME:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        self.is_playing = False
        self.is_paused = False
        self.offset = 0.0
        self._set_slider(0.0)
        self.time_cur.config(text="00:00")
        self.play_btn.config(text="▶")
        self.eq_lbl.config(text=EQ_CHARS[0] * 7)
        self.refresh_playlist()

    def _next_index(self, auto=False):
        n = len(self.tracks)
        if n == 0:
            return None
        if auto and self.repeat == "one":
            return self.current_idx
        if self.shuffle and n > 1:
            return random.choice([i for i in range(n) if i != self.current_idx])
        nxt = self.current_idx + 1
        if nxt >= n:
            if auto and self.repeat == "off":
                return None
            nxt = 0
        return nxt

    def next_track(self):
        idx = self._next_index()
        if idx is not None:
            self.play_index(idx)

    def prev_track(self):
        if not self.tracks:
            return
        if self.is_playing and self.position() > 3:
            self._seek_to(0.0)
            return
        if self.history:
            self.play_index(self.history.pop(), push_history=False)
        else:
            self.play_index((self.current_idx - 1) % len(self.tracks), push_history=False)

    # ------------------------------------------------------------------ перемотка
    def _seek_to(self, target: float):
        if self.current_idx < 0 or not self.tracks or not self.is_playing:
            return
        target = max(0.0, min(self.duration - 0.5, target))
        self.offset = target
        self.start_ts = time.time()
        if HAS_PYGAME:
            try:
                self._pg_play_from(target)
                if self.is_paused:
                    pygame.mixer.music.pause()
            except Exception:
                pass
        self.time_cur.config(text=_format_time(target))
        self._set_slider(target / max(1.0, self.duration) * 100)

    def seek_by(self, delta: float):
        if self.is_playing:
            self._seek_to(self.position() + delta)

    def _set_slider(self, pct: float):
        self.programmatic = True
        try:
            self.progress_var.set(pct)
        finally:
            self.programmatic = False

    def _on_slider_move(self, val):
        if self.programmatic or not self.seeking:
            return
        target = float(val) / 100.0 * max(1.0, self.duration)
        self.time_cur.config(text=_format_time(target))

    def _on_slider_release(self, _event):
        pct = float(self.seek_slider.get())
        self.seeking = False
        self._seek_to(pct / 100.0 * max(1.0, self.duration))

    # ------------------------------------------------------------------ громкость и режимы
    def _apply_volume(self):
        if HAS_PYGAME:
            try:
                pygame.mixer.music.set_volume(self.volume)
            except Exception:
                pass
        self.mute_btn.config(text="🔇" if self.volume <= 0.001 else "🔊")

    def _on_volume(self, val):
        self.volume = max(0.0, min(1.0, float(val) / 100.0))
        if self.volume > 0:
            self.prev_volume = self.volume
        self._apply_volume()
        self._save_settings()

    def _nudge_volume(self, delta: int):
        self.vol_var.set(max(0, min(100, self.vol_var.get() + delta)))

    def toggle_mute(self):
        if self.volume > 0.001:
            self.prev_volume = self.volume
            self.vol_var.set(0)
        else:
            self.vol_var.set(max(10, self.prev_volume * 100))

    def toggle_shuffle(self):
        self.shuffle = not self.shuffle
        self._update_toggle_buttons()
        self._save_settings()

    def cycle_repeat(self):
        self.repeat = REPEAT_MODES[(REPEAT_MODES.index(self.repeat) + 1) % len(REPEAT_MODES)]
        self._update_toggle_buttons()
        self._save_settings()

    def _update_toggle_buttons(self):
        self.shuffle_btn.config(fg=ACCENT if self.shuffle else TEXT)
        self.repeat_btn.config(text=REPEAT_LABELS[self.repeat],
                               fg=ACCENT if self.repeat != "off" else TEXT)

    # ------------------------------------------------------------------ цикл обновления
    def _track_finished(self) -> bool:
        pos = self.position()
        if HAS_PYGAME:
            try:
                return (not pygame.mixer.music.get_busy()) and pos > 1.0
            except Exception:
                return pos >= self.duration
        return pos >= self.duration

    def _tick(self):
        if not self.alive:
            return
        try:
            if self.is_playing:
                pos = self.position()
                if not self.seeking:
                    self.time_cur.config(text=_format_time(pos))
                    self._set_slider(pos / max(1.0, self.duration) * 100)
                if not self.is_paused:
                    self.eq_lbl.config(text="".join(random.choice(EQ_CHARS) for _ in range(7)))
                    if self._track_finished():
                        nxt = self._next_index(auto=True)
                        if nxt is None:
                            self.stop()
                        else:
                            self.play_index(nxt)
        except tk.TclError:
            return
        self.win.after(200, self._tick)

    def _on_destroy(self, event):
        if event.widget is not self.win:
            return
        self.alive = False
        self._save_settings()
        if HAS_PYGAME:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass


def open_yardenofy(create_window):
    win = create_window("Yardenofy — Music", 800, 540)
    if not win:
        return None
    return Yardenofy(win)


if __name__ == "__main__":
    root = tk.Tk()

    def _create_window(title, w, h):
        root.title(title)
        root.geometry(f"{w}x{h}")
        return root

    open_yardenofy(_create_window)
    root.mainloop()