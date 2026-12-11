"""Xtream event agenda (v1): browse fixtures rather than fabricated EPG blocks.

GUI has no network calls on the Tk thread. Sources and settings are injected
by the caller to reuse the existing Xtream profile and player.
"""
from __future__ import annotations

from datetime import datetime
import threading
import tkinter as tk
from tkinter import ttk
from zoneinfo import ZoneInfo

from events_schedule import prepare_schedule, load_settings
from events_merge import merge_cross_format_events


def build_agenda(records: list[dict], *, settings: dict | None = None) -> list[dict]:
    valid = [item for item in records
             if isinstance(item, dict) and isinstance(item.get("name"), str)
             and str(item.get("stream_id", "")).isascii()
             and str(item.get("stream_id", "")).isdecimal()]
    return merge_cross_format_events(prepare_schedule(
        valid, settings=settings or load_settings()))


def available_days(events, *, include_old=False, anchor_date=None):
    """Use display timezone dates; old anomaly rows remain reviewable."""
    return sorted({event["local_date"] for event in events
                   if event.get("local_date") and (
                       include_old or not is_old_event(event, anchor_date=anchor_date))})


def is_old_event(event: dict, *, anchor_date=None) -> bool:
    # The normalizer already detects old provider dates via added.
    # An explicit stale warning does not depend on the machine's clock.
    return "fecha_muy_anterior_a_added" in event.get("warnings", [])


def filter_agenda(events, *, day, query="", country="Todos", competition="Todas", sport="Todos",
                  include_old=False):
    needle = query.casefold().strip()
    filtered = []
    for event in events:
        if not include_old and is_old_event(event):
            continue
        if day and event.get("local_date") != day:
            continue
        if country != "Todos" and (event.get("country") or "Sin país") != country:
            continue
        if competition != "Todas" and (event.get("competition") or "Sin competición") != competition:
            continue
        if sport != "Todos" and (event.get("sport") or "Sin identificar") != sport:
            continue
        searchable = " ".join(str(event.get(key) or "") for key in
                              ("match", "home", "away", "competition", "country"))
        if needle and needle not in searchable.casefold():
            continue
        filtered.append(event)
    return sorted(filtered, key=lambda x: (
        x.get("local_datetime") is None,
        x.get("local_datetime") or "9999",
        (x.get("match") or "").casefold()))


def event_observation(event: dict) -> str:
    """Visible scheduling note; reserved for future provider annotations."""
    return ("Hora de emisión probable"
            if event.get("date_confidence") == "probable" else "")


def stream_label(stream: dict, position: int) -> str:
    quality = stream.get("quality")
    # Null quality must not be presented as HD.
    suffix = " · " + str(quality) if quality else " · Calidad no indicada"
    if stream.get("language") == "es":
        suffix += " · Español"
    return f"Emisión {position} · ID {stream['stream_id']}{suffix}"


def open_event_grid(master, *, category_name, fetch_records, play_stream,
                    open_settings=None):
    """Open independent Tk window.

    fetch_records() -> (records, total) is invoked off the UI thread;
    play_stream(event, stream_id) executes on the UI thread.
    """
    window = tk.Toplevel(master)
    window.title(f"Parrilla de eventos · {category_name}")
    window.geometry("1080x690")
    window.minsize(760, 480)
    window.transient(master)
    outer = ttk.Frame(window, padding=12)
    outer.pack(fill="both", expand=True)
    state = {"events": [], "rows": [], "selected": None, "loading": False,
             "generation": 0}
    day_var = tk.StringVar()
    query_var = tk.StringVar()
    country_var = tk.StringVar(value="Todos")
    competition_var = tk.StringVar(value="Todas")
    sport_var = tk.StringVar(value="Todos")
    old_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Preparando la parrilla…")
    timezone_var = tk.StringVar(value="Zona horaria: —")

    heading = ttk.Frame(outer)
    heading.pack(fill="x", pady=(0, 9))
    ttk.Label(heading, text="Parrilla de eventos", font=("", 16, "bold")).pack(side="left")
    ttk.Label(heading, textvariable=timezone_var).pack(side="right")

    filters = ttk.Frame(outer)
    filters.pack(fill="x", pady=(0, 8))
    ttk.Label(filters, text="Día:").pack(side="left")
    day_box = ttk.Combobox(filters, state="readonly", textvariable=day_var, width=14)
    day_box.pack(side="left", padx=(4, 12))
    ttk.Label(filters, text="Buscar:").pack(side="left")
    search_box = ttk.Entry(filters, textvariable=query_var, width=24)
    search_box.pack(side="left", fill="x", expand=True, padx=(4, 12))
    ttk.Label(filters, text="País:").pack(side="left")
    country_box = ttk.Combobox(filters, state="readonly", textvariable=country_var, width=18)
    country_box.pack(side="left", padx=(4, 0))

    controls = ttk.Frame(outer)
    controls.pack(fill="x", pady=(0, 9))
    ttk.Label(controls, text="Competición:").pack(side="left")
    competition_box = ttk.Combobox(controls, state="readonly", textvariable=competition_var, width=27)
    competition_box.pack(side="left", padx=(5, 15))
    ttk.Label(controls, text="Deporte:").pack(side="left")
    sport_box = ttk.Combobox(controls, state="readonly", textvariable=sport_var, width=19)
    sport_box.pack(side="left", padx=(5, 12))
    ttk.Checkbutton(controls, text="Incluir registros antiguos", variable=old_var).pack(side="left")
    refresh_button = ttk.Button(controls, text="Actualizar")
    refresh_button.pack(side="right", padx=(8, 0))
    if open_settings is not None:
        ttk.Button(controls, text="Zonas horarias…", command=open_settings).pack(side="right")

    main = ttk.Panedwindow(outer, orient="horizontal")
    main.pack(fill="both", expand=True)
    left = ttk.Frame(main)
    right = ttk.Frame(main, padding=(12, 0, 0, 0))
    main.add(left, weight=3)
    main.add(right, weight=2)

    columns = ("hour", "match", "competition", "streams", "observations")
    listing = ttk.Treeview(left, columns=columns, show="headings", selectmode="browse")
    for col, label, width, stretch in (
        ("hour", "Hora", 75, False),
        ("match", "Encuentro", 265, True),
        ("competition", "Competición", 165, True),
        ("streams", "Señales", 62, False),
        ("observations", "Observaciones", 195, True),
    ):
        listing.heading(col, text=label)
        listing.column(col, width=width, minwidth=50, stretch=stretch)
    scroll = ttk.Scrollbar(left, orient="vertical", command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    listing.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")

    ttk.Label(right, text="Detalle del encuentro", font=("", 12, "bold")).pack(anchor="w")
    match_var = tk.StringVar(value="Selecciona un encuentro.")
    ttk.Label(right, textvariable=match_var, font=("", 11, "bold"),
              wraplength=310, justify="left").pack(anchor="w", fill="x", pady=(10, 4))
    info_var = tk.StringVar(value="")
    ttk.Label(right, textvariable=info_var, wraplength=310, justify="left").pack(
        anchor="w", fill="x", pady=(0, 10))
    ttk.Label(right, text="Alternativas de reproducción").pack(anchor="w", pady=(0, 4))
    streams = tk.Listbox(right, height=7, exportselection=False)
    streams.pack(fill="x")
    origin_var = tk.StringVar(value="")
    ttk.Label(right, textvariable=origin_var, wraplength=310, justify="left").pack(
        anchor="w", fill="x", pady=(10, 5))
    play_button = ttk.Button(right, text="Reproducir emisión")
    play_button.pack(anchor="w", pady=(8, 0))
    play_button.state(["disabled"])

    ttk.Label(outer, textvariable=status_var).pack(anchor="w", fill="x", pady=(8, 0))
    ttk.Label(outer,
              text="Horarios calculados con las zonas configuradas; la fuente no informa la duración. "
                   "No se determina si una emisión está en directo.",
              wraplength=1000).pack(anchor="w", pady=(4, 0))

    def show_details(_event=None):
        selection = listing.selection()
        if not selection:
            state["selected"] = None
            match_var.set("Selecciona un encuentro.")
            info_var.set("")
            origin_var.set("")
            streams.delete(0, "end")
            play_button.state(["disabled"])
            return
        try:
            event = state["rows"][int(selection[0])]
        except (ValueError, KeyError, IndexError):
            return
        state["selected"] = event
        match_var.set(event.get("match") or "(Sin nombre)")
        confidence = event.get("date_confidence")
        confidence_text = {
            "probable": "Fecha probable (inferida desde added)",
            "alta": "Fecha corroborada entre formatos",
            "declarada_por_proveedor": "Fecha declarada por el proveedor",
        }.get(confidence, "Fecha sin confirmar")
        info_var.set(
            f"{event.get('sport') or 'Deporte sin identificar'} · "
            f"{event.get('competition') or 'Competición sin identificar'} · "
            f"{event.get('country') or 'País no identificado'}\n"
            f"{event.get('local_date') or 'Sin fecha'} "
            f"{event.get('local_time') or '—'} "
            f"({event.get('display_timezone') or 'zona desconocida'})\n"
            f"{confidence_text}. "
            f"{'Zona horaria explícita del proveedor' if event.get('timezone_confidence') == 'explicita_proveedor' else 'Zona de origen: hipótesis configurable'}."
        )
        streams.delete(0, "end")
        for i, stream in enumerate(event.get("streams", []), 1):
            streams.insert("end", stream_label(stream, i))
        if event.get("streams"):
            streams.selection_set(0)
            play_button.state(["!disabled"])
        else:
            play_button.state(["disabled"])
        origin_var.set(
            ("Fuente: " + str(event.get("platform")) + "\n"
             if event.get("platform") else "") +
            "Nombres originales: " + " | ".join(
                dict.fromkeys(event.get("names_originales", [])))[:950] +
            ("\nAdvertencias: " + ", ".join(event["warnings"])
             if event.get("warnings") else "")
        )

    def refresh_view(*_unused):
        rows = filter_agenda(
            state["events"], day=day_var.get(), query=query_var.get(),
            country=country_var.get(), competition=competition_var.get(),
            sport=sport_var.get(),
            include_old=old_var.get())
        state["rows"] = rows
        listing.delete(*listing.get_children())
        for i, event in enumerate(rows):
            listing.insert("", "end", iid=str(i), values=(
                event.get("local_time") or "—", event.get("match") or "—",
                event.get("competition") or "—", len(event.get("streams", [])),
                event_observation(event)))
        show_details()
        status_var.set(f"{len(rows)} encuentros visibles · {len(state['events'])} en total.")

    def update_selectors():
        all_events = state["events"]
        days = available_days(all_events, include_old=old_var.get())
        day_box["values"] = days
        if day_var.get() not in days:
            # Always anchor today's date to the display zone, not the OS zone.
            display_tz = load_settings()["display_timezone"]
            today = datetime.now(ZoneInfo(display_tz)).date().isoformat()
            day_var.set(today if today in days else (next((d for d in days if d >= today),
                                                         days[-1] if days else "")))
        countries = sorted({e.get("country") or "Sin país" for e in all_events
                            if old_var.get() or not is_old_event(e)})
        competitions = sorted({e.get("competition") or "Sin competición" for e in all_events
                               if old_var.get() or not is_old_event(e)})
        country_box["values"] = ["Todos"] + countries
        competition_box["values"] = ["Todas"] + competitions
        sports = sorted({e.get("sport") or "Sin identificar" for e in all_events
                         if old_var.get() or not is_old_event(e)})
        sport_box["values"] = ["Todos"] + sports
        if country_var.get() not in country_box["values"]:
            country_var.set("Todos")
        if competition_var.get() not in competition_box["values"]:
            competition_var.set("Todas")
        if sport_var.get() not in sport_box["values"]:
            sport_var.set("Todos")
        refresh_view()

    def completed(payload):
        events, records_count, total, settings = payload
        state["loading"] = False
        refresh_button.state(["!disabled"])
        state["events"] = events
        timezone_var.set("Zona horaria: " + settings["display_timezone"])
        update_selectors()
        if total > records_count:
            status_var.set(f"AVISO: resultados truncados ({records_count}/{total}).")
        elif not events:
            status_var.set("No se encontraron eventos interpretables en esta categoría.")

    def load():
        if state["loading"]:
            return
        state["loading"] = True
        state["generation"] += 1
        token = state["generation"]
        refresh_button.state(["disabled"])
        status_var.set("Consultando y normalizando eventos Xtream…")
        def worker():
            try:
                settings = load_settings()
                records, total = fetch_records()
                valid = [r for r in records if isinstance(r, dict)
                         and str(r.get("stream_id", "")).isascii()
                         and str(r.get("stream_id", "")).isdecimal()
                         and isinstance(r.get("name"), str)]
                result = (build_agenda(valid, settings=settings), len(valid), total, settings)
                error = None
            except Exception:
                result, error = None, "No se pudieron cargar los eventos desde Xtream."
            def finish():
                if not window.winfo_exists() or token != state["generation"]:
                    return
                if error:
                    state["loading"] = False
                    refresh_button.state(["!disabled"])
                    status_var.set(error)
                else:
                    completed(result)
            try:
                master.after(0, finish)
            except RuntimeError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def play_selected(_event=None):
        event = state["selected"]
        if event is None:
            return
        selected = streams.curselection()
        if not selected:
            return
        item = event["streams"][selected[0]]
        stream_id = str(item.get("stream_id", ""))
        if not stream_id.isascii() or not stream_id.isdecimal():
            status_var.set("Identificador de emisión no válido.")
            return
        try:
            play_stream(event, stream_id)
            status_var.set("Emisión enviada al reproductor.")
        except Exception:
            status_var.set("No se pudo iniciar esta emisión.")

    refresh_button.configure(command=load)
    play_button.configure(command=play_selected)
    listing.bind("<<TreeviewSelect>>", show_details)
    listing.bind("<Double-1>", show_details)
    streams.bind("<Double-1>", play_selected)
    day_box.bind("<<ComboboxSelected>>", refresh_view)
    country_box.bind("<<ComboboxSelected>>", refresh_view)
    competition_box.bind("<<ComboboxSelected>>", refresh_view)
    sport_box.bind("<<ComboboxSelected>>", refresh_view)
    query_var.trace_add("write", refresh_view)
    old_var.trace_add("write", lambda *_: update_selectors())
    load()
    return window
