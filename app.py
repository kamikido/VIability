"""Единый хаб-лаунчер и динамический оптимизатор v0.1.0 в стиле NVIDIA App.

Только стандартная библиотека Python (tkinter), без внешних зависимостей.
Управление (bindings.ini / controls.ini) и сохранения не изменяются.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from app_paths import get_data_dir
from community_stats import load_samples
from config_io import (
    apply_profile,
    build_target_settings,
    clear_backups,
    has_backup,
    has_original_backup,
    load_profiles,
    parse_lmb_options,
    read_current_state,
    restore_backup,
)
from detect_fork import (
    ForkInfo,
    add_saved_folder,
    clear_hidden_folders,
    detect_fork,
    discover_forks,
    expand_folder_to_forks,
    load_hidden_folders,
    remove_saved_folder,
)
from detect_system import SystemInfo, build_advisor_warnings, detect_system, get_os_display_name
from diagnostics import export_diagnostics_zip, get_primary_log_dir
from launcher import launch_fork
from profile_engine import (
    STEP_COUNT,
    RecommendationResult,
    recommend_profile,
    step_name,
)

# Тёмная палитра NVIDIA App
SIDEBAR_BG = "#141414"
BG = "#111111"
APP_VERSION = "0.2.9"
SURFACE = "#181818"
SURFACE_HOVER = "#232323"
ROW_ACTIVE = "#262626"
MENU_BG = "#1F1F1F"
DIVIDER = "#292929"
CAT_BG = "#1E1E1E"
TEXT = "#EDEDED"
MUTED = "#8E8E8E"
ACCENT = "#76B900"
ACCENT_HOVER = "#89D400"
WARN = "#E5B44B"

CORE_KEYS = [
    "console",
    "resolution",
    "upscaler",
    "upscaler_mode",
    "frame_rate",
    "frame_generation",
    "frame_generator",
    "ray_reconstruction",
]

VALUE_RU = {
    "series-s": "Series S",
    "series-x": "Series X",
    "ps5-pro": "PS5 Pro",
    "native": "Натив (DLAA)",
    "ultra quality": "Ультра-качество",
    "quality": "Качество",
    "balanced": "Баланс",
    "performance": "Производительность",
    "ultra performance": "Макс. скорость",
    "dlss": "DLSS",
    "fsr": "FSR",
    "xess": "XeSS",
    "on": "Вкл.",
    "off": "Выкл.",
    "true": "Вкл.",
    "false": "Выкл.",
    "low": "Низкое",
    "medium": "Среднее",
    "high": "Высокое",
    "ultra": "Ультра",
    "sharp": "Чёткие",
    "soft": "Мягкие",
    "boost": "Усиленный",
    "default": "По умолчанию",
    "unlimited": "Без лимита",
    "auto": "Авто",
    "normal": "Обычный",
    "hardware": "Аппаратная",
    "software": "Программная",
    "ru": "Русский",
    "en": "Английский",
}


def fmt_val(v: str) -> str:
    return VALUE_RU.get(v.strip().lower(), v)


class CleanSlider(tk.Canvas):
    """Минималистичный ползунок на 25 точек (0..24) с зелёным маркером ▲ Рекомендовано."""

    def __init__(self, master: tk.Widget, count: int, on_change):
        super().__init__(master, height=62, bg=SURFACE, highlightthickness=0, cursor="hand2")
        self.count = max(count, 2)
        self.on_change = on_change
        self.selected = 0
        self.recommended = 0
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Button-1>", self._pick)
        self.bind("<B1-Motion>", self._pick)

    def _xs(self) -> list[float]:
        w = max(self.winfo_width(), 320)
        pad_l, pad_r = 44, 44
        return [pad_l + (w - pad_l - pad_r) * i / (self.count - 1) for i in range(self.count)]

    def _pick(self, event) -> None:
        xs = self._xs()
        idx = min(range(len(xs)), key=lambda i: abs(xs[i] - event.x))
        if idx != self.selected:
            self.selected = idx
            self.redraw()
            self.on_change(idx)

    def set_state(self, selected: int, recommended: int) -> None:
        self.selected = selected
        self.recommended = recommended
        self.redraw()

    def _draw_speed_icon(self, cx: float, cy: float) -> None:
        r = 7
        self.create_arc(cx - r, cy - r, cx + r, cy + r, start=-35, extent=250, style="arc", outline=MUTED, width=1.4)
        self.create_line(cx, cy, cx + 4, cy - 3, fill=MUTED, width=1.4)
        self.create_oval(cx - 1.2, cy - 1.2, cx + 1.2, cy + 1.2, fill=MUTED, outline=MUTED)

    def _draw_hq_icon(self, cx: float, cy: float) -> None:
        self.create_rectangle(cx - 8, cy - 6, cx + 8, cy + 6, outline=MUTED, width=1.2)
        self.create_text(cx, cy + 0.5, text="HQ", fill=MUTED, font=("Segoe UI", 6, "bold"))

    def redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 320)
        xs = self._xs()
        y = 32

        self.create_text(4, 10, text="Производительность", fill=MUTED, anchor="w", font=("Segoe UI", 8))
        self.create_text(w - 4, 10, text="Качество", fill=MUTED, anchor="e", font=("Segoe UI", 8))

        self._draw_speed_icon(14, y)
        self._draw_hq_icon(w - 14, y)

        for i in range(self.count - 1):
            col = ACCENT if i < self.selected else "#3F3F3F"
            self.create_line(xs[i] + 3, y, xs[i + 1] - 3, y, fill=col, width=2)

        for i, x in enumerate(xs):
            if i == self.selected:
                self.create_oval(x - 10, y - 10, x + 10, y + 10, fill="", outline="#517A0A", width=2)
                self.create_oval(x - 5, y - 5, x + 5, y + 5, fill=ACCENT, outline=ACCENT)
            if i == self.recommended:
                self.create_polygon(x, y + 9, x - 4, y + 15, x + 4, y + 15, fill=ACCENT)
                self.create_text(x, y + 25, text="Рекомендовано", fill=TEXT, font=("Segoe UI", 8))


class NvidiaStyleApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("VIability")
        self.geometry("1140x760")
        self.minsize(960, 640)
        self.configure(bg=BG)
        self._apply_window_icon()

        self.profiles = load_profiles()
        self.labels_ru: dict[str, str] = self.profiles.get("labels_ru", {})
        self.categories: dict[str, list[str]] = self.profiles.get("categories", {})
        self.base_options: dict[str, list[str]] = self.profiles.get("options", {})

        self.sys_info: SystemInfo = detect_system()
        self.manual_overrides: dict[str, str] = {}
        self.show_extra = False
        self.search_var = tk.StringVar(value="")
        self.active_page = "graphics"
        self.system_tab = "info"

        self.forks: list[ForkInfo] = discover_forks()
        self.active_fork_idx = 0 if self.forks else -1
        self._lmb_opts_cache: dict[str, list[str]] = {}
        self._stats_data = load_samples(force_refresh=False, allow_network=False)
        self._applied_custom_for_fork: dict[str, dict[str, str]] = {}

        if self.current_fork:
            try:
                usage = shutil.disk_usage(str(self.current_fork.root_dir))
                self.sys_info.disk_free_gb = round(usage.free / (1024 ** 3), 1)
            except Exception:
                pass
            self.recommendation: RecommendationResult = recommend_profile(
                self.sys_info,
                fork_id=self.current_fork.fork_id,
                stats_data=self._stats_data,
                allow_network=False,
            )
        else:
            self.recommendation = recommend_profile(self.sys_info)
        self.rec_index: int = self.recommendation.step_index
        self.selected_index: int = self.rec_index

        self._build_layout()
        self._render_sidebar()
        self._switch_page("graphics")
        self._start_background_stats_refresh()

    def _apply_window_icon(self) -> None:
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
        ico_path = base / "icon.ico"
        if ico_path.exists():
            try:
                self.iconbitmap(default=str(ico_path))
            except Exception:
                pass
        png_path = base / "icon.png"
        if png_path.exists():
            try:
                self._icon_photo = tk.PhotoImage(file=str(png_path))
                self.iconphoto(True, self._icon_photo)
            except Exception:
                pass

    def _start_background_stats_refresh(self) -> None:
        """Тихо обновить открытую базу с учётом 72-часового TTL, не блокируя UI."""
        def _worker() -> None:
            data = load_samples(force_refresh=False, allow_network=True)
            if data:
                self._stats_data = data
                self.after(0, self._apply_stats_to_current_fork)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_stats_to_current_fork(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        self.recommendation = recommend_profile(
            self.sys_info,
            fork_id=fk.fork_id,
            stats_data=self._stats_data,
            allow_network=False,
        )
        new_rec = self.recommendation.step_index
        if new_rec != self.rec_index:
            was_at_rec = self.selected_index == self.rec_index and not self.manual_overrides
            self.rec_index = new_rec
            if was_at_rec:
                self.selected_index = new_rec
            self.slider.set_state(self.selected_index, self.rec_index)
        self._refresh_card_and_table()

    @property
    def current_fork(self) -> ForkInfo | None:
        if 0 <= self.active_fork_idx < len(self.forks):
            return self.forks[self.active_fork_idx]
        return None

    def _get_options_for_key(self, fork: ForkInfo, key: str) -> list[str]:
        if fork.fork_id == "lmb_091":
            if not self._lmb_opts_cache and fork.settings_ini and fork.settings_ini.exists():
                self._lmb_opts_cache = parse_lmb_options(fork.settings_ini)
            if key in self._lmb_opts_cache:
                return self._lmb_opts_cache[key]
        return self.base_options.get(key, [])

    def _build_layout(self) -> None:
        self.sidebar = tk.Frame(self, bg=SIDEBAR_BG, width=82)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.main = tk.Frame(self, bg=BG)
        self.main.pack(side="left", fill="both", expand=True)

        topbar = tk.Frame(self.main, bg=BG, height=58, padx=26)
        topbar.pack(fill="x")
        topbar.pack_propagate(False)
        self.page_title = tk.Label(topbar, text="Графика", fg=TEXT, bg=BG, font=("Segoe UI", 17))
        self.page_title.pack(side="left", pady=12)

        tk.Frame(self.main, bg=DIVIDER, height=1).pack(fill="x")

        self.graphics_page = tk.Frame(self.main, bg=BG)
        self.system_page = tk.Frame(self.main, bg=BG)

        self._build_graphics_page()
        self._build_system_page()

    def _render_sidebar(self) -> None:
        for w in self.sidebar.winfo_children():
            w.destroy()

        tk.Frame(self.sidebar, bg=SIDEBAR_BG, height=20).pack()
        for page_id, label in [("graphics", "Графика"), ("system", "Система")]:
            active = self.active_page == page_id
            row = tk.Frame(self.sidebar, bg=SURFACE_HOVER if active else SIDEBAR_BG, height=64, cursor="hand2")
            row.pack(fill="x", pady=2)
            row.pack_propagate(False)

            if active:
                tk.Frame(row, bg=ACCENT, width=3).pack(side="left", fill="y")
            inner = tk.Frame(row, bg=row["bg"])
            inner.pack(expand=True, fill="both")

            ico = tk.Canvas(inner, width=26, height=24, bg=row["bg"], highlightthickness=0)
            ico.pack(pady=(12, 2))
            col = ACCENT if active else MUTED
            if page_id == "graphics":
                ico.create_line(4, 6, 22, 6, fill=col, width=2)
                ico.create_oval(14, 3, 20, 9, fill=row["bg"], outline=col, width=2)
                ico.create_line(4, 12, 22, 12, fill=col, width=2)
                ico.create_oval(7, 9, 13, 15, fill=row["bg"], outline=col, width=2)
                ico.create_line(4, 18, 22, 18, fill=col, width=2)
                ico.create_oval(12, 15, 18, 21, fill=row["bg"], outline=col, width=2)
            else:
                ico.create_rectangle(4, 4, 22, 16, outline=col, width=2)
                ico.create_line(13, 16, 13, 20, fill=col, width=2)
                ico.create_line(8, 20, 18, 20, fill=col, width=2)

            lbl = tk.Label(inner, text=label, fg=TEXT if active else MUTED, bg=row["bg"], font=("Segoe UI", 8))
            lbl.pack()

            for widget in (row, inner, ico, lbl):
                widget.bind("<Button-1>", lambda _e, pid=page_id: self._switch_page(pid))

    def _switch_page(self, page_id: str) -> None:
        self.active_page = page_id
        self.graphics_page.pack_forget()
        self.system_page.pack_forget()
        self._render_sidebar()

        if page_id == "graphics":
            self.page_title.config(text="Графика")
            self.graphics_page.pack(fill="both", expand=True)
            self._refresh_graphics()
        else:
            self.page_title.config(text="Система")
            self.system_page.pack(fill="both", expand=True)
            self._refresh_system_page()

    def _build_graphics_page(self) -> None:
        tabbar = tk.Frame(self.graphics_page, bg=BG, padx=26)
        tabbar.pack(fill="x", pady=(10, 0))
        tab = tk.Frame(tabbar, bg=BG)
        tab.pack(side="left")
        tk.Label(tab, text="Программные настройки", fg=TEXT, bg=BG, font=("Segoe UI", 10)).pack(pady=(4, 8), padx=8)
        tk.Frame(tab, bg=ACCENT, height=2).pack(fill="x")
        tk.Frame(self.graphics_page, bg=DIVIDER, height=1).pack(fill="x")

        body = tk.Frame(self.graphics_page, bg=BG, padx=26, pady=18)
        body.pack(fill="both", expand=True)

        # Левая колонка: список форков
        left = tk.Frame(body, bg=BG, width=230)
        left.pack(side="left", fill="y", padx=(0, 22))
        left.pack_propagate(False)

        lhdr = tk.Frame(left, bg=BG)
        lhdr.pack(fill="x", pady=(0, 10))
        self.list_count = tk.Label(lhdr, text="0/0 Программы", fg=TEXT, bg=BG, font=("Segoe UI", 9, "bold"))
        self.list_count.pack(side="left")
        self.btn_list_menu = tk.Button(
            lhdr,
            text="⋮",
            command=self._open_list_menu,
            bg=BG,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 11, "bold"),
            padx=5,
            cursor="hand2",
        )
        self.btn_list_menu.pack(side="right")
        tk.Button(
            lhdr,
            text="+",
            command=self._add_folder,
            bg=BG,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 12),
            padx=6,
            cursor="hand2",
        ).pack(side="right")

        self.list_frame = tk.Frame(left, bg=BG)
        self.list_frame.pack(fill="both", expand=True)

        # Правая колонка: карточка форка + прокручиваемая таблица
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        self.top_card = tk.Frame(right, bg=SURFACE, padx=20, pady=16)
        self.top_card.pack(fill="x", pady=(0, 12))

        row1 = tk.Frame(self.top_card, bg=SURFACE)
        row1.pack(fill="x")
        self.fork_title = tk.Label(row1, text="Не выбрано", fg=TEXT, bg=SURFACE, font=("Segoe UI", 13))
        self.fork_title.pack(side="left")
        self.fork_tag = tk.Label(row1, text="", fg=WARN, bg=SURFACE, font=("Segoe UI", 8))
        self.fork_tag.pack(side="left", padx=(10, 0))

        # Кнопка «⋮» (меню действий) и «ИГРАТЬ»
        self.btn_more_menu = tk.Button(
            row1,
            text="⋮",
            command=self._open_fork_menu,
            bg=SURFACE,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 11, "bold"),
            padx=8,
            cursor="hand2",
        )
        self.btn_more_menu.pack(side="right")

        self.btn_play = tk.Button(
            row1,
            text="ИГРАТЬ",
            command=lambda: self._on_launch(open_native_launcher=False),
            bg=SURFACE,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=ACCENT,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=12,
            cursor="hand2",
        )
        self.btn_play.pack(side="right", padx=(0, 4))

        tk.Frame(self.top_card, bg=DIVIDER, height=1).pack(fill="x", pady=(12, 12))

        row2 = tk.Frame(self.top_card, bg=SURFACE)
        row2.pack(fill="x")
        self.status_dot = tk.Label(row2, text="●", fg=MUTED, bg=SURFACE, font=("Segoe UI", 12))
        self.status_dot.pack(side="left", padx=(0, 8))
        self.status_text = tk.Label(row2, text="Выбери папку с форком", fg=TEXT, bg=SURFACE, font=("Segoe UI", 10))
        self.status_text.pack(side="left")

        self.btn_area = tk.Frame(row2, bg=SURFACE)
        self.btn_area.pack(side="right")

        self.slider = CleanSlider(self.top_card, STEP_COUNT, self._on_slider_change)
        self.slider.pack(fill="x", pady=(14, 0))

        # Панель поиска (видна при раскрытых расширенных параметрах)
        self.search_bar = tk.Frame(right, bg=SURFACE, padx=20, pady=8)
        tk.Label(self.search_bar, text="Поиск:", fg=MUTED, bg=SURFACE, font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        search_entry = tk.Entry(
            self.search_bar,
            textvariable=self.search_var,
            bg=SURFACE_HOVER,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.search_var.trace_add("write", lambda *_a: self._refresh_card_and_table())
        tk.Button(
            self.search_bar,
            text="✕",
            command=lambda: self.search_var.set(""),
            bg=SURFACE,
            fg=MUTED,
            activebackground=SURFACE_HOVER,
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
            padx=6,
            cursor="hand2",
        ).pack(side="right", padx=(6, 0))

        # Прокручиваемая область таблицы настроек
        tbl_outer = tk.Frame(right, bg=SURFACE)
        tbl_outer.pack(fill="both", expand=True)

        self.tbl_canvas = tk.Canvas(tbl_outer, bg=SURFACE, highlightthickness=0)
        self.tbl_scroll = tk.Scrollbar(tbl_outer, orient="vertical", command=self.tbl_canvas.yview)
        self.tbl_canvas.configure(yscrollcommand=self.tbl_scroll.set)

        self.tbl_wrap = tk.Frame(self.tbl_canvas, bg=SURFACE, padx=20, pady=8)
        self.tbl_window = self.tbl_canvas.create_window((0, 0), window=self.tbl_wrap, anchor="nw")

        self.tbl_wrap.bind("<Configure>", lambda _e: self.tbl_canvas.configure(scrollregion=self.tbl_canvas.bbox("all")))
        self.tbl_canvas.bind("<Configure>", lambda e: self.tbl_canvas.itemconfig(self.tbl_window, width=e.width))
        self.tbl_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        self.tbl_canvas.pack(side="left", fill="both", expand=True)
        self.tbl_scroll.pack(side="right", fill="y")

        self.tbl_inner = tk.Frame(self.tbl_wrap, bg=SURFACE)
        self.tbl_inner.pack(fill="x")

        self.btn_more = tk.Button(
            self.tbl_wrap,
            text="Показать больше параметров ⌄",
            command=self._toggle_extra,
            bg=SURFACE_HOVER,
            fg=TEXT,
            activebackground="#303030",
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
            padx=16,
            pady=6,
            cursor="hand2",
        )
        self.btn_more.pack(pady=(12, 10))

    def _on_mousewheel(self, event) -> None:
        if self.active_page == "graphics" and self.tbl_canvas.yview() != (0.0, 1.0):
            self.tbl_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        elif self.active_page == "system" and self.sys_canvas.yview() != (0.0, 1.0):
            self.sys_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _open_list_menu(self) -> None:
        menu = tk.Menu(
            self,
            tearoff=0,
            bg=MENU_BG,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=ACCENT,
            borderwidth=1,
            font=("Segoe UI", 9),
        )
        menu.add_command(label="Обновить список", command=self._refresh_fork_list)
        menu.add_command(label="Добавить папку с форком…", command=self._add_folder)
        if load_hidden_folders():
            menu.add_separator()
            menu.add_command(label="Вернуть скрытые папки", command=self._restore_hidden_folders)
        x = self.btn_list_menu.winfo_rootx()
        y = self.btn_list_menu.winfo_rooty() + self.btn_list_menu.winfo_height()
        menu.tk_popup(x, y)

    def _restore_hidden_folders(self) -> None:
        clear_hidden_folders()
        self._refresh_fork_list()

    def _refresh_fork_list(self) -> None:
        prev_root = self.current_fork.root_dir if self.current_fork else None
        prev_id = self.current_fork.fork_id if self.current_fork else None
        self.forks = discover_forks()
        self.active_fork_idx = 0 if self.forks else -1
        if prev_root and prev_id:
            for i, f in enumerate(self.forks):
                if f.root_dir == prev_root and f.fork_id == prev_id:
                    self.active_fork_idx = i
                    break
        self._lmb_opts_cache.clear()
        self._refresh_graphics()

    def _open_fork_menu(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        menu = tk.Menu(
            self,
            tearoff=0,
            bg=MENU_BG,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=ACCENT,
            borderwidth=1,
            font=("Segoe UI", 9),
        )
        menu.add_command(
            label="Открыть лаунчер сборки",
            command=lambda: self._on_launch(open_native_launcher=True),
        )
        menu.add_command(
            label="Открыть папку",
            command=lambda: os.startfile(str(fk.root_dir)) if os.name == "nt" else None,
        )
        menu.add_command(
            label="Открыть папку с логами",
            command=self._on_open_logs,
        )
        menu.add_command(
            label="Упаковать логи и отчёт…",
            command=self._on_export_logs,
        )
        menu.add_separator()
        if has_backup(fk):
            menu.add_command(
                label="Восстановить последний бэкап",
                command=lambda: self._on_restore("latest"),
            )
        if has_original_backup(fk):
            menu.add_command(
                label="Восстановить исходные настройки",
                command=lambda: self._on_restore("original"),
            )
        if has_backup(fk):
            menu.add_command(label="Очистить бэкапы", command=self._on_clear_backups)
        menu.add_separator()
        menu.add_command(label="Изменить папку…", command=self._add_folder)
        menu.add_command(label="Убрать из списка", command=self._remove_current_fork)
        x = self.btn_more_menu.winfo_rootx()
        y = self.btn_more_menu.winfo_rooty() + self.btn_more_menu.winfo_height()
        menu.tk_popup(x, y)

    def _remove_current_fork(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        remove_saved_folder(fk.root_dir)
        self._applied_custom_for_fork.pop(self._fork_key(fk), None)
        self._refresh_fork_list()

    def _on_clear_backups(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        ok, msg = clear_backups(fk)
        if not ok:
            messagebox.showwarning("Бэкапы", msg)
        self._refresh_card_and_table()

    def _on_launch(self, open_native_launcher: bool = False) -> None:
        fk = self.current_fork
        if not fk:
            return
        ok, msg = launch_fork(fk, open_native_launcher=open_native_launcher)
        if not ok:
            messagebox.showerror("Ошибка запуска", msg)
            return
        if not open_native_launcher:
            self.btn_play.config(text="ЗАПУЩЕНО…", state="disabled")
            self.after(2200, lambda: self.btn_play.config(text="ИГРАТЬ", state="normal" if self.current_fork else "disabled"))

    def _on_open_logs(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        log_dir = get_primary_log_dir(fk)
        if log_dir and log_dir.exists():
            if os.name == "nt":
                os.startfile(str(log_dir))
        else:
            messagebox.showinfo("Логи", "Папка с логами для этой сборки пока не найдена.")

    def _on_export_logs(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        ok, zip_path, msg, log_count = export_diagnostics_zip(fk, self.sys_info, self.recommendation)
        if ok and zip_path is not None:
            messagebox.showinfo(
                "Отчёт сохранён",
                f"Архив с логами и параметрами ПК сохранён:\n\n{zip_path}\n\nСобрано файлов логов: {log_count}",
            )
        else:
            messagebox.showerror("Ошибка", msg)

    def _build_system_page(self) -> None:
        self.sys_tabbar = tk.Frame(self.system_page, bg=BG, padx=26)
        self.sys_tabbar.pack(fill="x", pady=(10, 0))
        tk.Frame(self.system_page, bg=DIVIDER, height=1).pack(fill="x")

        sys_outer = tk.Frame(self.system_page, bg=BG)
        sys_outer.pack(fill="both", expand=True)

        self.sys_canvas = tk.Canvas(sys_outer, bg=BG, highlightthickness=0)
        self.sys_scroll = tk.Scrollbar(sys_outer, orient="vertical", command=self.sys_canvas.yview)
        self.sys_canvas.configure(yscrollcommand=self.sys_scroll.set)

        self.sys_wrap = tk.Frame(self.sys_canvas, bg=BG, padx=26, pady=18)
        self.sys_window = self.sys_canvas.create_window((0, 0), window=self.sys_wrap, anchor="nw")

        self.sys_wrap.bind("<Configure>", lambda _e: self.sys_canvas.configure(scrollregion=self.sys_canvas.bbox("all")))
        self.sys_canvas.bind("<Configure>", lambda e: self.sys_canvas.itemconfig(self.sys_window, width=e.width))

        self.sys_canvas.pack(side="left", fill="both", expand=True)
        self.sys_scroll.pack(side="right", fill="y")

    def _switch_system_tab(self, tab_id: str) -> None:
        self.system_tab = tab_id
        self._refresh_system_page()
        self.sys_canvas.yview_moveto(0)

    def _render_system_tabs(self) -> None:
        for w in self.sys_tabbar.winfo_children():
            w.destroy()
        for tab_id, label in [("info", "Моя система"), ("about", "О программе")]:
            active = self.system_tab == tab_id
            tab = tk.Frame(self.sys_tabbar, bg=BG, cursor="hand2")
            tab.pack(side="left", padx=(0, 18))
            lbl = tk.Label(
                tab,
                text=label,
                fg=TEXT if active else MUTED,
                bg=BG,
                font=("Segoe UI", 10),
            )
            lbl.pack(pady=(4, 8), padx=4)
            bar = tk.Frame(tab, bg=ACCENT if active else BG, height=2)
            bar.pack(fill="x")
            for w in (tab, lbl, bar):
                w.bind("<Button-1>", lambda _e, tid=tab_id: self._switch_system_tab(tid))

    def _refresh_system_page(self) -> None:
        self._render_system_tabs()
        for w in self.sys_wrap.winfo_children():
            w.destroy()

        if self.system_tab == "about":
            self._render_about_tab()
            return

        s = self.sys_info
        tk.Label(self.sys_wrap, text="Сведения о системе", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 12)
        )

        os_str = get_os_display_name()
        if s.driver_version:
            drv_str = f"Game Ready — {s.driver_version}" if s.gpu_vendor == "nvidia" else s.driver_version
        else:
            drv_str = "Не определено"
        items = [
            ("Операционная система", os_str),
            ("Драйвер", drv_str),
            ("ЦП", f"{s.cpu_name} ({s.cpu_threads} пот.)"),
            ("Объём ОЗУ", f"{s.ram_gb:.1f} ГБ"),
            ("Свободно на диске игры", f"{s.disk_free_gb:.1f} ГБ" if s.disk_free_gb > 0 else "—"),
        ]
        for title, val in items:
            tk.Label(self.sys_wrap, text=title, fg=TEXT, bg=BG, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(8, 1))
            tk.Label(self.sys_wrap, text=val, fg=MUTED, bg=BG, font=("Segoe UI", 9)).pack(anchor="w")

        tk.Frame(self.sys_wrap, bg=DIVIDER, height=1).pack(fill="x", pady=(18, 14))
        tk.Label(self.sys_wrap, text="Видеокарты и дисплеи", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 10)
        )
        tk.Label(
            self.sys_wrap,
            text=f"{s.gpu_name} · {s.vram_gb:.1f} ГБ VRAM",
            fg=TEXT,
            bg=BG,
            font=("Segoe UI", 9),
        ).pack(anchor="w")
        tk.Label(
            self.sys_wrap,
            text=f"Основной дисплей: {s.screen_width} × {s.screen_height}",
            fg=MUTED,
            bg=BG,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 0))

        rec = self.recommendation
        hw = rec.assessment
        cal = rec.calibration
        bn_labels = {
            "gpu": "Видеокарта",
            "cpu": "Процессор",
            "vram": "Видеопамять",
            "balanced": "Сбалансировано",
        }
        gpu_est = " · примерная оценка" if hw.gpu_estimated else ""
        cpu_est = " · примерная оценка" if hw.cpu_estimated else ""

        tk.Frame(self.sys_wrap, bg=DIVIDER, height=1).pack(fill="x", pady=(18, 14))
        tk.Label(self.sys_wrap, text="Оценка производительности", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 10)
        )
        if cal.match_level != "none" and cal.median_fps is not None and cal.median_low is not None:
            delta_str = f"{cal.step_delta:+d} шаг." if cal.step_delta else "без сдвига"
            pw_text = (
                f"{cal.match_label_ru} · {cal.sample_count} замеров · "
                f"медиана {cal.median_fps:.1f} FPS (1% low {cal.median_low:.1f}) · {delta_str}"
            )
        else:
            pw_text = "Оффлайн-расчёт по тирам"

        score_items = [
            ("Видеокарта", f"Тир {hw.gpu_tier} ({hw.gpu_rt_score:.0f}/100){gpu_est}"),
            ("Процессор", f"Тир {hw.cpu_tier} ({hw.cpu_score:.0f}/100){cpu_est}"),
            (
                f"Итог для {s.screen_width}×{s.screen_height}",
                f"Тир {hw.overall_tier} ({hw.overall_score:.0f}/100) · узкое место: {bn_labels.get(hw.bottleneck, hw.bottleneck)}",
            ),
            ("Калибровка PortWatch", pw_text),
        ]
        for title, val in score_items:
            tk.Label(self.sys_wrap, text=title, fg=TEXT, bg=BG, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(6, 1))
            tk.Label(
                self.sys_wrap,
                text=val,
                fg=MUTED,
                bg=BG,
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=860,
            ).pack(anchor="w")

        fork_id = self.current_fork.fork_id if self.current_fork else "unknown"
        warns = build_advisor_warnings(s, fork_id)
        if warns:
            tk.Frame(self.sys_wrap, bg=DIVIDER, height=1).pack(fill="x", pady=(18, 14))
            tk.Label(self.sys_wrap, text="Заметки", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
                anchor="w", pady=(0, 8)
            )
            for wt in warns:
                tk.Label(
                    self.sys_wrap,
                    text=f"• {wt}",
                    fg=WARN,
                    bg=BG,
                    font=("Segoe UI", 9),
                    anchor="w",
                    justify="left",
                    wraplength=860,
                ).pack(anchor="w", pady=2)

        # Завершающий отступ и обновление области прокрутки вкладки «Система»
        tk.Frame(self.sys_wrap, bg=BG, height=12).pack()
        self.sys_wrap.update_idletasks()
        self.sys_canvas.configure(scrollregion=self.sys_canvas.bbox("all"))

    def _render_about_tab(self) -> None:
        hdr = tk.Frame(self.sys_wrap, bg=BG)
        hdr.pack(fill="x", pady=(0, 14))

        ico = tk.Canvas(hdr, width=40, height=40, bg=BG, highlightthickness=0)
        ico.pack(side="left", padx=(0, 14))
        ico.create_oval(4, 4, 36, 36, fill=ACCENT, outline=ACCENT)
        ico.create_line(12, 16, 28, 16, fill="#0B0B0B", width=2)
        ico.create_line(12, 24, 28, 24, fill="#0B0B0B", width=2)
        ico.create_oval(20, 13, 26, 19, fill=ACCENT, outline="#0B0B0B", width=2)
        ico.create_oval(14, 21, 20, 27, fill=ACCENT, outline="#0B0B0B", width=2)

        info_box = tk.Frame(hdr, bg=BG)
        info_box.pack(side="left")
        tk.Label(info_box, text="VIability", fg=TEXT, bg=BG, font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(info_box, text=f"Версия {APP_VERSION}", fg=MUTED, bg=BG, font=("Segoe UI", 9)).pack(anchor="w")
        tk.Label(
            info_box,
            text="Открытый локальный инструмент на стандартной библиотеке Python (tkinter).",
            fg=MUTED,
            bg=BG,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        tk.Frame(self.sys_wrap, bg=DIVIDER, height=1).pack(fill="x", pady=(10, 16))

        tk.Label(self.sys_wrap, text="Конфиденциальность", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 8)
        )
        privacy_items = [
            ("Локальное хранение", "Все настройки, список папок и бэкапы хранятся только на этом ПК."),
            ("Без телеметрии", "Данные о системе, конфиги и пути к папкам никуда не отправляются."),
            ("Безопасность файлов", "Управление (bindings.ini / controls.ini) и сохранения не изменяются."),
            (
                "Открытые замеры",
                "Для уточнения рекомендаций выполняется только GET-запрос к базе PortWatch VI Lab с локальным кэшем.",
            ),
        ]
        for title, desc in privacy_items:
            tk.Label(self.sys_wrap, text=f"✔  {title}", fg=TEXT, bg=BG, font=("Segoe UI", 9, "bold")).pack(
                anchor="w", pady=(6, 1)
            )
            tk.Label(
                self.sys_wrap,
                text=desc,
                fg=MUTED,
                bg=BG,
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=780,
            ).pack(anchor="w", padx=(22, 0))

        tk.Frame(self.sys_wrap, bg=DIVIDER, height=1).pack(fill="x", pady=(18, 16))

        tk.Label(self.sys_wrap, text="Поддерживаемые сборки", fg=TEXT, bg=BG, font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 6)
        )
        tk.Label(
            self.sys_wrap,
            text="VODKA 0.9.x · vodka-continued 1.1.x · LMB v0.9.x (Moonshot)",
            fg=MUTED,
            bg=BG,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 14))

        data_dir = get_data_dir()
        tk.Label(self.sys_wrap, text="Папка данных", fg=TEXT, bg=BG, font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(0, 2)
        )
        tk.Label(self.sys_wrap, text=str(data_dir), fg=MUTED, bg=BG, font=("Segoe UI", 9)).pack(
            anchor="w", pady=(0, 10)
        )

        btn_row = tk.Frame(self.sys_wrap, bg=BG)
        btn_row.pack(anchor="w")
        tk.Button(
            btn_row,
            text="Открыть папку данных",
            command=lambda: os.startfile(str(data_dir)) if os.name == "nt" and data_dir.exists() else None,
            bg=SURFACE_HOVER,
            fg=TEXT,
            activebackground="#303030",
            activeforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 9),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="left")

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title="Выбери папку с установленным форком")
        if not folder:
            return
        expanded = expand_folder_to_forks(folder)
        if not expanded:
            fk = detect_fork(folder)
            messagebox.showwarning("Форк не найден", fk.note)
            return

        resolved = str(Path(folder).resolve())
        add_saved_folder(resolved)

        self.forks = discover_forks()
        for i, f in enumerate(self.forks):
            if f.root_dir == Path(resolved):
                self.active_fork_idx = i
                break
        self.manual_overrides.clear()
        self._lmb_opts_cache.clear()
        self.sys_info = detect_system(folder)
        fk_now = self.current_fork
        self.recommendation = recommend_profile(
            self.sys_info,
            fork_id=fk_now.fork_id if fk_now else None,
            stats_data=self._stats_data,
            allow_network=False,
        )
        self.rec_index = self.recommendation.step_index
        self.selected_index = self.rec_index
        self._refresh_graphics()

    def _fork_key(self, fk: ForkInfo) -> str:
        return f"{fk.fork_id}:{fk.root_dir}"

    def _select_fork(self, idx: int) -> None:
        self.active_fork_idx = idx
        self.manual_overrides.clear()
        self._lmb_opts_cache.clear()
        fk = self.current_fork
        if fk:
            try:
                usage = shutil.disk_usage(str(fk.root_dir))
                self.sys_info.disk_free_gb = round(usage.free / (1024 ** 3), 1)
            except Exception:
                pass
            self.recommendation = recommend_profile(
                self.sys_info,
                fork_id=fk.fork_id,
                stats_data=self._stats_data,
                allow_network=False,
            )
            self.rec_index = self.recommendation.step_index
            self.selected_index = self.rec_index
            applied = self._applied_custom_for_fork.get(self._fork_key(fk))
            if applied:
                self.manual_overrides = dict(applied)
        self._refresh_graphics()

    def _on_slider_change(self, idx: int) -> None:
        self.selected_index = idx
        self.manual_overrides.clear()
        if self.current_fork:
            self._applied_custom_for_fork.pop(self._fork_key(self.current_fork), None)
        self._refresh_card_and_table()

    def _toggle_extra(self) -> None:
        self.show_extra = not self.show_extra
        if self.show_extra:
            self.search_bar.pack(fill="x", pady=(0, 6), before=self.tbl_canvas.master)
            self.btn_more.config(text="Скрыть дополнительные параметры ⌃")
        else:
            self.search_bar.pack_forget()
            self.search_var.set("")
            self.btn_more.config(text="Показать больше параметров ⌄")
        self._refresh_card_and_table()
        self.tbl_canvas.yview_moveto(0)

    def _open_dropdown(self, widget: tk.Widget, key: str, current_value: str) -> None:
        fk = self.current_fork
        if not fk:
            return
        options = self._get_options_for_key(fk, key)
        if not options:
            return
        menu = tk.Menu(
            self,
            tearoff=0,
            bg=MENU_BG,
            fg=TEXT,
            activebackground=SURFACE_HOVER,
            activeforeground=ACCENT,
            borderwidth=1,
            font=("Segoe UI", 9),
        )
        for opt in options:
            lbl = fmt_val(opt)
            if opt.lower() == current_value.lower():
                lbl = f"●  {lbl}"
            menu.add_command(label=lbl, command=lambda o=opt, k=key: self._set_override(k, o))
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() + widget.winfo_height()
        menu.tk_popup(x, y)

    def _set_override(self, key: str, value: str) -> None:
        self.manual_overrides[key] = value
        self._refresh_card_and_table()

    def _refresh_graphics(self) -> None:
        for w in self.list_frame.winfo_children():
            w.destroy()

        n = len(self.forks)
        self.list_count.config(text=f"{n}/{n} Программы")

        for i, fk in enumerate(self.forks):
            active = i == self.active_fork_idx
            bg = ROW_ACTIVE if active else BG
            row = tk.Frame(self.list_frame, bg=bg, height=46, cursor="hand2")
            row.pack(fill="x", pady=1)
            row.pack_propagate(False)

            dot = tk.Label(row, text="●", fg=ACCENT, bg=bg, font=("Segoe UI", 9))
            dot.pack(side="left", padx=(10, 8))
            lbl = tk.Label(row, text=fk.display_name, fg=TEXT, bg=bg, font=("Segoe UI", 9), anchor="w")
            lbl.pack(side="left", fill="x", expand=True)

            for widget in (row, dot, lbl):
                widget.bind("<Button-1>", lambda _e, idx=i: self._select_fork(idx))

        self.slider.set_state(self.selected_index, self.rec_index)
        self._refresh_card_and_table()

    def _render_setting_row(
        self,
        fk: ForkInfo,
        key: str,
        name: str,
        c_raw: str,
        t_raw: str,
        is_diff: bool,
        show_preview: bool,
    ) -> None:
        rf = tk.Frame(self.tbl_inner, bg=SURFACE, height=32)
        rf.pack(fill="x")
        rf.pack_propagate(False)
        font_row = ("Segoe UI", 9, "bold") if (show_preview and is_diff) else ("Segoe UI", 9)

        opts = self._get_options_for_key(fk, key)
        tk.Label(
            rf,
            text=name,
            fg=TEXT if (is_diff or opts) else MUTED,
            bg=SURFACE,
            font=font_row,
            width=32,
            anchor="w",
        ).pack(side="left")

        def _make_dropdown_cell(parent: tk.Widget, value_raw: str, fg_color: str, cell_w: int = 340) -> None:
            cell = tk.Frame(
                parent,
                bg=SURFACE,
                width=cell_w,
                height=26,
                cursor="hand2" if opts else "",
            )
            cell.pack(side="left", pady=3)
            cell.pack_propagate(False)

            val_lbl = tk.Label(
                cell,
                text=fmt_val(value_raw),
                fg=fg_color,
                bg=SURFACE,
                font=font_row,
                anchor="w",
                padx=6,
                cursor="hand2" if opts else "",
            )
            val_lbl.pack(side="left", fill="both", expand=True)

            widgets = [cell, val_lbl]
            if opts:
                arrow_lbl = tk.Label(
                    cell,
                    text="▾",
                    fg=MUTED if fg_color == MUTED else fg_color,
                    bg=SURFACE,
                    font=("Segoe UI", 9),
                    padx=6,
                    cursor="hand2",
                )
                arrow_lbl.pack(side="right", fill="y")
                widgets.append(arrow_lbl)

                def _set_hover(active: bool) -> None:
                    bg_col = SURFACE_HOVER if active else SURFACE
                    for w in widgets:
                        w.config(bg=bg_col)

                for w in widgets:
                    w.bind("<Enter>", lambda _e: _set_hover(True))
                    w.bind("<Leave>", lambda _e: _set_hover(False))
                    w.bind(
                        "<Button-1>",
                        lambda _e, anchor=cell, k=key, v=value_raw: self._open_dropdown(anchor, k, v),
                    )

        if show_preview:
            tk.Label(
                rf, text=fmt_val(c_raw), fg=TEXT if is_diff else MUTED, bg=SURFACE, font=font_row, width=22, anchor="w"
            ).pack(side="left")
            _make_dropdown_cell(rf, t_raw, ACCENT if is_diff else MUTED, cell_w=280)
        else:
            fg_cur = TEXT if (is_diff or opts) else MUTED
            _make_dropdown_cell(rf, c_raw, fg_cur, cell_w=340)

        tk.Frame(self.tbl_inner, bg=DIVIDER, height=1).pack(fill="x")

    def _refresh_card_and_table(self) -> None:
        for w in self.btn_area.winfo_children():
            w.destroy()
        for w in self.tbl_inner.winfo_children():
            w.destroy()

        fk = self.current_fork
        if not fk:
            self.fork_title.config(text="Папка не выбрана")
            self.fork_tag.config(text="")
            self.status_dot.config(text="●", fg=MUTED)
            self.status_text.config(text="Нажми «+», чтобы указать папку игры")
            self.btn_play.config(state="disabled")
            self.btn_more_menu.config(state="disabled")
            return

        self.btn_play.config(state="normal")
        self.btn_more_menu.config(state="normal")
        self.fork_title.config(text=fk.display_name)
        self.fork_tag.config(text="")

        cur_pic, cur_untested, cur_launch = read_current_state(fk)
        tgt_pic, tgt_untested, tgt_launch = build_target_settings(
            fk,
            self.selected_index,
            self.sys_info,
            self.manual_overrides,
            recommended_index=self.rec_index,
            frame_rate_override=self.recommendation.recommended_frame_rate,
        )

        current_all = {**cur_untested, **cur_pic, **cur_launch}
        target_all = {**tgt_untested, **tgt_pic, **tgt_launch}

        # Если пользователь вручную переопределил параметры, в левой колонке оставляем
        # базовое (рекомендованное) значение, чтобы всегда было видно, что изменено вручную.
        rec_all: dict[str, str] = {}
        if self.manual_overrides:
            rec_pic, rec_untested, rec_launch = build_target_settings(
                fk,
                self.rec_index,
                self.sys_info,
                {},
                recommended_index=self.rec_index,
                frame_rate_override=self.recommendation.recommended_frame_rate,
            )
            rec_all = {**rec_untested, **rec_pic, **rec_launch}

        def _left_val(k: str) -> str:
            if k in self.manual_overrides and k in rec_all:
                return rec_all[k]
            return current_all.get(k, "default")

        # Считаем отличия по всем ключам (не только по видимому фильтру)
        all_keys = list(target_all.keys())
        for k in current_all:
            if k not in target_all:
                all_keys.append(k)

        total_diffs = 0
        for k in all_keys:
            if k in target_all:
                c_v = current_all.get(k, "default")
                if c_v.lower() != target_all[k].lower():
                    total_diffs += 1

        is_custom = bool(self.manual_overrides) or (self.selected_index != self.rec_index)
        show_preview = total_diffs > 0 or is_custom

        fg_val = target_all.get("frame_generation", "off").lower()
        fg_note = (
            " · Совет: при FG игровой лимит FPS/VSync не работают — ставь лок в панели NVIDIA."
            if fg_val not in ("", "off", "default")
            else ""
        )

        if total_diffs == 0:
            self.status_dot.config(text="✔", fg=ACCENT)
            suffix = " (Пользовательское)" if self.manual_overrides else ""
            self.status_text.config(text=f"Игра оптимизирована{suffix}{fg_note}")
            if has_backup(fk):
                tk.Button(
                    self.btn_area,
                    text="ВОССТАНОВИТЬ",
                    command=lambda: self._on_restore("latest"),
                    bg=SURFACE,
                    fg=TEXT,
                    activebackground=SURFACE_HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                    cursor="hand2",
                ).pack(side="right")
        else:
            self.status_dot.config(text="●", fg=MUTED)
            self.status_text.config(text=f"Доступна оптимизация ({total_diffs}){fg_note}")
            if is_custom:
                tk.Button(
                    self.btn_area,
                    text="ОТМЕНА",
                    command=self._on_reset_slider,
                    bg=SURFACE,
                    fg=TEXT,
                    activebackground=SURFACE_HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    font=("Segoe UI", 9, "bold"),
                    padx=12,
                    pady=6,
                    cursor="hand2",
                ).pack(side="left", padx=(0, 8))
            btn_text = "ОБНОВИТЬ" if is_custom else "ОПТИМИЗИРОВАТЬ"
            tk.Button(
                self.btn_area,
                text=btn_text,
                command=self._on_apply,
                bg=ACCENT,
                fg="#0B0B0B",
                activebackground=ACCENT_HOVER,
                activeforeground="#0B0B0B",
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                padx=20,
                pady=6,
                cursor="hand2",
            ).pack(side="right")

        hdr = tk.Frame(self.tbl_inner, bg=SURFACE, height=34)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        tk.Label(hdr, text="Настройка", fg=TEXT, bg=SURFACE, font=("Segoe UI", 9, "bold"), width=32, anchor="w").pack(
            side="left"
        )
        if show_preview:
            tk.Label(hdr, text="Текущее значение", fg=TEXT, bg=SURFACE, font=("Segoe UI", 9, "bold"), width=22, anchor="w").pack(
                side="left"
            )
            p_title = "Предпросмотр (Пользовательское)" if is_custom else "Предпросмотр"
            tk.Label(
                hdr,
                text=p_title,
                fg=TEXT,
                bg=SURFACE,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
                padx=6,
            ).pack(side="left", fill="x", expand=True)
        else:
            tk.Label(
                hdr,
                text="Текущее значение",
                fg=TEXT,
                bg=SURFACE,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
                padx=6,
            ).pack(side="left", fill="x", expand=True)
        tk.Frame(self.tbl_inner, bg=DIVIDER, height=1).pack(fill="x")

        query = self.search_var.get().strip().lower()

        def _matches(k: str) -> bool:
            if not query:
                return True
            return query in k.lower() or query in self.labels_ru.get(k, k).lower()

        if not self.show_extra:
            for k in CORE_KEYS:
                if k not in target_all and k not in current_all:
                    continue
                c_raw = _left_val(k)
                t_raw = target_all.get(k, c_raw)
                is_diff = c_raw.lower() != t_raw.lower()
                self._render_setting_row(fk, k, self.labels_ru.get(k, k), c_raw, t_raw, is_diff, show_preview)
        else:
            shown: set[str] = set()
            for cat_name, cat_keys in self.categories.items():
                matched_keys = [
                    k for k in cat_keys if (k in target_all or k in current_all) and _matches(k) and k not in shown
                ]
                if not matched_keys:
                    continue
                cat_hdr = tk.Frame(self.tbl_inner, bg=CAT_BG, height=28)
                cat_hdr.pack(fill="x", pady=(6, 0))
                cat_hdr.pack_propagate(False)
                tk.Label(
                    cat_hdr, text=cat_name, fg=ACCENT, bg=CAT_BG, font=("Segoe UI", 8, "bold"), padx=6, anchor="w"
                ).pack(side="left", fill="x", expand=True)
                for k in matched_keys:
                    shown.add(k)
                    c_raw = _left_val(k)
                    t_raw = target_all.get(k, c_raw)
                    is_diff = c_raw.lower() != t_raw.lower()
                    self._render_setting_row(fk, k, self.labels_ru.get(k, k), c_raw, t_raw, is_diff, show_preview)

            other_keys = [k for k in all_keys if k not in shown and _matches(k)]
            if other_keys:
                cat_hdr = tk.Frame(self.tbl_inner, bg=CAT_BG, height=28)
                cat_hdr.pack(fill="x", pady=(6, 0))
                cat_hdr.pack_propagate(False)
                tk.Label(
                    cat_hdr, text="Прочее", fg=ACCENT, bg=CAT_BG, font=("Segoe UI", 8, "bold"), padx=6, anchor="w"
                ).pack(side="left", fill="x", expand=True)
                for k in other_keys:
                    c_raw = _left_val(k)
                    t_raw = target_all.get(k, c_raw)
                    is_diff = c_raw.lower() != t_raw.lower()
                    self._render_setting_row(fk, k, self.labels_ru.get(k, k), c_raw, t_raw, is_diff, show_preview)

        self.tbl_wrap.update_idletasks()
        self.tbl_canvas.configure(scrollregion=self.tbl_canvas.bbox("all"))

    def _on_reset_slider(self) -> None:
        self.selected_index = self.rec_index
        self.manual_overrides.clear()
        if self.current_fork:
            self._applied_custom_for_fork.pop(self._fork_key(self.current_fork), None)
        self.slider.set_state(self.selected_index, self.rec_index)
        self._refresh_card_and_table()

    def _on_apply(self) -> None:
        fk = self.current_fork
        if not fk:
            return
        ok, msg = apply_profile(
            fk,
            self.selected_index,
            self.sys_info,
            self.manual_overrides,
            recommended_index=self.rec_index,
            frame_rate_override=self.recommendation.recommended_frame_rate,
        )
        if not ok:
            messagebox.showerror("Ошибка", msg)
        elif self.manual_overrides:
            self._applied_custom_for_fork[self._fork_key(fk)] = dict(self.manual_overrides)
        else:
            self._applied_custom_for_fork.pop(self._fork_key(fk), None)
        self._refresh_card_and_table()

    def _on_restore(self, mode: str = "latest") -> None:
        fk = self.current_fork
        if not fk:
            return
        ok, msg = restore_backup(fk, mode=mode)
        if not ok:
            messagebox.showwarning("Откат", msg)
        else:
            self.manual_overrides.clear()
            self._applied_custom_for_fork.pop(self._fork_key(fk), None)
        self._refresh_card_and_table()


if __name__ == "__main__":
    app = NvidiaStyleApp()
    app.mainloop()
