from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from base64 import b64encode
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from struct import unpack
from threading import Thread
from textwrap import shorten
import csv
import json
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from coach import (
    CoachError,
    Dataset,
    FormComparison,
    HeroReport,
    build_ai_coaching_context,
    build_hero_report,
    compare_recent_form,
    detect_steam_id64,
    format_game_time,
    load_dataset,
    normalize_account_id,
    request_copilot_coaching,
    request_openrouter_coaching,
)


BACKGROUND = "#101116"
PANEL = "#191a20"
PANEL_LIGHT = "#22232b"
ITEM_CARD = "#202129"
TEXT = "#f4f0e8"
MUTED = "#aaa7a0"
ACCENT = "#d89b55"
ACCENT_BRIGHT = "#f2bb71"
RED = "#df7773"
GREEN = "#8fc59c"
LINE = "#34343c"
GOALS = ("Automatycznie", "Mniej zgonów", "Więcej farmy")
MATCH_COUNTS = ("10", "20", "50", "100", "250", "500", "Wszystkie")
AI_PROVIDERS = ("OpenRouter Free", "Microsoft Copilot")
OPENROUTER_PROVIDER = AI_PROVIDERS[0]
COPILOT_PROVIDER = AI_PROVIDERS[1]
MAX_ITEM_IMAGE_BYTES = 5 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ITEM_PROPERTY_LABELS_PL = {
    "Ability Cooldown Reduction": "Skrócenie odnowienia umiejętności",
    "Bonus Ability Charges": "Dodatkowe ładunki umiejętności",
    "Bonus Damage": "Dodatkowe obrażenia",
    "Bonus Health": "Dodatkowe zdrowie",
    "Bonus Spirit Power for Charged Abilities": "Moc ducha ładowanych umiejętności",
    "Bullet Resist": "Odporność na pociski",
    "Charge-Up Time": "Czas ładowania",
    "Cooldown": "Czas odnowienia",
    "Fire Rate": "Szybkostrzelność",
    "Head Shot Bonus Damage": "Bonus za trafienie w głowę",
    "Healing From Heroes": "Leczenie z bohaterów",
    "Healing From NPCs / Orbs": "Leczenie z NPC i obiektów",
    "Movement Speed": "Szybkość ruchu",
    "Out of Combat Regen": "Regeneracja poza walką",
    "Proc Chance": "Szansa aktywacji",
    "Spirit Power": "Moc ducha",
    "Spirit Resist": "Odporność na ducha",
    "Weapon Damage": "Obrażenia broni",
}


def _settings_path() -> Path:
    app_data = os.environ.get("APPDATA")
    base = Path(app_data) if app_data else Path.home() / ".config"
    return base / "DeadlockCoach" / "settings.json"


class DeadlockCoachApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Deadlock Coach")
        self.root.geometry("1160x850")
        self.root.minsize(940, 700)
        self.root.configure(bg=BACKGROUND)

        self.dataset: Dataset | None = None
        self.hero_ids_by_label: dict[str, int] = {}
        self.generation = 0
        self.is_loading = False
        self.startup_warning = ""
        self.current_report: HeroReport | None = None
        self.item_image_buttons: dict[int, list[tk.Button]] = {}
        self.item_images: dict[int, tk.PhotoImage] = {}
        self.item_image_data: dict[int, bytes] = {}
        self.pending_item_images: set[int] = set()
        self.item_detail_card: tk.Frame | None = None
        self.item_detail_owner: tk.Widget | None = None
        self.item_detail_close_after: str | None = None
        self.ai_request_generation = 0
        self.ai_is_loading = False

        self.account_var = tk.StringVar()
        self.match_count_var = tk.StringVar(value="Wszystkie")
        self.favorite_heroes_var = tk.StringVar()
        self.training_goal_var = tk.StringVar(value=GOALS[0])
        self.local_folder_var = tk.StringVar()
        self.ai_provider_var = tk.StringVar(value=OPENROUTER_PROVIDER)
        self.openrouter_api_key_var = tk.StringVar(
            value=os.environ.get("OPENROUTER_API_KEY", "")
        )
        self.ai_share_stats_var = tk.BooleanVar(value=False)
        self._load_settings()

        self._configure_styles()
        self._build_ui()
        self._update_ai_provider_ui(reset_consent=False)
        if self.startup_warning:
            self.status_label.configure(text=self.startup_warning)

    def _load_settings(self) -> None:
        path = _settings_path()
        if not path.exists():
            return
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.startup_warning = f"Nie udało się odczytać ustawień: {exc}"
            return
        if not isinstance(settings, dict):
            self.startup_warning = "Plik ustawień ma nieprawidłowy format. Zapisz ustawienia ponownie."
            return

        account_id = settings.get("account_id")
        if isinstance(account_id, str):
            self.account_var.set(account_id)
        match_count = str(settings.get("match_count", "Wszystkie"))
        if match_count in MATCH_COUNTS:
            self.match_count_var.set(match_count)
        favorite_heroes = settings.get("favorite_heroes")
        if isinstance(favorite_heroes, str):
            self.favorite_heroes_var.set(favorite_heroes)
        training_goal = settings.get("training_goal")
        if training_goal in GOALS:
            self.training_goal_var.set(training_goal)
        local_folder = settings.get("local_folder")
        if isinstance(local_folder, str):
            self.local_folder_var.set(local_folder)
        ai_provider = settings.get("ai_provider")
        if ai_provider in AI_PROVIDERS:
            self.ai_provider_var.set(ai_provider)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BACKGROUND)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure(
            "TLabel",
            background=BACKGROUND,
            foreground=TEXT,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Muted.TLabel",
            background=BACKGROUND,
            foreground=MUTED,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Panel.TLabel",
            background=PANEL,
            foreground=TEXT,
            font=("Segoe UI", 10),
        )
        style.configure(
            "PanelMuted.TLabel",
            background=PANEL,
            foreground=MUTED,
            font=("Segoe UI", 9),
        )
        style.configure("ItemPane.TFrame", background=PANEL)
        style.configure(
            "ItemPaneTitle.TLabel",
            background=PANEL,
            foreground=TEXT,
            font=("Segoe UI", 13, "bold"),
        )
        style.configure(
            "ItemPaneSub.TLabel",
            background=PANEL,
            foreground=MUTED,
            font=("Segoe UI", 9),
        )
        style.configure(
            "ItemCount.TLabel",
            background="#2b2a31",
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 9, "bold"),
            padding=(9, 4),
        )
        style.configure(
            "ItemCard.TFrame",
            background=ITEM_CARD,
        )
        style.configure(
            "ItemName.TLabel",
            background=ITEM_CARD,
            foreground=TEXT,
            font=("Segoe UI", 12, "bold"),
        )
        style.configure(
            "ItemCaption.TLabel",
            background=ITEM_CARD,
            foreground=MUTED,
            font=("Segoe UI", 8, "bold"),
        )
        style.configure(
            "ItemTiming.TLabel",
            background=ITEM_CARD,
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 14, "bold"),
        )
        style.configure(
            "YourTiming.TLabel",
            background=ITEM_CARD,
            foreground=TEXT,
            font=("Segoe UI", 14, "bold"),
        )
        style.configure(
            "ItemAction.TLabel",
            background=ITEM_CARD,
            foreground=TEXT,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "ItemMuted.TLabel",
            background=ITEM_CARD,
            foreground=MUTED,
            font=("Segoe UI", 9),
        )
        style.configure(
            "ItemCost.TLabel",
            background="#2b2a31",
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 9, "bold"),
            padding=(7, 3),
        )
        style.configure(
            "ItemEmpty.TLabel",
            background=PANEL,
            foreground=MUTED,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Panel.TCheckbutton",
            background=PANEL,
            foreground=TEXT,
            font=("Segoe UI", 9),
        )
        style.map(
            "Panel.TCheckbutton",
            background=[("active", PANEL)],
            foreground=[("disabled", MUTED)],
        )
        style.configure(
            "Title.TLabel",
            background=BACKGROUND,
            foreground=TEXT,
            font=("Segoe UI", 24, "bold"),
        )
        style.configure(
            "Section.TLabel",
            background=PANEL,
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 12, "bold"),
        )
        style.configure(
            "Kpi.TLabel",
            background=PANEL,
            foreground=TEXT,
            font=("Segoe UI", 18, "bold"),
        )
        style.configure(
            "KpiCaption.TLabel",
            background=PANEL,
            foreground=MUTED,
            font=("Segoe UI", 8, "bold"),
        )
        style.configure("FormMetric.TFrame", background=PANEL_LIGHT)
        style.configure(
            "FormCaption.TLabel",
            background=PANEL_LIGHT,
            foreground=MUTED,
            font=("Segoe UI", 8, "bold"),
        )
        style.configure(
            "FormValue.TLabel",
            background=PANEL_LIGHT,
            foreground=TEXT,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "FormGood.TLabel",
            background=PANEL_LIGHT,
            foreground=GREEN,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "FormBad.TLabel",
            background=PANEL_LIGHT,
            foreground=RED,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "TButton",
            background=ACCENT,
            foreground="#17120d",
            font=("Segoe UI", 10, "bold"),
            padding=(16, 10),
            borderwidth=0,
        )
        style.map(
            "TButton",
            background=[
                ("disabled", "#55504a"),
                ("active", ACCENT_BRIGHT),
            ],
        )
        style.configure(
            "Secondary.TButton",
            background=PANEL_LIGHT,
            foreground=TEXT,
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Secondary.TButton",
            background=[("active", "#34343c"), ("disabled", "#26262c")],
            foreground=[("disabled", MUTED)],
        )
        style.configure(
            "TEntry",
            fieldbackground=PANEL_LIGHT,
            foreground=TEXT,
            insertcolor=TEXT,
            padding=9,
            borderwidth=1,
            relief="flat",
        )
        style.configure(
            "TCombobox",
            fieldbackground=PANEL_LIGHT,
            background=PANEL_LIGHT,
            foreground=TEXT,
            arrowcolor=ACCENT_BRIGHT,
            padding=8,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PANEL_LIGHT)],
            foreground=[("readonly", TEXT)],
        )
        style.configure(
            "TNotebook",
            background=BACKGROUND,
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background=PANEL,
            foreground=MUTED,
            padding=(18, 10),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", PANEL_LIGHT)],
            foreground=[("selected", ACCENT_BRIGHT)],
        )
        style.configure(
            "TScrollbar",
            background="#3d3f49",
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=MUTED,
            relief="flat",
            width=10,
        )
        style.map("TScrollbar", background=[("active", ACCENT)])
        style.configure("TSeparator", background=LINE)
        style.configure(
            "Treeview",
            background=PANEL_LIGHT,
            fieldbackground=PANEL_LIGHT,
            foreground=TEXT,
            rowheight=31,
            borderwidth=0,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=PANEL,
            foreground=MUTED,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padding=(7, 8),
        )
        style.map(
            "Treeview",
            background=[("selected", "#57432f")],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=PANEL_LIGHT,
            background=ACCENT,
        )

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=(22, 17))
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)

        header = ttk.Frame(container)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 13))
        ttk.Label(header, text="DEADLOCK", style="Title.TLabel").pack(side="left")
        ttk.Label(
            header,
            text="  /  COACH",
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 16, "bold"),
        ).pack(side="left", pady=(7, 0))
        ttk.Label(
            header,
            text="  Krótkie wskazówki. Bez ręcznego analizowania tabel.",
            style="Muted.TLabel",
        ).pack(side="left", pady=(10, 0))
        self.status_label = ttk.Label(header, text="Gotowy", style="Muted.TLabel")
        self.status_label.pack(side="right", pady=(10, 0))

        self.notebook = ttk.Notebook(container)
        self.notebook.grid(row=1, column=0, sticky="nsew")
        self.dashboard = ttk.Frame(self.notebook, padding=(12, 15))
        self.items_tab = ttk.Frame(self.notebook, padding=(12, 15))
        self.tips_tab = ttk.Frame(self.notebook, padding=(18, 16))
        self.settings_tab = ttk.Frame(self.notebook, padding=(22, 20))
        self.notebook.add(self.dashboard, text="  ANALIZA  ")
        self.notebook.add(self.items_tab, text="  PRZEDMIOTY  ")
        self.notebook.add(self.tips_tab, text="  WSKAZÓWKI  ")
        self.notebook.add(self.settings_tab, text="  USTAWIENIA  ")
        self._build_dashboard()
        self._build_items_tab()
        self._build_tips_tab()
        self._build_settings()

    def _build_dashboard(self) -> None:
        page = self.dashboard
        page.columnconfigure(0, weight=1)
        page.rowconfigure(5, weight=1)

        welcome = ttk.Frame(page, style="Panel.TFrame", padding=(17, 13))
        welcome.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            welcome,
            text="Twój plan na następną grę",
            style="Section.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            welcome,
            text="1. Wpisz SteamID  2. Kliknij ANALIZUJ  3. Zastosuj jedną wskazówkę",
            style="PanelMuted.TLabel",
        ).pack(anchor="w", pady=(5, 0))

        controls = ttk.Frame(page, style="Panel.TFrame", padding=(13, 12))
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        controls.columnconfigure(1, weight=1)
        ttk.Label(controls, text="Twoje SteamID", style="Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12)
        )
        self.account_entry = ttk.Entry(controls, textvariable=self.account_var)
        self.account_entry.grid(row=0, column=1, sticky="ew", padx=(0, 12))
        self.account_entry.bind("<Return>", lambda _event: self._analyze())
        self.detect_id_button = ttk.Button(
            controls,
            text="POBIERZ ID ZE STEAM",
            style="Secondary.TButton",
            command=self._detect_steam_id,
        )
        self.detect_id_button.grid(row=0, column=2, sticky="e", padx=(0, 8))
        self.analyze_button = ttk.Button(
            controls,
            text="ANALIZUJ MECZE",
            command=self._analyze,
        )
        self.analyze_button.grid(row=0, column=3, sticky="e")
        ttk.Label(
            controls,
            text="Znajdziesz je w ustawieniach profilu Steam. Pełny link /profiles/... też działa.",
            style="PanelMuted.TLabel",
        ).grid(row=1, column=1, columnspan=2, sticky="w", pady=(6, 0))

        hero_line = ttk.Frame(page)
        hero_line.grid(row=2, column=0, sticky="ew", pady=(0, 11))
        ttk.Label(hero_line, text="Pokaż gry bohatera:", style="Muted.TLabel").pack(side="left")
        self.hero_combo = ttk.Combobox(hero_line, state="disabled", width=28)
        self.hero_combo.pack(side="left", padx=(9, 12))
        self.hero_combo.bind("<<ComboboxSelected>>", self._on_hero_selected)
        self.progress = ttk.Progressbar(hero_line, mode="indeterminate", length=90)
        self.progress.pack(side="right")

        self.kpi_frame = ttk.Frame(page)
        self.kpi_frame.grid(row=3, column=0, sticky="ew", pady=(0, 11))
        for column in range(4):
            self.kpi_frame.columnconfigure(column, weight=1)
        self.kpi_values: list[ttk.Label] = []
        for index, (caption, help_text) in enumerate(
            (
                ("WYGRANE", "procent ostatnich gier"),
                ("PRÓBKA", "ile gier analizujemy"),
                ("ZABÓJ / ZGON / ASYST", "średnia na grę"),
                ("WARTOŚĆ / MIN", "net worth / minuta"),
            )
        ):
            card = ttk.Frame(self.kpi_frame, style="Panel.TFrame", padding=(12, 10))
            card.grid(
                row=0,
                column=index,
                sticky="ew",
                padx=(0 if index == 0 else 7, 0),
            )
            value = ttk.Label(card, text="—", style="Kpi.TLabel")
            value.pack(anchor="w")
            ttk.Label(card, text=caption, style="KpiCaption.TLabel").pack(
                anchor="w", pady=(3, 0)
            )
            ttk.Label(card, text=help_text, style="PanelMuted.TLabel").pack(
                anchor="w", pady=(2, 0)
            )
            self.kpi_values.append(value)

        overview = ttk.Frame(page, style="Panel.TFrame", padding=(15, 13))
        overview.grid(row=4, column=0, sticky="ew", pady=(0, 11))
        overview.columnconfigure(0, weight=3)
        overview.columnconfigure(1, weight=2)
        ttk.Label(overview, text="SZYBKIE PODSUMOWANIE", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.overview_label = ttk.Label(
            overview,
            text="Po analizie pokażę tutaj prosty skrót z Twoich meczów.",
            style="PanelMuted.TLabel",
            wraplength=600,
        )
        self.overview_label.grid(
            row=1, column=0, sticky="nsew", padx=(0, 12), pady=(7, 0)
        )

        form_panel = ttk.Frame(overview, style="Panel.TFrame")
        form_panel.grid(row=1, column=1, sticky="nsew", pady=(5, 0))
        form_panel.columnconfigure(0, weight=1)
        form_header = ttk.Frame(form_panel, style="Panel.TFrame")
        form_header.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        form_header.columnconfigure(0, weight=1)
        ttk.Label(
            form_header,
            text="FORMA · 5 OSTATNICH VS POPRZEDNIE 5",
            style="PanelMuted.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.form_status = ttk.Label(
            form_header,
            text="Od 10 meczów",
            style="PanelMuted.TLabel",
        )
        self.form_status.grid(row=0, column=1, sticky="e", padx=(5, 0))
        form_metrics = ttk.Frame(form_panel, style="Panel.TFrame")
        form_metrics.grid(row=1, column=0, sticky="ew")
        for column in range(3):
            form_metrics.columnconfigure(column, weight=1)
        self.form_metric_values: dict[str, ttk.Label] = {}
        for column, (key, caption) in enumerate(
            (("wins", "WYGRANE"), ("deaths", "ZGONY"), ("farm", "FARMA / 10M"))
        ):
            metric = ttk.Frame(form_metrics, style="FormMetric.TFrame", padding=(7, 5))
            metric.grid(
                row=0,
                column=column,
                sticky="ew",
                padx=(0 if column == 0 else 4, 0),
            )
            ttk.Label(metric, text=caption, style="FormCaption.TLabel").pack(anchor="w")
            value = ttk.Label(metric, text="—", style="FormValue.TLabel")
            value.pack(anchor="w", pady=(2, 0))
            self.form_metric_values[key] = value

        matches_panel = ttk.Frame(page, style="Panel.TFrame", padding=12)
        matches_panel.grid(row=5, column=0, sticky="nsew", pady=(0, 0))
        matches_panel.columnconfigure(0, weight=1)
        matches_panel.rowconfigure(1, weight=1)
        ttk.Label(
            matches_panel, text="TWOJE OSTATNIE MECZE", style="Section.TLabel"
        ).grid(row=0, column=0, sticky="w", pady=(0, 7))
        self.export_button = ttk.Button(
            matches_panel,
            text="EKSPORTUJ CSV",
            style="Secondary.TButton",
            state="disabled",
            command=self._export_matches_csv,
        )
        self.export_button.grid(row=0, column=1, sticky="e", pady=(0, 7))
        self.matches_tree = ttk.Treeview(
            matches_panel,
            columns=("date", "result", "kda", "early", "farm"),
            show="headings",
            height=9,
        )
        for key, label in (
            ("date", "KIEDY"),
            ("result", "WYNIK"),
            ("kda", "ZABÓJ / ZGON / ASYST"),
            ("early", "ZGONY DO 10 MIN"),
            ("farm", "FARMA / 10 MIN"),
        ):
            self.matches_tree.heading(key, text=label)
        self.matches_tree.column("date", width=150, stretch=False)
        self.matches_tree.column("result", width=100, stretch=False)
        self.matches_tree.column("kda", width=155, stretch=False)
        self.matches_tree.column("early", width=130, stretch=False)
        self.matches_tree.column("farm", width=140, stretch=True)
        matches_scrollbar = ttk.Scrollbar(
            matches_panel,
            orient="vertical",
            command=self.matches_tree.yview,
        )
        self.matches_tree.configure(yscrollcommand=matches_scrollbar.set)
        self.matches_tree.grid(row=1, column=0, sticky="nsew")
        matches_scrollbar.grid(row=1, column=1, sticky="ns")
        self.matches_tree.tag_configure("win", foreground=GREEN)
        self.matches_tree.tag_configure("loss", foreground=RED)
        ttk.Label(
            page,
            text="Lista zawiera wszystkie mecze wybrane w Ustawieniach; przewijaj tabelę, aby zobaczyć starsze gry.",
            style="Muted.TLabel",
        ).grid(row=6, column=0, sticky="w", pady=(8, 0))

    def _build_items_tab(self) -> None:
        self.items_tab.columnconfigure(0, weight=1)
        self.items_tab.rowconfigure(1, weight=1)
        header = ttk.Frame(self.items_tab)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, text="Przedmioty", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Twój typowy build po lewej. Konkretne propozycje mety po prawej.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(4, 0))

        columns = ttk.Frame(self.items_tab)
        columns.grid(row=1, column=0, sticky="nsew")
        columns.columnconfigure(0, weight=1, uniform="item_panes")
        columns.columnconfigure(2, weight=1, uniform="item_panes")
        columns.rowconfigure(0, weight=1)

        self.owned_items_frame, self.owned_items_placeholder = self._build_item_pane(
            columns,
            0,
            "TWÓJ BUILD",
            "Twoje zakupy i typowy czas kupowania",
        )
        ttk.Separator(columns, orient="vertical").grid(
            row=0, column=1, sticky="ns", padx=11
        )
        self.recommended_items_frame, self.recommended_items_placeholder = (
            self._build_item_pane(
                columns,
                2,
                "PROPONOWANA POPRAWA",
                "Okno zakupu z mety i cel do przetestowania",
            )
        )
        self.root.bind_all("<MouseWheel>", self._on_items_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_items_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_items_mousewheel, add="+")
        self.root.bind_all("<Enter>", self._on_item_detail_enter, add="+")
        self.root.bind_all("<Leave>", self._on_item_detail_leave, add="+")
        self.items_status = ttk.Label(
            self.items_tab,
            text="Kliknij ikonę itemu, aby zobaczyć kartę opisu. Odsuń kursor, aby ją zamknąć.",
            style="Muted.TLabel",
            wraplength=900,
        )
        self.items_status.grid(row=2, column=0, sticky="w", pady=(8, 0))

    def _build_item_pane(
        self,
        parent: ttk.Frame,
        column: int,
        title: str,
        subtitle: str,
    ) -> tuple[ttk.Frame, ttk.Label]:
        panel = ttk.Frame(parent, style="ItemPane.TFrame", padding=(14, 13))
        panel.grid(row=0, column=column, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        ttk.Label(panel, text=title, style="ItemPaneTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        count_label = ttk.Label(panel, text="0", style="ItemCount.TLabel")
        count_label.grid(row=0, column=1, sticky="e", padx=(8, 0))
        ttk.Label(
            panel,
            text=subtitle,
            style="ItemPaneSub.TLabel",
            wraplength=410,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 12))
        list_container = ttk.Frame(panel, style="Panel.TFrame")
        list_container.grid(row=2, column=0, columnspan=2, sticky="nsew")
        list_container.columnconfigure(0, weight=1)
        list_container.rowconfigure(0, weight=1)
        canvas = tk.Canvas(
            list_container,
            background=PANEL,
            borderwidth=0,
            highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(
            list_container,
            orient="vertical",
            command=canvas.yview,
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        content = ttk.Frame(canvas, style="Panel.TFrame")
        window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind(
            "<Configure>",
            lambda _event, pane=canvas: pane.configure(scrollregion=pane.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event, pane=canvas, item=window: pane.itemconfigure(
                item, width=event.width
            ),
        )
        placeholder = ttk.Label(
            content,
            text="Najpierw przeanalizuj mecze.",
            style="ItemEmpty.TLabel",
            wraplength=390,
            justify="center",
        )
        placeholder.grid(row=0, column=0, sticky="ew", padx=18, pady=24)
        content.columnconfigure(0, weight=1)
        if column == 0:
            self.owned_items_canvas = canvas
            self.owned_items_count_label = count_label
        else:
            self.recommended_items_canvas = canvas
            self.recommended_items_count_label = count_label
        return content, placeholder

    def _item_canvas_for_widget(self, widget: tk.Misc) -> tk.Canvas | None:
        while widget is not None:
            if widget is self.owned_items_canvas:
                return self.owned_items_canvas
            if widget is self.recommended_items_canvas:
                return self.recommended_items_canvas
            widget = getattr(widget, "master", None)
        return None

    def _on_items_mousewheel(self, event: tk.Event) -> str | None:
        canvas = self._item_canvas_for_widget(event.widget)
        if canvas is None:
            return None
        if getattr(event, "num", None) == 4:
            units = -1
        elif getattr(event, "num", None) == 5:
            units = 1
        else:
            delta = getattr(event, "delta", 0)
            units = -int(delta / 120)
            if units == 0 and delta:
                units = -1 if delta > 0 else 1
        if units:
            self._close_item_details()
            canvas.yview_scroll(units, "units")
        return "break"

    @staticmethod
    def _widget_is_within(widget: tk.Misc, ancestor: tk.Misc) -> bool:
        while widget is not None:
            if widget is ancestor:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _on_item_detail_enter(self, event: tk.Event) -> None:
        if self.item_detail_card is None or self.item_detail_owner is None:
            return
        if self._widget_is_within(event.widget, self.item_detail_owner) or self._widget_is_within(
            event.widget, self.item_detail_card
        ):
            self._cancel_item_detail_close()

    def _on_item_detail_leave(self, event: tk.Event) -> None:
        if self.item_detail_card is None or self.item_detail_owner is None:
            return
        if self._widget_is_within(event.widget, self.item_detail_owner) or self._widget_is_within(
            event.widget, self.item_detail_card
        ):
            self._schedule_item_detail_close()

    def _cancel_item_detail_close(self) -> None:
        if self.item_detail_close_after is not None:
            try:
                self.root.after_cancel(self.item_detail_close_after)
            except tk.TclError:
                pass
            self.item_detail_close_after = None

    def _schedule_item_detail_close(self) -> None:
        self._cancel_item_detail_close()
        self.item_detail_close_after = self.root.after(
            180, self._close_item_details
        )

    def _close_item_details(self) -> None:
        self._cancel_item_detail_close()
        card = self.item_detail_card
        self.item_detail_card = None
        self.item_detail_owner = None
        if card is not None and card.winfo_exists():
            card.destroy()

    def _build_tips_tab(self) -> None:
        self.tips_tab.columnconfigure(0, weight=1)
        self.tips_tab.rowconfigure(1, weight=3)
        self.tips_tab.rowconfigure(2, weight=2)
        ttk.Label(self.tips_tab, text="Wskazówki dla Ciebie", style="Title.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 12)
        )
        self.tips_text = ScrolledText(
            self.tips_tab,
            height=9,
            wrap="word",
            background=PANEL,
            foreground=TEXT,
            insertbackground=TEXT,
            borderwidth=0,
            font=("Segoe UI", 11),
            padx=16,
            pady=14,
        )
        self.tips_text.grid(row=1, column=0, sticky="nsew")
        self.tips_text.tag_configure(
            "heading",
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 12, "bold"),
            spacing3=9,
        )
        self.tips_text.tag_configure("body", foreground=TEXT, spacing1=3, spacing3=13)
        self.tips_text.configure(state="disabled")

        ai_panel = ttk.Frame(self.tips_tab, style="Panel.TFrame", padding=(14, 11))
        ai_panel.grid(row=2, column=0, sticky="nsew", pady=(11, 0))
        ai_panel.columnconfigure(0, weight=1)
        ai_panel.rowconfigure(3, weight=1)
        ai_header = ttk.Frame(ai_panel, style="Panel.TFrame")
        ai_header.grid(row=0, column=0, sticky="ew")
        ai_header.columnconfigure(0, weight=1)
        ttk.Label(
            ai_header,
            text="TRENER AI · WSKAZÓWKI POZA ZGONAMI",
            style="Section.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.ai_button = ttk.Button(
            ai_header,
            text="ANALIZUJ ZA DARMO",
            style="Secondary.TButton",
            state="disabled",
            command=self._analyze_with_ai,
        )
        self.ai_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        self.ai_info_label = ttk.Label(
            ai_panel,
            text=(
                "AI porówna K/D/A, farmę, tempo zdobywania dusz i timingi itemów. "
                "Wykorzystuje darmowy router OpenRouter (do 50 zapytań dziennie), "
                "wyłącznie dostawców z zerowym przechowywaniem danych (ZDR), "
                "bez płatnych fallbacków."
            ),
            style="PanelMuted.TLabel",
            wraplength=900,
        )
        self.ai_info_label.grid(row=1, column=0, sticky="ew", pady=(5, 7))
        self.ai_consent_check = ttk.Checkbutton(
            ai_panel,
            text=(
                "Zgadzam się wysłać do OpenRouter zagregowane statystyki bohatera "
                "(bez SteamID, nazwy profilu i ID meczów) po kliknięciu przycisku."
            ),
            variable=self.ai_share_stats_var,
            style="Panel.TCheckbutton",
            command=self._update_ai_button_state,
        )
        self.ai_consent_check.grid(row=2, column=0, sticky="w", pady=(0, 7))
        self.ai_result_text = ScrolledText(
            ai_panel,
            height=5,
            wrap="word",
            background=PANEL_LIGHT,
            foreground=TEXT,
            insertbackground=TEXT,
            borderwidth=0,
            font=("Segoe UI", 10),
            padx=12,
            pady=9,
        )
        self.ai_result_text.grid(row=3, column=0, sticky="nsew")
        self.ai_result_text.tag_configure(
            "heading",
            foreground=ACCENT_BRIGHT,
            font=("Segoe UI", 10, "bold"),
            spacing3=5,
        )
        self.ai_result_text.tag_configure(
            "body",
            foreground=TEXT,
            spacing1=2,
            spacing3=7,
        )
        self._set_ai_result(
            "Po analizie wybierz dostawcę, zaznacz zgodę i kliknij przycisk.",
            "body",
        )

    def _update_ai_provider_ui(self, reset_consent: bool = True) -> None:
        provider = self.ai_provider_var.get()
        if provider == OPENROUTER_PROVIDER:
            self.ai_info_label.configure(
                text=(
                    "OpenRouter Free: analiza używa wyłącznie dostawców ZDR, "
                    "bez płatnych fallbacków. Limit darmowych zapytań zależy od konta."
                )
            )
            self.ai_consent_check.configure(
                text=(
                    "Zgadzam się wysłać do OpenRouter zagregowane statystyki bohatera "
                    "(bez SteamID, nazwy profilu i ID meczów) po kliknięciu przycisku."
                )
            )
            self.ai_button.configure(text="ANALIZUJ · OPENROUTER")
            self.ai_api_key_entry.configure(state="normal")
        elif provider == COPILOT_PROVIDER:
            self.ai_info_label.configure(
                text=(
                    "Microsoft Copilot SDK korzysta z Twojego logowania GitHub Copilot "
                    "i limitu planu. Nie dostaje narzędzi do przeglądania plików ani "
                    "wykonywania poleceń. Pierwsze użycie pobiera lokalny runtime SDK."
                )
            )
            self.ai_consent_check.configure(
                text=(
                    "Zgadzam się wysłać do GitHub Copilot zagregowane statystyki "
                    "(bez SteamID, nazwy profilu i ID meczów), używając limitu mojego planu."
                )
            )
            self.ai_button.configure(text="ANALIZUJ · COPILOT")
            self.ai_api_key_entry.configure(state="disabled")
        else:
            self.ai_info_label.configure(text="Wybierz prawidłowego dostawcę AI w Ustawieniach.")
            self.ai_consent_check.configure(text="Wybierz dostawcę AI w Ustawieniach.")
            self.ai_button.configure(text="ANALIZUJ · AI")
            self.ai_api_key_entry.configure(state="disabled")
        if reset_consent:
            self.ai_share_stats_var.set(False)
            self._reset_ai_coaching()
        else:
            self._update_ai_button_state()

    def _set_ai_result(self, text: str, tag: str) -> None:
        self.ai_result_text.configure(state="normal")
        self.ai_result_text.delete("1.0", "end")
        self.ai_result_text.insert("end", text, tag)
        self.ai_result_text.configure(state="disabled")

    def _update_ai_button_state(self) -> None:
        enabled = (
            self.current_report is not None
            and self.ai_share_stats_var.get()
            and not self.ai_is_loading
        )
        self.ai_button.configure(state="normal" if enabled else "disabled")
        self.ai_provider_combo.configure(
            state="disabled" if self.ai_is_loading else "readonly"
        )

    def _on_ai_provider_changed(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self._update_ai_provider_ui()

    def _reset_ai_coaching(self) -> None:
        self.ai_request_generation += 1
        self.ai_is_loading = False
        self.ai_share_stats_var.set(False)
        self._set_ai_result(
            "Po analizie wybierz dostawcę, zaznacz zgodę i kliknij przycisk.",
            "body",
        )
        self._update_ai_button_state()

    def _analyze_with_ai(self) -> None:
        report = self.current_report
        if report is None:
            self._set_ai_result("Najpierw przeanalizuj mecze.", "body")
            return
        if not self.ai_share_stats_var.get():
            self._set_ai_result(
                "Zaznacz zgodę na wysłanie zagregowanych statystyk do wybranego dostawcy.",
                "body",
            )
            return
        provider = self.ai_provider_var.get()
        api_key: str | None = None
        if provider == OPENROUTER_PROVIDER:
            api_key = self.openrouter_api_key_var.get().strip()
            if not api_key:
                messagebox.showerror(
                    "Brak klucza OpenRouter",
                    "Wpisz własny klucz API OpenRouter w zakładce Ustawienia.",
                    parent=self.root,
                )
                self.notebook.select(self.settings_tab)
                self.ai_api_key_entry.focus_set()
                return
        elif provider != COPILOT_PROVIDER:
            self._set_ai_result(
                "Wybierz prawidłowego dostawcę AI w Ustawieniach.",
                "body",
            )
            self.notebook.select(self.settings_tab)
            return
        if self.dataset is None:
            self._set_ai_result(
                "Brak katalogu itemów. Odśwież analizę i spróbuj ponownie.",
                "body",
            )
            return
        try:
            context = build_ai_coaching_context(report, self.dataset.items)
        except CoachError as exc:
            self._set_ai_result(str(exc), "body")
            return

        self.ai_request_generation += 1
        request_generation = self.ai_request_generation
        self.ai_is_loading = True
        self._set_ai_result(
            "Analizuję zagregowane statystyki maksymalnie 50 najnowszych meczów…",
            "body",
        )
        self._update_ai_button_state()
        Thread(
            target=self._request_ai_tips,
            args=(provider, api_key, context, request_generation),
            daemon=True,
        ).start()

    def _request_ai_tips(
        self,
        provider: str,
        api_key: str | None,
        context: dict[str, Any],
        request_generation: int,
    ) -> None:
        try:
            if provider == OPENROUTER_PROVIDER and api_key is not None:
                answer = request_openrouter_coaching(api_key, context)
            elif provider == COPILOT_PROVIDER:
                answer = request_copilot_coaching(context)
            else:
                raise CoachError("Nieprawidłowa konfiguracja dostawcy AI.")
        except CoachError as exc:
            self._schedule_ui(
                self._on_ai_tips_error,
                str(exc),
                request_generation,
            )
            return
        self._schedule_ui(
            self._on_ai_tips_ready,
            answer,
            request_generation,
        )

    def _on_ai_tips_ready(self, answer: str, request_generation: int) -> None:
        if request_generation != self.ai_request_generation:
            return
        self.ai_is_loading = False
        self._update_ai_button_state()
        self._set_ai_result("AI · PLAN NA KOLEJNĄ GRĘ\n\n" + answer, "body")
        self.status_label.configure(text="Analiza AI gotowa.")

    def _on_ai_tips_error(self, error: str, request_generation: int) -> None:
        if request_generation != self.ai_request_generation:
            return
        self.ai_is_loading = False
        self._update_ai_button_state()
        self._set_ai_result(f"Nie udało się uzyskać wskazówek AI: {error}", "body")
        self.status_label.configure(text="Analiza AI nie powiodła się.")

    def _render_items(self, report: HeroReport) -> None:
        self._close_item_details()
        for content in (self.owned_items_frame, self.recommended_items_frame):
            for child in content.winfo_children():
                child.destroy()
        self.item_image_buttons.clear()
        self.pending_item_images.clear()
        self.owned_items_placeholder = ttk.Label(
            self.owned_items_frame,
            text="Brak szczegółowych zakupów w dostępnych meczach.",
            style="ItemEmpty.TLabel",
            wraplength=390,
            justify="center",
        )
        self.recommended_items_placeholder = ttk.Label(
            self.recommended_items_frame,
            text="Nie znaleziono jeszcze propozycji dla tego bohatera.",
            style="ItemEmpty.TLabel",
            wraplength=390,
            justify="center",
        )
        if not report.recommendations:
            self.recommended_items_placeholder.configure(
                text=(
                    f"Nie udało się pobrać mety: {report.meta_error}"
                    if report.meta_error
                    else "Brak przedmiotów z wiarygodnymi danymi mety dla tego bohatera."
                )
            )
        self.owned_items_placeholder.grid(
            row=0, column=0, sticky="w", padx=9, pady=10
        )
        self.recommended_items_placeholder.grid(
            row=0, column=0, sticky="w", padx=9, pady=10
        )

        purchase_times: dict[int, list[int]] = {}
        for game in report.games:
            for item_id, purchase_time in game.purchase_times.items():
                purchase_times.setdefault(item_id, []).append(purchase_time)

        owned_rows = sorted(
            purchase_times.items(),
            key=lambda entry: (
                median(entry[1]),
                str(self.dataset.items.get(entry[0], {}).get("name", "")).casefold()
                if self.dataset
                else "",
            ),
        )
        self.owned_items_count_label.configure(text=str(len(owned_rows)))
        self.recommended_items_count_label.configure(
            text=str(len(report.recommendations))
        )
        if owned_rows:
            self.owned_items_placeholder.destroy()
            for row, (item_id, times) in enumerate(owned_rows):
                times.sort()
                item = self.dataset.items.get(item_id, {}) if self.dataset else {}
                name = str(item.get("name") or f"Item {item_id}")
                low_index = (len(times) - 1) // 4
                high_index = (3 * (len(times) - 1) + 3) // 4
                time_range = (
                    f"{format_game_time(times[low_index])}–"
                    f"{format_game_time(times[high_index])}"
                )
                time_caption = "Kupiłeś:" if len(times) == 1 else "Zwykle kupujesz:"
                self._add_item_row(
                    self.owned_items_frame,
                    row,
                    item_id,
                    name,
                    f"{time_caption} {time_range}",
                    f"Kupiony w {len(times)} "
                    f"{'meczu' if len(times) == 1 else 'meczach'}",
                    own_timing=time_range,
                )

        if report.recommendations:
            self.recommended_items_placeholder.destroy()
            for row, recommendation in enumerate(report.recommendations):
                action = self._recommendation_action(
                    recommendation,
                    purchase_times.get(recommendation.item_id, []),
                )
                evidence = (
                    f"Sygnał mety: +{recommendation.wpa:.1f} pkt proc. · "
                    f"{recommendation.purchases:,} zakupów".replace(",", " ")
                )
                self._add_item_row(
                    self.recommended_items_frame,
                    row,
                    recommendation.item_id,
                    recommendation.name,
                    action,
                    evidence,
                    recommendation=recommendation,
                    cost=recommendation.cost,
                )
        if report.timing_error:
            self.items_status.configure(text=f"Nie udało się pobrać timingów mety: {report.timing_error}")

    @staticmethod
    def _recommendation_action(
        recommendation: Recommendation,
        own_times: list[int],
    ) -> str:
        window = re.match(r"^(\d+)[–-](\d+)\s*min$", recommendation.typical_window)
        if own_times:
            own_median = int(median(own_times))
            own_time_text = format_game_time(own_median)
            if window:
                start_s = int(window.group(1)) * 60
                end_s = int(window.group(2)) * 60
                if own_median > end_s + 120:
                    return (
                        f"Przetestuj wcześniej: zwykle kupujesz około {own_time_text}, "
                        f"a meta wskazuje {recommendation.typical_window}."
                    )
                if own_median < start_s - 120:
                    return (
                        f"Kupujesz wcześniej niż typowo w mecie ({own_time_text} vs "
                        f"{recommendation.typical_window}). Nie opóźniaj bez powodu."
                    )
                return (
                    f"Timing pasuje: kupujesz około {own_time_text}, "
                    f"okno mety to {recommendation.typical_window}."
                )
            if recommendation.target_source == "Twoje wygrane":
                return f"Zachowaj timing z wygranych: około {recommendation.target}."
            return f"Kupujesz zwykle około {own_time_text}; meta nie ma danych o timingu."
        if window:
            return (
                "Nie widzę itemu w ostatnich szczegółowych zakupach. "
                f"Przetestuj go około {recommendation.typical_window}."
            )
        return (
            "Nie widzę itemu w ostatnich szczegółowych zakupach; "
            "brak danych, by wskazać konkretny czas."
        )

    def _add_item_row(
        self,
        parent: ttk.Frame,
        row: int,
        item_id: int,
        name: str,
        timing: str,
        evidence: str,
        recommendation: Recommendation | None = None,
        own_timing: str | None = None,
        cost: int | None = None,
    ) -> None:
        card = tk.Frame(
            parent,
            background=ITEM_CARD,
            highlightbackground="#343640",
            highlightcolor=ACCENT,
            highlightthickness=1,
            borderwidth=0,
        )
        card.grid(row=row, column=0, sticky="ew", padx=4, pady=5)
        card.columnconfigure(2, weight=1)
        accent_rail = tk.Frame(
            card,
            background=ACCENT if recommendation else "#555963",
            width=3,
        )
        accent_rail.grid(row=0, column=0, sticky="ns")
        icon_frame = tk.Frame(
            card,
            width=76,
            height=76,
            background=BACKGROUND,
            highlightbackground=ACCENT if recommendation else "#48434a",
            highlightcolor=ACCENT,
            highlightthickness=1,
            borderwidth=1,
            relief="solid",
        )
        icon_frame.grid(
            row=0,
            column=1,
            rowspan=4,
            sticky="nw",
            padx=(10, 12),
            pady=9,
        )
        icon_frame.grid_propagate(False)
        icon = tk.Button(
            icon_frame,
            text="—",
            background=BACKGROUND,
            foreground=ACCENT_BRIGHT,
            activebackground=PANEL_LIGHT,
            activeforeground=TEXT,
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            cursor="hand2",
            command=lambda: self._open_item_details(
                item_id,
                owner=card,
                recommendation=recommendation,
                own_timing=own_timing,
            ),
        )
        icon.pack(fill="both", expand=True)
        self.item_image_buttons.setdefault(item_id, []).append(icon)
        content = ttk.Frame(card, style="ItemCard.TFrame", padding=(0, 9, 10, 9))
        content.grid(row=0, column=2, sticky="nsew")
        content.columnconfigure(0, weight=1)
        header = ttk.Frame(content, style="ItemCard.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(
            header,
            text=name,
            style="ItemName.TLabel",
            wraplength=340,
        ).grid(row=0, column=0, sticky="w")

        item = self.dataset.items.get(item_id, {}) if self.dataset else {}
        raw_cost = cost if cost is not None else item.get("cost")
        if isinstance(raw_cost, int) and raw_cost > 0:
            cost_text = f"{raw_cost:,} dusz".replace(",", " ")
            ttk.Label(header, text=cost_text, style="ItemCost.TLabel").grid(
                row=0, column=1, sticky="ne", padx=(8, 0)
            )

        ttk.Label(
            content,
            text="OKNO ZAKUPU W MECIE" if recommendation else "TWÓJ TYPOWY CZAS",
            style="ItemCaption.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(7, 0))
        primary_timing = (
            recommendation.typical_window
            if recommendation
            else own_timing or timing
        )
        ttk.Label(
            content,
            text=primary_timing,
            style="ItemTiming.TLabel" if recommendation else "YourTiming.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(1, 2))

        if recommendation:
            ttk.Label(
                content,
                text=timing,
                style="ItemAction.TLabel",
                wraplength=365,
                justify="left",
            ).grid(row=3, column=0, sticky="w", pady=(2, 3))
        ttk.Label(
            content,
            text=evidence,
            style="ItemMuted.TLabel",
            wraplength=365,
            justify="left",
        ).grid(row=4, column=0, sticky="w", pady=(2, 0))
        self._request_item_image(item_id)

    def _request_item_image(self, item_id: int) -> None:
        item = self.dataset.items.get(item_id, {}) if self.dataset else {}
        image_url = item.get("image")
        if not isinstance(image_url, str) or not image_url:
            return
        buttons = self.item_image_buttons.get(item_id, [])
        if item_id in self.item_images:
            for button in buttons:
                if button.winfo_exists():
                    button.configure(image=self.item_images[item_id], text="")
            return
        if item_id in self.pending_item_images:
            return

        self.pending_item_images.add(item_id)
        Thread(
            target=self._download_item_image,
            args=(item_id, image_url),
            daemon=True,
        ).start()

    def _schedule_ui(self, callback: Callable[..., object], *args: object) -> None:
        try:
            self.root.after(0, callback, *args)
        except (RuntimeError, tk.TclError):
            return

    def _download_item_image(self, item_id: int, image_url: str) -> None:
        try:
            parsed = urlparse(image_url)
            if parsed.scheme != "https" or parsed.hostname != "assets-bucket.deadlock-api.com":
                raise ValueError("Grafika przedmiotu ma nieoczekiwany adres.")
            request = Request(image_url, headers={"User-Agent": "DeadlockCoach/0.1"})
            with urlopen(request, timeout=15) as response:
                final_url = urlparse(response.geturl())
                if final_url.scheme != "https" or final_url.hostname != parsed.hostname:
                    raise ValueError("Serwer grafiki przekierował na nieoczekiwany adres.")
                image_data = response.read(MAX_ITEM_IMAGE_BYTES + 1)
            if len(image_data) > MAX_ITEM_IMAGE_BYTES:
                raise ValueError("Grafika przedmiotu jest zbyt duża.")
            if len(image_data) < 24 or not image_data.startswith(PNG_SIGNATURE):
                raise ValueError("Grafika przedmiotu nie jest poprawnym plikiem PNG.")
            width, height = unpack(">II", image_data[16:24])
            if width < 1 or height < 1 or width > 1024 or height > 1024:
                raise ValueError("Grafika przedmiotu ma nieprawidłowy rozmiar.")
            self._schedule_ui(self._on_item_image_loaded, item_id, image_data)
        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            ValueError,
        ) as exc:
            self._schedule_ui(self._on_item_image_failed, item_id, str(exc))

    def _on_item_image_loaded(self, item_id: int, image_data: bytes) -> None:
        self.pending_item_images.discard(item_id)
        self.item_image_data[item_id] = image_data
        try:
            photo = tk.PhotoImage(data=b64encode(image_data).decode("ascii"))
        except tk.TclError as exc:
            self._on_item_image_failed(item_id, str(exc))
            return
        scale = max(
            1,
            (photo.width() + 87) // 88,
            (photo.height() + 87) // 88,
        )
        if scale > 1:
            photo = photo.subsample(scale, scale)
        self.item_images[item_id] = photo
        for button in self.item_image_buttons.get(item_id, []):
            if button.winfo_exists():
                button.configure(image=photo, text="")

    def _on_item_image_failed(self, item_id: int, error: str) -> None:
        self.pending_item_images.discard(item_id)
        if self.item_image_buttons.get(item_id):
            self.items_status.configure(text=f"Nie udało się pobrać jednej z grafik: {error}")

    @staticmethod
    def _item_property_rows(item: dict[str, object]) -> list[tuple[str, str]]:
        properties = item.get("properties")
        entries = (
            list(properties.values())
            if isinstance(properties, dict)
            else properties
            if isinstance(properties, list)
            else []
        )
        rows: list[tuple[bool, str, str]] = []
        for prop in entries:
            if not isinstance(prop, dict):
                continue
            label = prop.get("label")
            value = prop.get("value")
            if not isinstance(label, str) or value is None:
                continue
            value_text = str(value).strip()
            if not value_text:
                continue
            try:
                number = float(value_text.rstrip("%"))
            except ValueError:
                number = None
            if number == 0 or number == -1:
                continue
            if re.fullmatch(r"-?\d+\.0+", value_text):
                value_text = value_text.split(".", 1)[0]
            postfix = str(prop.get("postfix") or "")
            translated_label = ITEM_PROPERTY_LABELS_PL.get(label, "Pozostały efekt")
            rows.append(
                (
                    bool(prop.get("tooltip_is_important")),
                    translated_label,
                    f"{value_text}{postfix}",
                )
            )
        rows.sort(key=lambda row: not row[0])
        return [(label, value) for _important, label, value in rows[:6]]

    def _open_item_details(
        self,
        item_id: int,
        owner: tk.Widget,
        recommendation: Recommendation | None = None,
        own_timing: str | None = None,
    ) -> None:
        if (
            self.item_detail_card is not None
            and self.item_detail_owner is owner
            and self.item_detail_card.winfo_exists()
        ):
            return
        self._close_item_details()
        item = self.dataset.items.get(item_id, {}) if self.dataset else {}
        name = (
            recommendation.name
            if recommendation
            else str(item.get("name") or f"Item {item_id}")
        )
        card = tk.Frame(
            self.root,
            background=PANEL,
            highlightbackground=ACCENT,
            highlightcolor=ACCENT,
            highlightthickness=1,
            borderwidth=1,
            relief="solid",
        )
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)
        self.item_detail_card = card
        self.item_detail_owner = owner

        header = ttk.Frame(card, style="Panel.TFrame", padding=(12, 10))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        photo = self.item_images.get(item_id)
        if photo:
            ttk.Label(header, image=photo).grid(
                row=0, column=0, rowspan=2, sticky="w", padx=(0, 10)
            )
        ttk.Label(
            header,
            text=name,
            style="Section.TLabel",
            wraplength=250,
        ).grid(row=0, column=1, sticky="w")
        raw_cost = recommendation.cost if recommendation else item.get("cost")
        cost = (
            f"{raw_cost:,} dusz".replace(",", " ")
            if isinstance(raw_cost, int) and raw_cost > 0
            else "Koszt nieznany"
        )
        ttk.Label(
            header,
            text=cost,
            style="PanelMuted.TLabel",
        ).grid(row=1, column=1, sticky="w", pady=(3, 0))
        tk.Button(
            header,
            text="×",
            background=PANEL,
            foreground=MUTED,
            activebackground=PANEL_LIGHT,
            activeforeground=TEXT,
            relief="flat",
            borderwidth=0,
            command=self._close_item_details,
        ).grid(row=0, column=2, rowspan=2, sticky="ne", padx=(8, 0))

        timing_text = (
            (
                f"Meta: {recommendation.typical_window} · "
                f"Twój cel: {recommendation.target}"
            )
            if recommendation
            else f"Twój typowy czas zakupu: {own_timing or 'brak danych'}"
        )
        ttk.Label(
            card,
            text=timing_text,
            style="Panel.TLabel",
            wraplength=330,
            padding=(12, 4),
        ).grid(row=1, column=0, sticky="ew")
        effects = ttk.Frame(card, style="Panel.TFrame", padding=(12, 6))
        effects.grid(row=2, column=0, sticky="nsew")
        effects.columnconfigure(0, weight=1)
        ttk.Label(
            effects,
            text="POLSKI SKRÓT EFEKTÓW",
            style="Section.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))
        property_rows = self._item_property_rows(item)
        if property_rows:
            for row, (label, value) in enumerate(property_rows, start=1):
                line = ttk.Frame(effects, style="Panel.TFrame")
                line.grid(row=row, column=0, sticky="ew", pady=2)
                line.columnconfigure(0, weight=1)
                ttk.Label(line, text=label, style="PanelMuted.TLabel").grid(
                    row=0, column=0, sticky="w"
                )
                ttk.Label(
                    line,
                    text=value,
                    style="Panel.TLabel",
                ).grid(row=0, column=1, sticky="e", padx=(8, 0))
        else:
            ttk.Label(
                effects,
                text="Katalog API nie udostępnia przetłumaczonych statystyk tego itemu.",
                style="PanelMuted.TLabel",
                wraplength=330,
            ).grid(row=1, column=0, sticky="w")
        ttk.Label(
            card,
            text="Skrót po polsku na podstawie parametrów API — nie jest to oficjalny tekst z gry.",
            style="Muted.TLabel",
            wraplength=330,
            padding=(12, 4, 12, 9),
        ).grid(row=3, column=0, sticky="w")

        self.root.update_idletasks()
        card_width = 370
        card_height = 300
        root_width = self.root.winfo_width()
        root_height = self.root.winfo_height()
        owner_x = owner.winfo_rootx() - self.root.winfo_rootx()
        owner_y = owner.winfo_rooty() - self.root.winfo_rooty()
        x = owner_x + owner.winfo_width() + 8
        if x + card_width > root_width - 8:
            x = owner_x - card_width - 8
        x = max(8, min(x, root_width - card_width - 8))
        y = owner_y + (owner.winfo_height() - card_height) // 2
        y = max(8, min(y, root_height - card_height - 8))
        card.place(x=x, y=y, width=card_width, height=card_height)
        card.lift()

    def _build_settings(self) -> None:
        self.settings_tab.columnconfigure(0, weight=1)
        self.settings_tab.rowconfigure(0, weight=1)
        canvas = tk.Canvas(
            self.settings_tab,
            background=BACKGROUND,
            borderwidth=0,
            highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(self.settings_tab, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        page = ttk.Frame(canvas, padding=(10, 8))
        content_window = canvas.create_window((0, 0), window=page, anchor="nw")
        page.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(content_window, width=event.width),
        )
        page.columnconfigure(0, weight=1)
        ttk.Label(page, text="Ustaw Coach'a pod siebie", style="Title.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        ttk.Label(
            page,
            text="Wszystko poza SteamID jest opcjonalne. Zmiany zapisz przyciskiem na dole.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(0, 17))

        profile = ttk.Frame(page, style="Panel.TFrame", padding=(17, 15))
        profile.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        profile.columnconfigure(1, weight=1)
        ttk.Label(profile, text="TWOJE KONTO", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12)
        )
        ttk.Label(profile, text="SteamID3 / SteamID64", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 18), pady=5
        )
        ttk.Entry(profile, textvariable=self.account_var).grid(
            row=1, column=1, sticky="ew", padx=(0, 8), pady=5
        )
        ttk.Button(
            profile,
            text="POBIERZ ID ZE STEAM",
            style="Secondary.TButton",
            command=self._detect_steam_id,
        ).grid(
            row=1, column=2, sticky="e", pady=5
        )
        ttk.Label(profile, text="Ile gier analizować?", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 18), pady=5
        )
        ttk.Combobox(
            profile,
            textvariable=self.match_count_var,
            values=MATCH_COUNTS,
            state="readonly",
            width=9,
        ).grid(row=2, column=1, sticky="w", pady=5)
        ttk.Label(profile, text="Ulubieni bohaterowie (opcjonalnie)", style="Panel.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 18), pady=5
        )
        ttk.Entry(profile, textvariable=self.favorite_heroes_var).grid(
            row=3, column=1, sticky="ew", pady=5
        )
        ttk.Label(
            profile,
            text="Wpisz nazwy po przecinku. Coach wybierze pierwszego bohatera znalezionego w pobranej historii.",
            style="PanelMuted.TLabel",
            wraplength=650,
        ).grid(row=4, column=1, sticky="w", pady=(0, 3))
        ttk.Label(
            profile,
            text="„Wszystkie” pobiera pełną dostępną historię. Szczegółowe zakupy i zgony są dostępne dla maks. 100 najnowszych gier.",
            style="PanelMuted.TLabel",
            wraplength=720,
        ).grid(row=5, column=1, sticky="w", pady=(2, 3))

        training = ttk.Frame(page, style="Panel.TFrame", padding=(17, 15))
        training.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        training.columnconfigure(1, weight=1)
        ttk.Label(training, text="JAK CHCESZ GRAĆ?", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12)
        )
        ttk.Label(training, text="Główny cel", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 18), pady=5
        )
        ttk.Combobox(
            training,
            textvariable=self.training_goal_var,
            values=GOALS,
            state="readonly",
            width=24,
        ).grid(row=1, column=1, sticky="w", pady=5)
        ttk.Label(
            training,
            text="„Mniej zgonów” lub „Więcej farmy” ustawia kolejność porad. „Automatycznie” sam wybiera najważniejszy wzorzec.",
            style="PanelMuted.TLabel",
            wraplength=650,
        ).grid(row=2, column=1, sticky="w", pady=(0, 3))

        ai = ttk.Frame(page, style="Panel.TFrame", padding=(17, 15))
        ai.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        ai.columnconfigure(1, weight=1)
        ttk.Label(ai, text="TRENER AI", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        ttk.Label(ai, text="Dostawca", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 18), pady=5
        )
        self.ai_provider_combo = ttk.Combobox(
            ai,
            textvariable=self.ai_provider_var,
            values=AI_PROVIDERS,
            state="readonly",
            width=26,
        )
        self.ai_provider_combo.grid(row=1, column=1, sticky="w", pady=5)
        self.ai_provider_combo.bind("<<ComboboxSelected>>", self._on_ai_provider_changed)
        ttk.Label(ai, text="Klucz OpenRouter", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 18), pady=5
        )
        self.ai_api_key_entry = ttk.Entry(
            ai,
            textvariable=self.openrouter_api_key_var,
            show="*",
        )
        self.ai_api_key_entry.grid(row=2, column=1, sticky="ew", pady=5)
        ttk.Label(
            ai,
            text=(
                "Klucz zostaje tylko w pamięci aplikacji i nie trafia do pliku ustawień. "
                "Utwórz go na openrouter.ai/keys albo ustaw zmienną OPENROUTER_API_KEY. "
                "OpenRouter Free nie przełącza się na płatne modele. Dla Copilot zaloguj "
                "się osobno przez GitHub Copilot CLI (polecenie „copilot login”)."
            ),
            style="PanelMuted.TLabel",
            wraplength=720,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(1, 3))

        local = ttk.Frame(page, style="Panel.TFrame", padding=(17, 15))
        local.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        local.columnconfigure(1, weight=1)
        ttk.Label(local, text="DANE Z PLIKU NA KOMPUTERZE", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 7)
        )
        ttk.Label(
            local,
            text="Opcjonalnie wybierz folder z plikami JSON zawierającymi dane meczów Deadlock API. Analizujemy tylko te pliki.",
            style="PanelMuted.TLabel",
            wraplength=720,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 9))
        ttk.Label(local, text="Folder", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 14)
        )
        ttk.Entry(local, textvariable=self.local_folder_var).grid(
            row=2, column=1, sticky="ew", padx=(0, 8)
        )
        ttk.Button(
            local,
            text="WYBIERZ",
            style="Secondary.TButton",
            command=self._browse_local_folder,
        ).grid(row=2, column=2, sticky="e")

        safety = ttk.Frame(page, style="Panel.TFrame", padding=(17, 13))
        safety.grid(row=6, column=0, sticky="ew", pady=(0, 14))
        ttk.Label(safety, text="BEZPIECZNE ŹRÓDŁA", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            safety,
            text="Coach nie odczytuje pamięci gry, nie wstrzykuje kodu, nie steruje grą ani nie skanuje dysku. "
            "Przycisk wykrywania SteamID odczytuje tylko ActiveUser z rejestru Windows. "
            "Dane meczów pobiera z publicznego API oraz, opcjonalnie, z plików JSON w folderze wybranym przez Ciebie. "
            "Nie analizuje plików .dem ani nie wykrywa meczu na żywo. Żadne narzędzie zewnętrzne nie może obiecać "
            "100% gwarancji dotyczącej decyzji Valve.",
            style="PanelMuted.TLabel",
            wraplength=780,
        ).pack(anchor="w", pady=(5, 0))

        buttons = ttk.Frame(page)
        buttons.grid(row=7, column=0, sticky="ew")
        ttk.Button(buttons, text="ZAPISZ USTAWIENIA", command=self._save_settings).pack(
            side="left"
        )
        ttk.Button(
            buttons,
            text="PRZYWRÓĆ DOMYŚLNE",
            style="Secondary.TButton",
            command=self._restore_defaults,
        ).pack(side="left", padx=(9, 0))

    def _browse_local_folder(self) -> None:
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Wybierz folder z plikami JSON meczów",
            mustexist=True,
        )
        if selected:
            self.local_folder_var.set(selected)

    def _detect_steam_id(self) -> None:
        try:
            steam_id = detect_steam_id64()
        except CoachError as exc:
            messagebox.showerror("Nie wykryto SteamID", str(exc), parent=self.root)
            return
        self.account_var.set(steam_id)
        self.status_label.configure(
            text="Wykryto SteamID z rejestru Windows. Kliknij Zapisz ustawienia, jeśli chcesz je zachować."
        )

    def _save_settings(self) -> None:
        raw_account_id = self.account_var.get().strip()
        if raw_account_id:
            try:
                normalize_account_id(raw_account_id)
            except ValueError as exc:
                messagebox.showerror("Nieprawidłowy SteamID", str(exc), parent=self.root)
                return
        if self.match_count_var.get() not in MATCH_COUNTS:
            messagebox.showerror(
                "Nieprawidłowa liczba meczów",
                "Wybierz liczbę meczów z listy.",
                parent=self.root,
            )
            return
        if self.training_goal_var.get() not in GOALS:
            messagebox.showerror(
                "Nieprawidłowy cel",
                "Wybierz cel treningowy z listy.",
                parent=self.root,
            )
            return
        folder = self.local_folder_var.get().strip()
        if folder and not Path(folder).expanduser().is_dir():
            messagebox.showerror(
                "Folder nie istnieje",
                "Wybierz istniejący folder albo wyczyść to pole.",
                parent=self.root,
            )
            return

        if self.ai_provider_var.get() not in AI_PROVIDERS:
            messagebox.showerror(
                "Nieprawidłowy dostawca AI",
                "Wybierz dostawcę z listy.",
                parent=self.root,
            )
            return

        settings = {
            "account_id": raw_account_id,
            "match_count": self.match_count_var.get(),
            "favorite_heroes": self.favorite_heroes_var.get().strip(),
            "training_goal": self.training_goal_var.get(),
            "local_folder": folder,
            "ai_provider": self.ai_provider_var.get(),
        }
        path = _settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = path.with_suffix(".tmp")
            temporary_path.write_text(
                json.dumps(settings, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temporary_path.replace(path)
        except OSError as exc:
            messagebox.showerror(
                "Nie udało się zapisać ustawień",
                str(exc),
                parent=self.root,
            )
            return
        self.status_label.configure(text="Ustawienia zapisane.")

    def _restore_defaults(self) -> None:
        self.account_var.set("")
        self.match_count_var.set("Wszystkie")
        self.favorite_heroes_var.set("")
        self.training_goal_var.set(GOALS[0])
        self.local_folder_var.set("")
        self.ai_provider_var.set(OPENROUTER_PROVIDER)
        self.openrouter_api_key_var.set("")
        self._update_ai_provider_ui(reset_consent=False)
        self._reset_ai_coaching()
        self.status_label.configure(text="Przywrócono wartości domyślne. Kliknij „Zapisz ustawienia”.")

    def _analyze(self) -> None:
        if self.is_loading:
            return
        raw_account_id = self.account_var.get().strip()
        try:
            normalize_account_id(raw_account_id)
        except ValueError as exc:
            messagebox.showerror("Najpierw wpisz SteamID", str(exc), parent=self.root)
            self.notebook.select(self.settings_tab)
            return
        if self.match_count_var.get() not in MATCH_COUNTS:
            messagebox.showerror(
                "Nieprawidłowa liczba meczów",
                "Wybierz liczbę z zakładki Ustawienia.",
                parent=self.root,
            )
            return
        local_folder = self.local_folder_var.get().strip()
        if local_folder and not Path(local_folder).expanduser().is_dir():
            messagebox.showerror(
                "Folder nie istnieje",
                "Popraw folder w zakładce Ustawienia albo wyczyść to pole.",
                parent=self.root,
            )
            self.notebook.select(self.settings_tab)
            return

        self.notebook.select(self.dashboard)
        self.generation += 1
        generation = self.generation
        self.dataset = None
        self.hero_combo.configure(state="disabled", values=())
        self._clear_results()
        selected_count = self.match_count_var.get()
        match_limit = None if selected_count == "Wszystkie" else int(selected_count)
        self._set_busy(True, "Pobieram historię meczów…")
        Thread(
            target=self._load_dataset,
            args=(raw_account_id, match_limit, local_folder, generation),
            daemon=True,
        ).start()

    def _load_dataset(
        self,
        account_id: str,
        match_limit: int | None,
        local_folder: str,
        generation: int,
    ) -> None:
        try:
            dataset = load_dataset(account_id, match_limit, local_folder)
        except (CoachError, ValueError) as exc:
            self.root.after(0, self._on_load_error, str(exc), generation)
            return
        self.root.after(0, self._on_dataset_loaded, dataset, generation)

    def _preferred_hero_id(self, dataset: Dataset, hero_counts: Counter[int]) -> int:
        preferences = [
            name.strip().casefold()
            for name in self.favorite_heroes_var.get().split(",")
            if name.strip()
        ]
        for preferred_name in preferences:
            for hero_id, hero_name in dataset.heroes.items():
                if hero_name.casefold() == preferred_name and hero_id in hero_counts:
                    return hero_id
        return sorted(hero_counts, key=lambda hero_id: (-hero_counts[hero_id], hero_id))[0]

    def _on_dataset_loaded(self, dataset: Dataset, generation: int) -> None:
        if generation != self.generation:
            return
        self.dataset = dataset
        hero_counts = Counter(game.hero_id for game in dataset.games)
        default_hero_id = self._preferred_hero_id(dataset, hero_counts)
        sorted_heroes = [default_hero_id] + [
            hero_id
            for hero_id in sorted(
                hero_counts,
                key=lambda value: (-hero_counts[value], value),
            )
            if hero_id != default_hero_id
        ]
        labels = [
            f"{dataset.heroes.get(hero_id, f'Bohater {hero_id}')} — {hero_counts[hero_id]} g."
            for hero_id in sorted_heroes
        ]
        self.hero_ids_by_label = dict(zip(labels, sorted_heroes))
        self.hero_combo.configure(state="readonly", values=labels)
        self.hero_combo.set(labels[0])
        self._set_busy(False, f"Znaleziono {len(dataset.games)} gier. Sprawdzam Twój bohater…")
        self._request_report(default_hero_id)

    def _on_hero_selected(self, _event: tk.Event[tk.Misc]) -> None:
        hero_id = self.hero_ids_by_label.get(self.hero_combo.get())
        if hero_id is not None:
            self._request_report(hero_id)

    def _request_report(self, hero_id: int) -> None:
        if self.dataset is None or self.is_loading:
            return
        self._reset_ai_coaching()
        self.generation += 1
        generation = self.generation
        dataset = self.dataset
        training_goal = self.training_goal_var.get()
        self._set_busy(True, "Porównuję Twoje wygrane i porażki…")
        Thread(
            target=self._load_report,
            args=(dataset, hero_id, training_goal, generation),
            daemon=True,
        ).start()

    def _load_report(
        self,
        dataset: Dataset,
        hero_id: int,
        training_goal: str,
        generation: int,
    ) -> None:
        try:
            report = build_hero_report(dataset, hero_id, training_goal)
        except CoachError as exc:
            self.root.after(0, self._on_load_error, str(exc), generation)
            return
        self.root.after(0, self._on_report_loaded, report, generation)

    def _on_report_loaded(self, report: HeroReport, generation: int) -> None:
        if generation != self.generation:
            return
        status = f"{report.hero_name} · {len(report.games)} gier"
        if self.dataset and self.dataset.warnings:
            status += f" · {self.dataset.warnings[0]}"
        self._set_busy(False, status)
        self._render_report(report)

    def _on_load_error(self, error: str, generation: int) -> None:
        if generation != self.generation:
            return
        self._set_busy(False, "Coś poszło nie tak.")
        messagebox.showerror("Nie udało się pobrać danych", error, parent=self.root)

    def _set_busy(self, busy: bool, status: str) -> None:
        self.is_loading = busy
        self.analyze_button.configure(state="disabled" if busy else "normal")
        self.detect_id_button.configure(state="disabled" if busy else "normal")
        hero_state = "disabled" if busy or self.dataset is None else "readonly"
        self.hero_combo.configure(state=hero_state)
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()
        self.status_label.configure(text=status)

    def _clear_results(self) -> None:
        self._close_item_details()
        self.current_report = None
        self._reset_ai_coaching()
        self.export_button.configure(state="disabled")
        self._set_form_comparison(None)
        self.owned_items_count_label.configure(text="0")
        self.recommended_items_count_label.configure(text="0")
        for value in self.kpi_values:
            value.configure(text="—")
        for child in self.matches_tree.get_children():
            self.matches_tree.delete(child)
        self.overview_label.configure(
            text="Po analizie pokażę tutaj prosty skrót z Twoich meczów."
        )
        for content in (self.owned_items_frame, self.recommended_items_frame):
            for child in content.winfo_children():
                child.destroy()
        self.item_image_buttons.clear()
        self.pending_item_images.clear()
        self.owned_items_placeholder = ttk.Label(
            self.owned_items_frame,
            text="Przeanalizuj mecze, aby zobaczyć swój build.",
            style="PanelMuted.TLabel",
            wraplength=390,
        )
        self.owned_items_placeholder.grid(
            row=0, column=0, sticky="w", padx=9, pady=10
        )
        self.recommended_items_placeholder = ttk.Label(
            self.recommended_items_frame,
            text="Przeanalizuj mecze, aby zobaczyć propozycje.",
            style="PanelMuted.TLabel",
            wraplength=390,
        )
        self.recommended_items_placeholder.grid(
            row=0, column=0, sticky="w", padx=9, pady=10
        )
        self.items_status.configure(
            text="Po lewej: Twoje zakupy. Po prawej: propozycje zmian."
        )
        self.tips_text.configure(state="normal")
        self.tips_text.delete("1.0", "end")
        self.tips_text.insert(
            "end",
            "Po analizie meczów dostaniesz krótkie, konkretne wskazówki.",
            "body",
        )
        self.tips_text.configure(state="disabled")

    def _set_form_comparison(self, comparison: FormComparison | None) -> None:
        if comparison is None:
            self.form_status.configure(text="Od 10 meczów")
            for value in self.form_metric_values.values():
                value.configure(text="—", style="FormValue.TLabel")
            return

        self.form_status.configure(text="Zielony = lepiej")
        values = (
            (
                "wins",
                comparison.recent_win_rate,
                comparison.previous_win_rate,
                " pp",
                True,
                0,
            ),
            (
                "deaths",
                comparison.recent_deaths,
                comparison.previous_deaths,
                "",
                False,
                1,
            ),
            (
                "farm",
                comparison.recent_farm_per_10,
                comparison.previous_farm_per_10,
                "",
                True,
                1,
            ),
        )
        for key, recent, previous, unit, higher_is_better, decimals in values:
            difference = recent - previous
            style = "FormValue.TLabel"
            if difference != 0:
                improved = difference > 0 if higher_is_better else difference < 0
                style = "FormGood.TLabel" if improved else "FormBad.TLabel"
            if key == "wins":
                text = (
                    f"{recent:.0f}% vs {previous:.0f}% "
                    f"({difference:+.0f}{unit})"
                )
            else:
                text = (
                    f"{recent:.{decimals}f} vs {previous:.{decimals}f} "
                    f"({difference:+.{decimals}f}{unit})"
                )
            self.form_metric_values[key].configure(text=text, style=style)

    def _export_matches_csv(self) -> None:
        report = self.current_report
        if report is None:
            return
        safe_hero_name = re.sub(r"[^A-Za-z0-9_-]+", "_", report.hero_name).strip("_")
        initial_name = (
            f"DeadlockCoach_{safe_hero_name or 'Bohater'}_"
            f"{datetime.now():%Y%m%d}.csv"
        )
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="Zapisz statystyki meczów",
            defaultextension=".csv",
            initialfile=initial_name,
            filetypes=(("Pliki CSV", "*.csv"), ("Wszystkie pliki", "*.*")),
        )
        if not destination:
            return
        try:
            with open(destination, "w", newline="", encoding="utf-8-sig") as output:
                writer = csv.writer(output)
                writer.writerow(
                    (
                        "Data",
                        "Bohater",
                        "Wynik",
                        "Zabójstwa",
                        "Zgony",
                        "Asysty",
                        "Miniony / 10 min",
                        "Dusze / min",
                        "Zgony do 10:00",
                        "Czas meczu",
                    )
                )
                for game in report.games:
                    date_text = (
                        datetime.fromtimestamp(game.start_time).strftime(
                            "%Y-%m-%d %H:%M"
                        )
                        if game.start_time > 0
                        else ""
                    )
                    farm = (
                        f"{game.last_hits * 600 / game.duration_s:.1f}"
                        if game.duration_s > 0
                        else ""
                    )
                    souls = (
                        f"{game.net_worth * 60 / game.duration_s:.1f}"
                        if game.duration_s > 0
                        else ""
                    )
                    writer.writerow(
                        (
                            date_text,
                            report.hero_name,
                            "Wygrana" if game.won else "Porażka",
                            game.kills,
                            game.deaths,
                            game.assists,
                            farm,
                            souls,
                            game.early_deaths
                            if game.early_deaths is not None
                            else "",
                            format_game_time(game.duration_s),
                        )
                    )
        except OSError as exc:
            messagebox.showerror(
                "Nie udało się wyeksportować danych",
                str(exc),
                parent=self.root,
            )
            return
        self.status_label.configure(
            text=f"Wyeksportowano {len(report.games)} meczów do CSV."
        )

    def _render_report(self, report: HeroReport) -> None:
        self.current_report = report
        self._reset_ai_coaching()
        self.export_button.configure(state="normal")
        self._set_form_comparison(compare_recent_form(report.games))
        games = report.games
        wins = [game for game in games if game.won]
        win_rate = 100 * len(wins) / len(games)
        avg_kills = mean(game.kills for game in games)
        avg_deaths = mean(game.deaths for game in games)
        avg_assists = mean(game.assists for game in games)
        souls_rates = [
            game.net_worth * 60 / game.duration_s
            for game in games
            if game.duration_s > 0
        ]
        souls_per_min = mean(souls_rates) if souls_rates else 0.0
        values = (
            f"{win_rate:.0f}%",
            str(len(games)),
            f"{avg_kills:.1f} / {avg_deaths:.1f} / {avg_assists:.1f}",
            f"{souls_per_min:,.0f}".replace(",", " "),
        )
        for label, value in zip(self.kpi_values, values):
            label.configure(text=value)

        focus_insight = (
            report.insights[0]
            if report.insights
            else "Zagraj jeszcze kilka gier tym bohaterem, żeby znaleźć powtarzalny nawyk."
        )
        self.overview_label.configure(
            text=(
                f"{report.hero_name} · {win_rate:.0f}% wygranych "
                f"({len(wins)}/{len(games)}) · K/Z/A "
                f"{avg_kills:.1f}/{avg_deaths:.1f}/{avg_assists:.1f}\n"
                f"NASTĘPNY CEL: {shorten(focus_insight, width=110, placeholder='…')}"
            )
        )

        self.tips_text.configure(state="normal")
        self.tips_text.delete("1.0", "end")
        self.tips_text.insert(
            "end",
            f"NASTĘPNYM RAZEM: {report.hero_name} · {len(games)} gier\n\n",
            "heading",
        )
        if report.insights:
            for index, insight in enumerate(report.insights, start=1):
                self.tips_text.insert("end", f"{index}. {insight}\n\n", "body")
        else:
            self.tips_text.insert(
                "end",
                "Zagraj jeszcze kilka gier tym bohaterem, żeby znaleźć powtarzalny nawyk.",
                "body",
            )
        self.tips_text.configure(state="disabled")
        self._render_items(report)

        if report.meta_error:
            self.items_status.configure(
                text=f"Propozycje mety niedostępne: {report.meta_error}"
            )
        else:
            status = (
                "Po lewej czasy Twoich zakupów; po prawej sugestie mety. "
                "Traktuj timing jako wskazówkę, nie sztywną kolejność."
            )
            if report.timing_error:
                status += f" Timingi mety niedostępne: {report.timing_error}"
            self.items_status.configure(text=status)

        for child in self.matches_tree.get_children():
            self.matches_tree.delete(child)
        for game in games:
            date_text = (
                datetime.fromtimestamp(game.start_time).strftime("%d.%m.%Y %H:%M")
                if game.start_time > 0
                else "—"
            )
            farm = (
                f"{game.last_hits * 600 / game.duration_s:.1f}"
                if game.duration_s > 0
                else "—"
            )
            result = "WYGRANA" if game.won else "PORAŻKA"
            self.matches_tree.insert(
                "",
                "end",
                values=(
                    date_text,
                    result,
                    f"{game.kills} / {game.deaths} / {game.assists}",
                    game.early_deaths if game.early_deaths is not None else "—",
                    farm,
                ),
                tags=("win" if game.won else "loss",),
            )


def main() -> None:
    root = tk.Tk()
    DeadlockCoachApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
