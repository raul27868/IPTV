#!/usr/bin/env python3
"""Explorador M3U y reproductor de vídeo IPTV para Ubuntu."""
from __future__ import annotations

import os
import json
import socket
import tempfile
import uuid
import codecs
import logging
import time
from logging.handlers import RotatingFileHandler
import re
import shutil
import subprocess
import threading
import tkinter as tk
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse, urlsplit
from cast_bridge import HLSBridge, BridgeStartError
from cast_monitor import assess_hls, format_age
from cast_recovery import CastRecoveryTracker
from vod_diagnostics import VODSessionReport, content_kind, cast_stream_type
from cast_diagnostics import playback_mode_label, cast_receiver_diagnosis
from catalog_sqlite import Catalog
from xtream_probe import probe, probe_catalog, save_report
from xtream_profiles import load_profiles, save_profile, profile_credentials, delete_profile, ProfileError
from xtream_browser import open_xtream_browser, mount_xtream_browser
from xtream_api_explorer import open_api_explorer
from events_schedule import (load_settings as load_event_settings,
                             save_settings as save_event_settings,
                             validate_settings as validate_event_settings,
                             DEFAULT_SETTINGS as DEFAULT_EVENT_SETTINGS,
                             SUGGESTED_TIMEZONES)

APP_VERSION = "16.0-beta"
USER_AGENT = "Mozilla/5.0 IPTV-Video-Explorer/12.0"
LOG_PATH = Path.home() / ".local" / "state" / "iptv-video" / "iptv.log"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("iptv-video")
logger.setLevel(logging.INFO)
logger.propagate = False
handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(handler)


def safe_error(exc, url=""):
    # The exception text may embed the request URL; suppress URL-like text and credentials.
    msg = str(exc)
    if url:
        msg = msg.replace(url, "[URL oculta]")
    msg = re.sub(r"https?://[^\s]+", "[URL oculta]", msg, flags=re.I)
    msg = re.sub(r"(?i)(password|username|token|auth|key)=([^&\s]+)", r"\1=[OCULTO]", msg)
    return msg[:600] or "Sin detalle"

MAX_PLAYLIST_BYTES = 512 * 1024 * 1024
DISPLAY_LIMIT = 3000  # Tk Treeview renders a bounded number of matches
ATTRIBUTE_RE = re.compile(r'([\w-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s,]+))')


@dataclass
class Channel:
    title: str
    url: str
    group: str = "Sin grupo"
    attributes: dict[str, str] = field(default_factory=dict)


def decode_playlist(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_m3u(raw: bytes | str) -> list[Channel]:
    text = decode_playlist(raw) if isinstance(raw, bytes) else raw
    channels: list[Channel] = []
    title: str | None = None
    attrs: dict[str, str] = {}
    group = "Sin grupo"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            info = line[len("#EXTINF:"):]
            # The descriptive name begins after the first comma outside quotes.
            in_quote: str | None = None
            split_at = -1
            for idx, ch in enumerate(info):
                if ch in ('"', "'"):
                    if in_quote is None:
                        in_quote = ch
                    elif in_quote == ch:
                        in_quote = None
                elif ch == "," and in_quote is None:
                    split_at = idx
                    break
            metadata = info if split_at < 0 else info[:split_at]
            display = "" if split_at < 0 else info[split_at + 1:].strip()
            attrs = {m.group(1).lower(): next((x for x in m.groups()[1:] if x is not None), "")
                     for m in ATTRIBUTE_RE.finditer(metadata)}
            title = display or attrs.get("tvg-name") or "Sin título"
            group = attrs.get("group-title") or "Sin grupo"
        elif line.startswith("#EXTGRP:"):
            group = line.partition(":")[2].strip() or group
        elif line.startswith("#"):
            continue
        elif urlparse(line).scheme.lower() in ("http", "https", "rtsp", "rtmp", "udp", "rtp", "mms"):
            channels.append(Channel(title or f"Emisión {len(channels)+1}", line, group, dict(attrs)))
            title, attrs, group = None, {}, "Sin grupo"
    return channels


def serialize_favorites(entries) -> str:
    """Serialize Channel objects or catalog favorites tuples as UTF-8 M3U.

    URLs remain unchanged so exported favorites can be re-imported and played.
    The returned M3U may contain private Xtream URLs; do not log its contents.
    """
    def clean(value):
        return str(value).replace("\\", "\\\\").replace('"', "'").replace("\n", " ").replace("\r", " ")

    lines = ["#EXTM3U"]
    for entry in entries:
        if isinstance(entry, Channel):
            title, url, group, attrs = (
                entry.title, entry.url, entry.group, entry.attributes)
        else:
            title, url, group, attrs = entry
        attributes = dict(attrs or {})
        attributes["group-title"] = group
        fields = " ".join(
            f'{key}="{clean(value)}"' for key, value in attributes.items()
        )
        lines.extend([f"#EXTINF:-1 {fields},{clean(title)}", str(url)])
    return "\n".join(lines) + "\n"


class StreamingM3UParser:
    """M3U incremental: produces entries as soon as each URL line arrives."""
    def __init__(self):
        self.pending: list[str] = []

    def feed_line(self, line: str) -> list[Channel]:
        line = line.strip()
        if not line:
            return []
        if line.startswith("#EXTINF:"):
            self.pending = [line]
        elif line.startswith("#EXTGRP:"):
            self.pending.append(line)
        elif not line.startswith("#"):
            candidate = parse_m3u("\n".join(self.pending + [line]))
            self.pending = []
            return candidate
        return []


class VideoIPTVApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"IPTV Vídeo · Explorador M3U · v{APP_VERSION}")
        root.minsize(760, 480)
        # Let Tk calculate the size requested by all controls before showing
        # the window. Keep it normal (not maximized) and within the desktop.
        root.withdraw()
        self.catalog = Catalog()
        self.channels: list[Channel] = []  # Compatibility; entries live in SQLite
        self.last_render = 0.0
        self.visible: list[int] = []
        self.player: subprocess.Popen | None = None
        self.mpv_socket: str | None = None
        self.playing_channel: Channel | None = None
        self.cast_devices = {}
        self.cast_device = None
        self.cast_browser = None
        self.cast_busy = False
        self.bridge = None
        self.cast_session = 0
        self.cast_mode = tk.StringVar(value="Directo (menos CPU)")
        self.cast_effective_var = tk.StringVar(value="Salida efectiva: Local (mpv)")
        self.cast_monitor_var = tk.StringVar(value="Monitor Cast: sin emisión")
        self.cast_last_item = None
        self.cast_last_device = None
        self.cast_last_keep_local = False
        self._cast_monitor_state = None
        self.cast_auto_recover_var = tk.BooleanVar(value=True)
        self.cast_recovery_tracker = None
        self.bridge_media_url = None
        self.vod_report = None
        self.vod_kind = "unknown"
        self.cast_request_number = 0
        self.cast_var = tk.StringVar(value="Local (mpv)")
        self.cast_also_local = tk.BooleanVar(value=False)
        self.request_number = 0
        self.loading = False
        self.received_bytes = 0
        self.last_diagnostic = "Sin eventos todavía."
        self.load_source = ""
        self.file_size = None
        self._filter_after = None
        self.url_var = tk.StringVar()
        self.direct_url_var = tk.StringVar()
        self.only_favorites = tk.BooleanVar(value=False)
        self.favorite_count_var = tk.StringVar(value="")
        self.search_var = tk.StringVar()
        self.group_var = tk.StringVar(value="Todos los grupos")
        self.media_var = tk.StringVar(value="Todos")
        self.source_var = tk.StringVar(value="Xtream Codes")
        self.xtream_profile_var = tk.StringVar(value="")
        self._xtream_connected_profile = None
        self.xtream_browser_view = None
        self.series_title = None
        self.series_season = None
        self.series_level = 0
        self.status_var = tk.StringVar(value="Introduce el enlace de la lista M3U o abre un archivo local.")
        self.playing_var = tk.StringVar(value="Sin reproducción")
        self._build()
        self.group_box["values"] = ["Todos los grupos"] + self.catalog.groups()
        self._refresh_favorite_count()
        self.render()
        self._fit_initial_window()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.xtream_profile_var.get():
            root.after(250, self._connect_xtream)
        root.after(650, self.discover_cast)

    def _fit_initial_window(self):
        """Fit the natural widget layout, constrained by the available screen."""
        root = self.root
        root.update_idletasks()
        # Include a little breathing room, leaving space for the Ubuntu panel,
        # window decorations and dock. Do not maximize the window.
        available_width = max(760, root.winfo_screenwidth() - 80)
        available_height = max(480, root.winfo_screenheight() - 110)
        width = min(max(1080, root.winfo_reqwidth() + 16), available_width)
        height = min(max(690, root.winfo_reqheight() + 16), available_height)
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2 - 20)
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.deiconify()

    def _build(self):
        shell = ttk.Frame(self.root, padding=12)
        shell.pack(fill="both", expand=True)
        source_bar = ttk.LabelFrame(shell, text="Fuente de contenido", padding=7)
        source_bar.pack(fill="x", pady=(0, 6))
        source_choice = ttk.Frame(source_bar)
        source_choice.pack(fill="x")
        for name in ("URL M3U", "Archivo M3U", "Xtream Codes"):
            ttk.Radiobutton(source_choice, text=name, variable=self.source_var, value=name,
                            command=self._change_source).pack(side="left", padx=(0, 18))
        self.url_controls = ttk.Frame(source_bar)
        self.file_controls = ttk.Frame(source_bar)
        self.xtream_controls = ttk.Frame(source_bar)
        ttk.Label(self.url_controls, text="URL:").pack(side="left")
        entry = ttk.Entry(self.url_controls, textvariable=self.url_var)
        entry.pack(side="left", fill="x", expand=True, padx=6)
        entry.bind("<Return>", lambda _: self.load_remote())
        ttk.Button(self.url_controls, text="Cargar URL", command=self.load_remote).pack(side="left")
        ttk.Button(self.url_controls, text="Cancelar", command=self.cancel_load).pack(side="left", padx=5)
        ttk.Label(self.file_controls, text="Importar una lista .m3u/.m3u8:").pack(side="left")
        ttk.Button(self.file_controls, text="Abrir archivo…", command=self.load_local).pack(side="left", padx=8)
        ttk.Label(self.file_controls, text="El catálogo actual se conserva al cambiar de pestaña.").pack(side="left")
        ttk.Label(self.xtream_controls, text="Perfil:").pack(side="left")
        self.xtream_profiles_box = ttk.Combobox(
            self.xtream_controls, textvariable=self.xtream_profile_var, state="readonly", width=30)
        self.xtream_profiles_box.pack(side="left", padx=(6, 8))
        ttk.Button(self.xtream_controls, text="Conectar", command=self._connect_xtream).pack(side="left")
        ttk.Button(self.xtream_controls, text="Gestionar perfiles…",
                   command=self.show_xtream_probe).pack(side="left", padx=8)
        ttk.Button(self.xtream_controls, text="Actualizar perfiles",
                   command=self._refresh_xtream_profiles).pack(side="left")
        ttk.Button(self.xtream_controls, text="Explorar API",
                   command=self._explore_xtream_api).pack(side="left", padx=(8, 0))
        ttk.Button(self.xtream_controls, text="Zonas horarias…",
                   command=self.show_event_timezone_settings).pack(side="left", padx=(8, 0))
        self._refresh_xtream_profiles()
        self.m3u_panel = ttk.Frame(shell)
        self.m3u_panel.pack(fill="both", expand=True)
        self.xtream_host = ttk.Frame(shell)

        direct = ttk.LabelFrame(self.m3u_panel, text="Reproducir enlace directo (sin cargar lista)", padding=7)
        direct.pack(fill="x", pady=(0, 5))
        direct_row = ttk.Frame(direct)
        direct_row.pack(fill="x")
        direct_entry = ttk.Entry(direct_row, textvariable=self.direct_url_var)
        direct_entry.pack(side="left", fill="x", expand=True)
        direct_entry.bind("<Return>", lambda _: self.play_direct_url())
        ttk.Button(direct_row, text="▶ Reproducir URL", command=self.play_direct_url).pack(side="left", padx=(8, 0))

        filters = ttk.Frame(self.m3u_panel)
        filters.pack(fill="x", pady=(8, 8))
        ttk.Label(filters, text="Categoría:").pack(side="left")
        self.media_box = ttk.Combobox(filters, textvariable=self.media_var, state="readonly", width=15,
                       values=["Todos", "TV", "Películas", "Series", "Eventos", "Sin clasificar"])
        self.media_box.pack(side="left", padx=(5, 12))
        self.media_box.bind("<<ComboboxSelected>>", self.change_media)
        ttk.Label(filters, text="Buscar:").pack(side="left")
        ttk.Entry(filters, textvariable=self.search_var, width=38).pack(side="left", padx=(6, 16), fill="x", expand=True)
        ttk.Label(filters, text="Grupo:").pack(side="left")
        self.group_box = ttk.Combobox(filters, textvariable=self.group_var, state="readonly", width=25)
        self.group_box.pack(side="left", padx=(6, 0))
        self.group_box["values"] = ["Todos los grupos"]
        self.group_box.bind("<<ComboboxSelected>>", lambda _: self.render())
        self.search_var.trace_add("write", lambda *_: self.schedule_render())

        series_bar = ttk.Frame(self.m3u_panel)
        series_bar.pack(fill="x", pady=(0, 3))
        ttk.Button(series_bar, text="← Volver", command=self.series_back).pack(side="left")
        self.breadcrumb_var = tk.StringVar(value="")
        ttk.Label(series_bar, textvariable=self.breadcrumb_var).pack(side="left", padx=12)

        favorite_bar = ttk.Frame(self.m3u_panel)
        favorite_bar.pack(fill="x", pady=(2, 2))
        ttk.Button(favorite_bar, text="★ Añadir / Quitar favorito", command=self.toggle_favorite).pack(side="left")
        ttk.Checkbutton(favorite_bar, text="Solo favoritos", variable=self.only_favorites,
                        command=self.render).pack(side="left", padx=8)
        ttk.Button(favorite_bar, text="Exportar favoritos M3U…",
                   command=self.export_favorites).pack(side="left", padx=(12, 0))
        ttk.Button(favorite_bar, text="Importar favoritos M3U…",
                   command=self.import_favorites).pack(side="left", padx=(7, 0))
        ttk.Label(favorite_bar, textvariable=self.favorite_count_var).pack(side="right")

        table_frame = ttk.Frame(self.m3u_panel)
        table_frame.pack(fill="both", expand=True)
        self.table = ttk.Treeview(table_frame, columns=("star", "title", "group", "id"), show="headings", selectmode="browse")
        self.table.heading("star", text="★")
        self.table.column("star", width=35, minwidth=35, stretch=False)
        self.table.heading("title", text="Canal / evento")
        self.table.heading("group", text="Grupo")
        self.table.heading("id", text="tvg-id")
        self.table.column("title", width=540, minwidth=200)
        self.table.column("group", width=160, minwidth=90)
        self.table.column("id", width=150, minwidth=80)
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.table.bind("<<TreeviewSelect>>", lambda _: self.show_details())
        self.table.bind("<Double-1>", lambda _: self.open_or_play())

        details_frame = ttk.LabelFrame(self.m3u_panel, text="Información del elemento seleccionado", padding=7)
        details_frame.pack(fill="x", pady=(10, 6))
        self.details = tk.Text(details_frame, height=7, wrap="word", state="disabled")
        self.details.pack(fill="x")
        ttk.Button(details_frame, text="Copiar enlace de emisión", command=self.copy_selected_url).pack(anchor="e", pady=(3, 0))

        self.playback_actions = ttk.Frame(shell)
        actions = self.playback_actions
        actions.pack(fill="x", pady=(2, 6))
        ttk.Button(actions, text="▶ Ver vídeo", command=self.play_selected).pack(side="left")
        ttk.Button(actions, text="■ Detener", command=self.stop).pack(side="left", padx=7)
        ttk.Label(actions, text="Procesador:").pack(side="left", padx=(14, 4))
        self.cast_box = ttk.Combobox(actions, textvariable=self.cast_var, state="readonly", width=24)
        self.cast_box["values"] = ["Local (mpv)"]
        self.cast_box.pack(side="left")
        ttk.Checkbutton(actions, text="+ Local (mpv)", variable=self.cast_also_local).pack(
            side="left", padx=(5, 0))
        ttk.Button(actions, text="Buscar dispositivos", command=self.discover_cast).pack(side="left", padx=(6, 0))
        ttk.Label(actions, text="Modo:").pack(side="left", padx=(10, 3))
        ttk.Combobox(actions, textvariable=self.cast_mode, state="readonly", width=29,
                     values=["Directo (menos CPU)", "Compatible (FFmpeg/HLS)",
                             "Compatible (HLS estable)", "Compatible (Vídeo ligero 480p)"]).pack(side="left")
        ttk.Label(actions, textvariable=self.playing_var).pack(side="left", padx=16)
        ttk.Label(shell, textvariable=self.cast_effective_var, foreground="#4A647A").pack(
            fill="x", pady=(0, 2))
        monitor_row = ttk.Frame(shell)
        monitor_row.pack(fill="x", pady=(0, 3))
        ttk.Label(monitor_row, textvariable=self.cast_monitor_var, foreground="#4A647A").pack(
            side="left", fill="x", expand=True)
        ttk.Button(monitor_row, text="Reconectar Cast", command=self.reconnect_cast).pack(side="right")
        ttk.Checkbutton(monitor_row, text="Auto-recuperar", variable=self.cast_auto_recover_var).pack(
            side="right", padx=(8, 8))
        ttk.Button(monitor_row, text="Exportar diagnóstico VOD…",
                   command=self.export_vod_diagnostics).pack(side="right", padx=(8, 8))
        footer = ttk.Frame(shell)
        footer.pack(fill="x", pady=(4, 0))
        ttk.Label(footer, textvariable=self.status_var, anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Label(footer, text=f"IPTV Vídeo  v{APP_VERSION}", foreground="#777777").pack(side="right", padx=(12, 0))
        self._change_source()

    def _refresh_xtream_profiles(self):
        profiles = sorted(load_profiles())
        self.xtream_profiles_box["values"] = profiles
        if self.xtream_profile_var.get() not in profiles:
            self.xtream_profile_var.set(profiles[0] if profiles else "")

    def _change_source(self):
        """Switch the content surface without resetting M3U catalog or playback."""
        source = self.source_var.get()
        for controls in (self.url_controls, self.file_controls, self.xtream_controls):
            controls.pack_forget()
        if source == "URL M3U":
            self.url_controls.pack(fill="x", pady=(7, 0))
        elif source == "Archivo M3U":
            self.file_controls.pack(fill="x", pady=(7, 0))
        else:
            self._refresh_xtream_profiles()
            self.xtream_controls.pack(fill="x", pady=(7, 0))
        if source == "Xtream Codes":
            self.m3u_panel.pack_forget()
            self.xtream_host.pack(fill="both", expand=True, before=self.playback_actions)
            if not self.xtream_host.winfo_children():
                ttk.Label(self.xtream_host,
                          text="Selecciona un perfil Xtream y pulsa Conectar para explorar el catálogo.",
                          anchor="center").pack(fill="both", expand=True)
        else:
            self.xtream_host.pack_forget()
            self.m3u_panel.pack(fill="both", expand=True, before=self.playback_actions)

    def show_event_timezone_settings(self):
        """Set output and provider-name timezones for future event schedules."""
        win = tk.Toplevel(self.root)
        win.title("Configuración de horarios de eventos")
        win.geometry("620x310")
        win.minsize(520, 285)
        win.transient(self.root)
        win.grab_set()
        content = ttk.Frame(win, padding=16)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="Zonas horarias de los eventos Xtream",
                  font=("", 11, "bold")).pack(anchor="w", pady=(0, 7))
        ttk.Label(content,
                  text="Las zonas de origen se deducen provisionalmente de coincidencias "
                       "entre los lotes. Se pueden modificar; no se altera la hora original.",
                  wraplength=565).pack(anchor="w", pady=(0, 12))
        settings = load_event_settings()
        options = sorted(set(SUGGESTED_TIMEZONES) | set(settings.values()))
        fields = (
            ("display_timezone", "Mostrar eventos en:"),
            ("dated_source_timezone", "Origen: nombres con fecha completa:"),
            ("compact_source_timezone", "Origen: nombres solo con HH:MM:"),
        )
        variables = {}
        for key, label in fields:
            line = ttk.Frame(content)
            line.pack(fill="x", pady=4)
            ttk.Label(line, text=label, width=35).pack(side="left")
            variable = tk.StringVar(value=settings[key])
            ttk.Combobox(line, textvariable=variable, values=options,
                         state="normal", width=31).pack(side="left", fill="x", expand=True)
            variables[key] = variable
        ttk.Label(content,
                  text="La fecha deducida desde 'added' se marcará como probable; "
                       "solo un cruce corroborado permite alta confianza.",
                  foreground="#666666", wraplength=565).pack(anchor="w", pady=(8, 4))
        actions = ttk.Frame(content)
        actions.pack(side="bottom", fill="x", pady=(12, 0))

        def save():
            try:
                values = validate_event_settings(
                    {key: var.get().strip() for key, var in variables.items()})
                save_event_settings(values)
            except (ValueError, OSError) as exc:
                messagebox.showerror("Zona horaria", "No se pudo guardar: " + str(exc),
                                     parent=win)
                return
            self.status_var.set("Configuración horaria de eventos guardada.")
            win.destroy()

        ttk.Button(actions, text="Cancelar", command=win.destroy).pack(side="right")
        ttk.Button(actions, text="Guardar horarios", command=save).pack(
            side="right", padx=(0, 8))
        ttk.Button(actions, text="Valores iniciales",
                   command=lambda: [variables[key].set(value)
                                   for key, value in DEFAULT_EVENT_SETTINGS.items()]).pack(
            side="left")

    def _explore_xtream_api(self):
        name = self.xtream_profile_var.get()
        if not name:
            messagebox.showinfo("Explorar API", "Selecciona un perfil Xtream guardado.")
            return
        open_api_explorer(self.root, name)

    def _connect_xtream(self):
        name = self.xtream_profile_var.get()
        if not name:
            messagebox.showinfo("Xtream Codes", "Crea primero un perfil en Gestionar perfiles.")
            return
        try:
            server, username, password = profile_credentials(name)
        except ProfileError as exc:
            messagebox.showerror("Xtream Codes", str(exc))
            return
        for widget in self.xtream_host.winfo_children():
            widget.destroy()
        try:
            self.xtream_browser_view = mount_xtream_browser(self.xtream_host, self, Channel, server, username, password)
        except Exception:
            ttk.Label(self.xtream_host,text="No se pudo abrir el catálogo Xtream.").pack()
            return
        self._xtream_connected_profile = name
        self.status_var.set(f"Catálogo Xtream: perfil {name}")

    def change_media(self, _event=None):
        self.series_level = 0
        self.series_title = None
        self.series_season = None
        self.group_var.set("Todos los grupos")
        self.render()

    def series_back(self):
        if self.media_var.get() != "Series" or self.series_level == 0:
            return
        self.series_level -= 1
        if self.series_level == 0:
            self.series_title = None
            self.series_season = None
        elif self.series_level == 1:
            self.series_season = None
        self.render()

    def open_or_play(self):
        selected = self.table.selection()
        if not selected:
            return
        ident = selected[0]
        if self.media_var.get() == "Series" and ident.startswith("series:"):
            self.series_title = self._series_map.get(ident)
            self.series_level = 1
            self.render()
        elif self.media_var.get() == "Series" and ident.startswith("season:"):
            self.series_season = self._season_map.get(ident)
            self.series_level = 2
            self.render()
        else:
            self.play_selected()

    def selected_channel(self) -> Channel | None:
        selected = self.table.selection()
        if not selected:
            return None
        try:
            record = self.catalog.get(int(selected[0]))
            return Channel(record[0], record[1], record[2], record[3]) if record else None
        except (ValueError, TypeError):
            return None

    def copy_selected_url(self):
        item = self.selected_channel()
        if item is not None:
            self.root.clipboard_clear()
            self.root.clipboard_append(item.url)
            self.status_var.set("Enlace copiado al portapapeles (puede contener credenciales).")

    def show_details(self):
        item = self.selected_channel()
        if item is None:
            s = ""
        else:
            # The user explicitly wants the stream link visible. Never send it to logs.
            # Be aware that the link may contain IPTV credentials.
            parsed = urlparse(item.url)
            host = parsed.hostname or "Desconocido"
            lines = [f"Título: {item.title}", f"Grupo: {item.group}",
                     f"Servidor: {host}", f"Protocolo: {parsed.scheme}",
                     f"Enlace de emisión: {item.url}"]
            lines += [f"{key}: {value}" for key, value in item.attributes.items() if key not in ("group-title",)]
            s = ("★ Favorito: sí\n" if item.url in self.catalog.favorite_urls() else "☆ Favorito: no\n") + "\n".join(lines)
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", s)
        self.details.configure(state="disabled")

    def schedule_render(self):
        if self._filter_after is not None:
            self.root.after_cancel(self._filter_after)
        self._filter_after = self.root.after(250, self.render)

    def render(self):
        self._filter_after = None
        query = self.search_var.get().strip()
        group = self.group_var.get()
        category = {"TV": "tv", "Películas": "movie", "Series": "series",
                    "Eventos": "event", "Sin clasificar": "unknown"}.get(self.media_var.get())
        if category == "series":
            self.render_series(query)
            return
        try:
            total, rows = self.catalog.search(query, group, limit=DISPLAY_LIMIT,
                                              favorites_only=self.only_favorites.get(), media_type=category)
        except Exception as exc:
            logger.warning("Error de búsqueda en catálogo: %s", type(exc).__name__)
            self.status_var.set("Error de búsqueda: consulta no válida")
            return
        self.breadcrumb_var.set("Categoría: " + self.media_var.get())
        self.visible = [row[0] for row in rows]
        self.match_count = total
        self.table.delete(*self.table.get_children())
        fav_urls = self.catalog.favorite_urls()
        for ident, title, group_name, url, tvg_id in rows:
            self.table.insert("", "end", iid=str(ident), values=("★" if url in fav_urls else "", title, group_name, tvg_id or ""))
        self.last_render = time.monotonic()
        self._update_status()
        self.show_details()

    def render_series(self, query):
        """Show series → seasons → episodes; channel IDs remain playable."""
        self._series_map = {}
        self._season_map = {}
        self.table.delete(*self.table.get_children())
        favorites = self.catalog.favorite_urls()
        try:
            if self.series_level == 0:
                items = self.catalog.series_titles(query, limit=DISPLAY_LIMIT)
                for pos, (name, count) in enumerate(items):
                    ident = f"series:{pos}"
                    self._series_map[ident] = name
                    self.table.insert("", "end", iid=ident,
                                      values=("", f"▸ {name}", f"{count} entradas", ""))
                self.match_count = len(items)
                self.visible = []
                self.breadcrumb_var.set("Series → selecciona una serie (doble clic)")
            elif self.series_level == 1:
                seasons = self.catalog.series_seasons(self.series_title)
                for pos, (season, count) in enumerate(seasons):
                    ident = f"season:{pos}"
                    self._season_map[ident] = season
                    label = f"Temporada {season}" if season is not None else "Sin temporada identificada"
                    self.table.insert("", "end", iid=ident,
                                      values=("", f"▸ {label}", f"{count} episodios", ""))
                self.match_count = len(seasons)
                self.visible = []
                self.breadcrumb_var.set(f"Series → {self.series_title} → selecciona temporada")
            else:
                rows = self.catalog.series_episodes(self.series_title, self.series_season,
                                                    limit=DISPLAY_LIMIT)
                if query:
                    rows = [row for row in rows if query.casefold() in row[1].casefold()]
                if self.only_favorites.get():
                    rows = [row for row in rows if row[3] in favorites]
                for ident, title, group, url, tvg_id in rows:
                    self.table.insert("", "end", iid=str(ident),
                                      values=("★" if url in favorites else "", title, group, tvg_id or ""))
                self.visible = [row[0] for row in rows]
                self.match_count = len(rows)
                label = self.series_season if self.series_season is not None else "Sin identificar"
                self.breadcrumb_var.set(f"Series → {self.series_title} → Temporada {label}")
        except Exception:
            logger.exception("Error navegando por series")
            self.status_var.set("Error al navegar por series")
            return
        self.last_render = time.monotonic()
        self._update_status()
        self.show_details()

    def _refresh_favorite_count(self):
        self.favorite_count_var.set(f"★ Favoritos: {self.catalog.favorite_count()}")

    def toggle_favorite(self):
        item = self.selected_channel()
        if item is None:
            messagebox.showinfo("Favoritos", "Selecciona primero un canal.")
            return
        self.catalog.toggle_favorite(item)
        self._refresh_favorite_count()
        self.render()

    def export_favorites(self):
        entries = self.catalog.favorites()
        if not entries:
            messagebox.showinfo("Favoritos", "No hay favoritos para exportar.")
            return
        path = filedialog.asksaveasfilename(
            title="Guardar favoritos M3U", defaultextension=".m3u",
            initialfile="favoritos.m3u", filetypes=[("Listas M3U", "*.m3u"), ("Todos", "*")])
        if not path:
            return
        try:
            Path(path).write_text(serialize_favorites(entries), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Exportar favoritos", safe_error(exc))
            return
        self.status_var.set(f"Exportados {len(entries)} favoritos (el archivo puede contener credenciales).")

    def import_favorites(self):
        path = filedialog.askopenfilename(
            title="Importar favoritos M3U",
            filetypes=[("Listas M3U", "*.m3u *.m3u8 *.ts *.txt"), ("Todos", "*")])
        if not path:
            return
        try:
            if Path(path).stat().st_size > MAX_PLAYLIST_BYTES:
                raise ValueError("La lista supera el límite permitido.")
            entries = parse_m3u(Path(path).read_bytes())
            self.catalog.add_favorites(entries)
            self.catalog.add_missing_favorites_to_channels(entries)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Importar favoritos", safe_error(exc))
            return
        self.group_box["values"] = ["Todos los grupos"] + self.catalog.groups()
        self.only_favorites.set(True)
        self._refresh_favorite_count()
        self.render()
        self.status_var.set(f"Importados {len(entries)} favoritos.")

    def _update_status(self):
        suffix = " · leyendo…" if self.loading else ""
        count = getattr(self, "match_count", 0)
        shown = len(self.visible)
        extra = f" · mostrando {shown} de {count} coincidencias" if count > shown else ""
        progress = f" / {self.file_size / 1048576:.1f} MB ({100*self.received_bytes/self.file_size:.0f}%)" if self.file_size else ""
        self.status_var.set(f"{count} coincidencias · {self.catalog.count()} canales · "
                            f"{self.received_bytes / 1048576:.2f} MB{progress}{suffix}{extra}")

    def _append_batch(self, items: list[Channel], byte_count: int, request_id: int):
        if request_id != self.request_number:
            return
        try:
            self.catalog.add(items)
        except Exception as exc:
            logger.exception("Error guardando bloque de canales en SQLite")
            self._stream_error(request_id, f"Escritura SQLite: {type(exc).__name__}: {exc}")
            return
        self.received_bytes = byte_count
        # No recorrer la colección completa ni redibujar 3000 filas por cada bloque.
        if time.monotonic() - self.last_render >= 0.75:
            self.render()
        else:
            self._update_status()

    def _finish_load(self, request_id: int):
        if request_id != self.request_number:
            return
        self.loading = False
        self.group_box["values"] = ["Todos los grupos"] + self.catalog.groups()
        self.render()
        n = self.catalog.count()
        if not n:
            self._load_error("Lista vacía", "No se encontraron entradas M3U en los datos recibidos.")
        else:
            logger.info("Descarga finalizada: canales=%d bytes=%d", n, self.received_bytes)

    def cancel_load(self):
        if self.loading:
            self.request_number += 1
            self.loading = False
            self._update_status()
            logger.info("Carga cancelada por el usuario. Canales conservados: %d", self.catalog.count())

    def set_channels(self, items: list[Channel], source: str):
        self.catalog.reset()
        self.catalog.add(items)
        self.group_box["values"] = ["Todos los grupos"] + self.catalog.groups()
        self.group_var.set("Todos los grupos")
        self.search_var.set("")
        self.render()
        if not items:
            messagebox.showwarning("Lista vacía", "No se encontraron entradas compatibles en la lista.")
        else:
            self.status_var.set(f"Cargadas {len(items)} entradas desde {source}")

    def _begin_load(self, source, total_size=None):
        # A new load invalidates any pending worker updates, but does not stop playback.
        self.request_number += 1
        request_id = self.request_number
        self.catalog.reset()
        self.channels = []
        self.visible = []
        self.received_bytes = 0
        self.file_size = total_size
        self.load_source = source
        self.loading = True
        self.table.delete(*self.table.get_children())
        self.group_var.set("Todos los grupos")
        self.group_box["values"] = ["Todos los grupos"]
        self.search_var.set("")
        self.match_count = 0
        self._update_status()
        return request_id

    def load_local(self):
        path = filedialog.askopenfilename(
            title="Seleccionar lista M3U",
            filetypes=[("Listas M3U / ejemplo TS", "*.m3u *.m3u8 *.ts *.txt"), ("Todos", "*")])
        if not path:
            return
        try:
            size = Path(path).stat().st_size
            if size > MAX_PLAYLIST_BYTES:
                raise ValueError(f"El archivo supera el límite de {MAX_PLAYLIST_BYTES // 1048576} MB")
        except (OSError, ValueError) as exc:
            self._load_error("Archivo local", safe_error(exc))
            return
        request_id = self._begin_load(Path(path).name, size)
        logger.info("Lectura local incremental iniciada: tamaño=%d bytes", size)

        def work():
            stage, total, parsed_count = "Lectura local", 0, 0
            start_time = time.monotonic()
            try:
                decoder = codecs.getincrementaldecoder("utf-8-sig")("replace")
                parser = StreamingM3UParser()
                remainder = ""
                batch = []
                last_update = time.monotonic()
                with open(path, "rb") as infile:
                    while True:
                        if request_id != self.request_number:
                            return
                        chunk = infile.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        remainder += decoder.decode(chunk)
                        lines = remainder.split("\n")
                        remainder = lines.pop()
                        for line in lines:
                            found = parser.feed_line(line.rstrip("\r"))
                            batch.extend(found)
                            parsed_count += len(found)
                        now = time.monotonic()
                        if len(batch) >= 250 or now - last_update >= 0.25:
                            payload, batch = batch, []
                            self.root.after(0, lambda b=payload, n=total: self._append_batch(b, n, request_id))
                            last_update = now
                remainder += decoder.decode(b"", final=True)
                for line in remainder.splitlines():
                    found = parser.feed_line(line)
                    batch.extend(found)
                    parsed_count += len(found)
                self.root.after(0, lambda b=batch, n=total: self._append_batch(b, n, request_id))
                self.root.after(0, lambda: self._finish_load(request_id))
                logger.info("Lectura local finalizada: bytes=%d canales=%d duración=%.1fs", total, parsed_count, time.monotonic()-start_time)
            except Exception as exc:
                diagnostic = (f"Etapa: {stage}\nError: {type(exc).__name__}\n"
                              f"Motivo: {safe_error(exc)}\nBytes leídos: {total}\n"
                              f"Canales detectados: {parsed_count}")
                logger.error("Lectura local fallida: %s", diagnostic.replace("\n", " | "))
                try:
                    self.root.after(0, lambda: self._stream_error(request_id, diagnostic))
                except RuntimeError:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def show_xtream_probe(self):
        """Probe Xtream categories without changing the current M3U catalog."""
        win = tk.Toplevel(self.root)
        win.title("Xtream Codes · prueba de compatibilidad")
        win.geometry("680x525")
        win.transient(self.root)
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        server = tk.StringVar()
        username = tk.StringVar()
        password = tk.StringVar()
        status = tk.StringVar(value="Puedes probar sin guardar o usar perfiles protegidos por el llavero.")
        profile_name = tk.StringVar()
        ttk.Label(frame,text="Perfil guardado:").pack(anchor="w")
        profiles = ttk.Combobox(frame,textvariable=profile_name,state="normal",values=sorted(load_profiles()),width=42)
        profiles.pack(fill="x")
        def choose_profile(_event=None):
            try:
                address,user,secret = profile_credentials(profile_name.get())
                server.set(address)
                username.set(user)
                password.set(secret)
                status.set("Perfil cargado desde el almacén seguro.")
            except ProfileError as exc:
                status.set(str(exc))
        profiles.bind("<<ComboboxSelected>>",choose_profile)
        def refresh_profiles():
            profiles["values"] = sorted(load_profiles())
        def save_current():
            name = profile_name.get().strip()
            if not name:
                status.set("Escribe primero el nombre del perfil en el selector.")
                return
            try:
                save_profile(name,server.get(),username.get(),password.get())
                refresh_profiles()
                self._refresh_xtream_profiles()
                self.xtream_profile_var.set(name)
                status.set("Perfil guardado; contraseña en el llavero de Ubuntu.")
            except (ProfileError,ValueError) as exc:
                status.set(str(exc))
        def remove_current():
            name=profile_name.get()
            if not name:
                return
            if not messagebox.askyesno("Eliminar perfil",f"¿Eliminar el perfil {name}?",parent=win):
                return
            try:
                delete_profile(name)
                profile_name.set("")
                refresh_profiles()
                self._refresh_xtream_profiles()
                status.set("Perfil eliminado.")
            except ProfileError as exc:
                status.set(str(exc))
        profile_actions=ttk.Frame(frame)
        profile_actions.pack(fill="x",pady=(4,6))
        ttk.Button(profile_actions,text="Guardar perfil",command=save_current).pack(side="left")
        ttk.Button(profile_actions,text="Eliminar perfil",command=remove_current).pack(side="left",padx=8)
        for label, var, secret in (("Servidor (URL y puerto)",server,False),
                                   ("Usuario",username,False),
                                   ("Contraseña",password,True)):
            ttk.Label(frame,text=label).pack(anchor="w",pady=(5,0))
            ttk.Entry(frame,textvariable=var,show="*" if secret else "").pack(fill="x")
        ttk.Label(frame,textvariable=status,wraplength=570).pack(anchor="w",pady=9)
        output = tk.Text(frame,height=8,wrap="word",state="disabled")
        output.pack(fill="both",expand=True)
        controls = ttk.Frame(frame)
        controls.pack(fill="x",pady=(8,0))
        result = {"data":None}

        def display(payload):
            if not win.winfo_exists():
                return
            result["data"] = payload
            output.configure(state="normal")
            output.delete("1.0","end")
            output.insert("1.0",json.dumps(payload,indent=2,ensure_ascii=False))
            output.configure(state="disabled")
            start.configure(state="normal")
            status.set("Prueba terminada. Puedes guardar el informe JSON sin credenciales.")

        def run(catalog=False):
            if not server.get().strip() or not username.get().strip() or not password.get():
                status.set("Completa servidor, usuario y contraseña.")
                return
            address, user, secret = server.get(), username.get(), password.get()
            start.configure(state="disabled")
            status.set("Consultando API de Xtream Codes…")
            def worker():
                try:
                    payload = (probe_catalog if catalog else probe)(address,user,secret)
                except Exception:
                    # Never display/log exception objects: some contain URLs with secrets.
                    payload = {"format":"iptv-xtream-probe-v1",
                               "errors":["No fue posible completar el diagnóstico."]}
                self.root.after(0,lambda:display(payload))
            threading.Thread(target=worker,daemon=True).start()

        def export():
            if result["data"] is None:
                return
            path = filedialog.asksaveasfilename(parent=win,title="Guardar diagnóstico Xtream",
                defaultextension=".json",initialfile="xtream-diagnostico.json",
                filetypes=[("JSON","*.json")])
            if path:
                try:
                    save_report(result["data"],path)
                    status.set("Informe JSON guardado. No contiene usuario ni contraseña.")
                except OSError:
                    status.set("No se pudo guardar el informe.")

        def explore():
            if not server.get().strip() or not username.get().strip() or not password.get():
                status.set("Selecciona un perfil o completa los datos de conexión.")
                return
            try:
                open_xtream_browser(self.root,self,Channel,server.get(),username.get(),password.get())
            except Exception:
                status.set("No se pudo abrir el explorador Xtream.")
        start = ttk.Button(controls,text="Comprobar conexión",command=run)
        start.pack(side="left")
        ttk.Button(controls,text="Analizar catálogo",command=lambda:run(True)).pack(side="left",padx=6)
        ttk.Button(controls,text="Explorar Xtream",command=explore).pack(side="left",padx=6)
        ttk.Button(controls,text="Exportar informe seguro…",command=export).pack(side="left",padx=8)
        ttk.Label(frame,text="Se consulta player_api.php (lectura); no se modifica el catálogo actual.",
                  foreground="#666666").pack(anchor="w",pady=(6,0))

    def show_diagnostic(self):
        win = tk.Toplevel(self.root)
        win.title("Diagnóstico de carga")
        win.geometry("780x400")
        outer = ttk.Frame(win, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=f"Archivo de registro: {LOG_PATH}").pack(anchor="w")
        txt = tk.Text(outer, wrap="word")
        txt.pack(fill="both", expand=True, pady=8)
        try:
            txt.insert("1.0", LOG_PATH.read_text(encoding="utf-8")[-15000:])
        except OSError:
            txt.insert("1.0", self.last_diagnostic)
        txt.configure(state="disabled")
        ttk.Button(outer, text="Cerrar", command=win.destroy).pack(anchor="e")

    def load_remote(self):
        url = self.url_var.get().strip()
        try:
            parsed = urlsplit(url)
            if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
                raise ValueError("Falta el protocolo HTTP(S) o un servidor válido")
            port = parsed.port
        except ValueError as exc:
            self._load_error("Validación de URL", safe_error(exc, url))
            return
        request_id = self._begin_load("URL")
        host = parsed.hostname or "desconocido"
        logger.info("Descarga incremental solicitada: servidor=%s puerto=%s protocolo=%s", host, port or "predeterminado", parsed.scheme)

        def work():
            started = time.monotonic()
            stage = "Solicitud HTTP"
            total = 0
            parsed_count = 0
            batch = []
            last_update = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
                with urllib.request.urlopen(req, timeout=30) as response:
                    try:
                        length = int(response.headers.get("Content-Length", ""))
                        if length > 0:
                            self.root.after(0, lambda n=length: self._set_remote_size(request_id, n))
                    except (ValueError, TypeError):
                        pass
                    stage = "Recepción incremental"
                    ctype = response.headers.get("Content-Type", "desconocido")
                    logger.info("Respuesta HTTP %s tipo=%s", response.status, ctype)
                    decoder = codecs.getincrementaldecoder("utf-8-sig")("replace")
                    parser = StreamingM3UParser()
                    remainder = ""
                    while True:
                        if request_id != self.request_number:
                            return
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_PLAYLIST_BYTES:
                            raise ValueError("La lista supera el límite de 200 MB")
                        remainder += decoder.decode(chunk)
                        lines = remainder.split("\n")
                        remainder = lines.pop()
                        for line in lines:
                            found = parser.feed_line(line.rstrip("\r"))
                            batch.extend(found)
                            parsed_count += len(found)
                        now = time.monotonic()
                        if len(batch) >= 100 or now - last_update >= 0.25:
                            payload = batch
                            batch = []
                            self.root.after(0, lambda b=payload, n=total: self._append_batch(b, n, request_id))
                            last_update = now
                    remainder += decoder.decode(b"", final=True)
                    for line in remainder.splitlines():
                        found = parser.feed_line(line)
                        batch.extend(found)
                        parsed_count += len(found)
                    self.root.after(0, lambda b=batch, n=total: self._append_batch(b, n, request_id))
                    self.root.after(0, lambda: self._finish_load(request_id))
                    logger.info("Recibidos %d bytes y %d canales en %.1fs", total, parsed_count, time.monotonic()-started)
            except Exception as exc:
                detail = safe_error(exc, url)
                if isinstance(exc, urllib.error.HTTPError):
                    detail = f"HTTP {exc.code}: {safe_error(Exception(str(exc.reason)), url)}"
                diagnostic = (f"Etapa: {stage}\nError: {type(exc).__name__}\n"
                              f"Motivo: {detail}\nServidor: {host}\n"
                              f"Datos recibidos: {total} bytes\nCanales analizados: {parsed_count}\n"
                              f"Duración: {time.monotonic()-started:.1f}s")
                logger.error("Carga fallida: %s", diagnostic.replace("\n", " | "))
                try:
                    self.root.after(0, lambda: self._stream_error(request_id, diagnostic))
                except RuntimeError:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _set_remote_size(self, request_id, size):
        if request_id == self.request_number:
            self.file_size = size
            self._update_status()

    def _stream_error(self, request_id, diagnostic):
        if request_id == self.request_number:
            self.loading = False
            self._load_error("Descarga parcial", diagnostic)

    def _load_error(self, kind: str, diagnostic: str):
        self.last_diagnostic = diagnostic
        self.status_var.set(f"Error de carga: {kind}")
        logger.error("Diagnóstico: %s", diagnostic.replace("\n", " | "))
        messagebox.showerror("Error al cargar lista", diagnostic + "\n\nUsa el botón Diagnóstico para ver el registro.")

    def play_direct_url(self):
        url = self.direct_url_var.get().strip()
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            messagebox.showwarning("Enlace no válido", "Introduce una URL HTTP o HTTPS directa al vídeo.")
            return
        # Treat as an ordinary Channel; use exactly the same player/processor path.
        item = Channel(title="Enlace directo", url=url, group="Directo")
        logger.info("Reproducción URL directa solicitada: servidor=%s modo=%s",
                    parts.hostname, self.cast_mode.get() if self.cast_var.get() != "Local (mpv)" else "mpv")
        self.play_item(item)

    def play_selected(self):
        if self.source_var.get() == "Xtream Codes":
            view = self.xtream_browser_view
            if view is not None and view.winfo_exists():
                view.play_selection()
            else:
                messagebox.showinfo("Xtream Codes", "Conecta un perfil y selecciona un contenido.")
            return
        item = self.selected_channel()
        if item is None:
            messagebox.showinfo("Selecciona un elemento", "Selecciona una entrada de la tabla.")
            return
        self.play_item(item)

    def _mpv_command(self, command: list, *, timeout: float = 1.5) -> bool:
        """Send a command to the existing mpv process, preserving its window."""
        path = self.mpv_socket
        if not path or not self.player or self.player.poll() is not None:
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(timeout)
                conn.connect(path)
                conn.sendall((json.dumps({"command": command}) + "\n").encode("utf-8"))
                response = b""
                while b"\n" not in response and len(response) < 65536:
                    part = conn.recv(4096)
                    if not part:
                        break
                    response += part
            result = json.loads(response.split(b"\n", 1)[0])
            if result.get("error") != "success":
                logger.warning("mpv IPC rechazó el comando: %s", result.get("error"))
                return False
            return True
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("mpv IPC no disponible: %s", type(exc).__name__)
            return False

    def play_item(self, item):
        if self.cast_var.get() != "Local (mpv)":
            dual = self.cast_also_local.get()
            if dual:
                # Cast playback and mpv are independent outputs. A provider
                # may still restrict simultaneous connections.
                self._play_local(item)
            self.play_cast(item, keep_local=dual)
            return
        self._stop_cast_only()
        self._play_local(item)

    def _play_local(self, item):
        self.cast_effective_var.set("Salida efectiva: Local (mpv)" if self.cast_var.get() == "Local (mpv)" else "Salida efectiva: Local (mpv) + Cast")
        if not shutil.which("mpv"):
            messagebox.showerror("Falta mpv", "Instala el reproductor con: sudo apt install mpv")
            return

        # A running mpv is kept alive: changing its playlist entry does not
        # change the native window's geometry or screen position.
        if self.player is not None and self.player.poll() is None:
            if self._mpv_command(["loadfile", item.url, "replace"]):
                self.playing_channel = item
                self.playing_var.set(f"▶ {item.title}")
                self.status_var.set("Canal cambiado en la misma ventana mpv.")
                logger.info("mpv IPC: cambio de canal sin recrear ventana")
                return
            logger.warning("mpv IPC falló: se reiniciará únicamente este reproductor")

        self._stop_local_only()
        try:
            # Restrict the IPC socket to the current user's private temp folder.
            directory = Path(tempfile.mkdtemp(prefix="iptv-mpv-"))
            os.chmod(directory, 0o700)
            self.mpv_socket = str(directory / "control.sock")
            self.player = subprocess.Popen(
                ["mpv", "--no-config", "--force-window=yes", "--idle=yes",
                 "--title=IPTV Vídeo", "--cache=yes", "--demuxer-readahead-secs=6",
                 f"--input-ipc-server={self.mpv_socket}", "--", item.url],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            self.playing_channel = item
            self.playing_var.set(f"▶ {item.title}")
            self.status_var.set("Vídeo en mpv. Al cambiar de canal se mantiene la ventana.")
            process = self.player
            threading.Thread(target=self._watch_player, args=(process,), daemon=True).start()
        except OSError as exc:
            self._cleanup_mpv_socket()
            logger.error("No se pudo iniciar mpv: %s", type(exc).__name__)
            messagebox.showerror("Error", "No se pudo iniciar mpv.")

    def _cleanup_mpv_socket(self):
        path = self.mpv_socket
        self.mpv_socket = None
        if path:
            try:
                Path(path).unlink(missing_ok=True)
                Path(path).parent.rmdir()
            except OSError:
                pass

    def _watch_player(self, process: subprocess.Popen):
        rc = process.wait()
        logger.info("Reproductor finalizado con código %s", rc)
        def report():
            if self.player is process:
                self.player = None
                self._cleanup_mpv_socket()
                if self.cast_device is None:
                    self.playing_channel = None
                    self.playing_var.set("Sin reproducción")
                    self.status_var.set("Emisión finalizada o no accesible." if rc else "Reproducción finalizada.")
                else:
                    self.playing_var.set("⇥ Google Cast (mpv finalizado)")
        try:
            self.root.after(0, report)
        except RuntimeError:
            pass

    def _stop_cast_only(self):
        """Stop the Cast output without closing the mpv window."""
        self.cast_session += 1
        tracker = getattr(self, "cast_recovery_tracker", None)
        if tracker is not None and tracker.pending_action != "restart":
            tracker.finish(reason="detenida por usuario")
        report = getattr(self, "vod_report", None)
        if report is not None:
            report.finish(tracker)
        self.cast_monitor_var.set("Monitor Cast: sin emisión")
        self._cast_monitor_state = None
        self.bridge_media_url = None
        bridge = self.bridge
        self.bridge = None
        if bridge is not None:
            threading.Thread(target=bridge.stop, daemon=True).start()
        if self.cast_device is not None:
            cast = self.cast_device
            self.cast_device = None
            def stop_cast():
                try:
                    cast.media_controller.stop()
                except Exception as exc:
                    logger.warning("No se pudo detener Cast: %s", type(exc).__name__)
                finally:
                    try:
                        cast.disconnect()
                    except Exception as exc:
                        logger.debug("Desconexión Google Cast: %s", type(exc).__name__)
            threading.Thread(target=stop_cast, daemon=True).start()
        if self.player is None or self.player.poll() is not None:
            self.playing_channel = None
            self.playing_var.set("Sin reproducción")

    def _stop_local_only(self):
        """Stop mpv without interrupting a Cast stream."""
        proc = self.player
        self.player = None
        if self.cast_device is None:
            self.playing_channel = None
            self.playing_var.set("Sin reproducción")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        self._cleanup_mpv_socket()


    def stop(self):
        """Stop all playback outputs when user clicks Stop or closes app."""
        self._stop_cast_only()
        self._stop_local_only()
        self.playing_channel = None
        self.playing_var.set("Sin reproducción")

    def discover_cast(self):
        """Discover Google Cast devices and transfer browser ownership to Tk safely.

        The discovery thread must not invalidate the browser before the Tk
        callback stores it; CastInfo may still require its live Zeroconf.
        """
        if self.cast_busy:
            self.status_var.set("Ya hay una búsqueda de dispositivos en curso.")
            return
        self.cast_busy = True
        self.cast_request_number += 1
        generation = self.cast_request_number
        self.status_var.set("Buscando dispositivos Google Cast en la red local…")

        def worker():
            browser = None
            transferred = False
            try:
                import pychromecast
                devices, browser = pychromecast.get_chromecasts(timeout=8)
                found = {}
                for cast in devices:
                    info = cast.cast_info
                    label = f"{info.friendly_name or 'Dispositivo Cast'} [{str(cast.uuid)[:8]}]"
                    found[label] = info
                    try:
                        cast.disconnect()
                    except Exception:
                        pass

                # Bind the live browser into the callback argument, rather than
                # capturing a mutable nonlocal variable subsequently set to None.
                def update(discovered_browser=browser, discovered=found):
                    try:
                        if generation != self.cast_request_number:
                            self._close_browser_later(discovered_browser, delay=0)
                            return
                        # Device discovery must not interrupt active playback.
                        old_browser = self.cast_browser
                        self.cast_browser = discovered_browser
                        self.cast_devices = discovered
                        names = ["Local (mpv)"] + sorted(discovered)
                        self.cast_box["values"] = names
                        if self.cast_var.get() not in names:
                            self.cast_var.set("Local (mpv)")
                        self.status_var.set(
                            f"Encontrados {len(discovered)} dispositivos Google Cast." if discovered
                            else "Sin dispositivos Google Cast. Comprueba Wi-Fi, mDNS y aislamiento de red.")
                        logger.info("Cast descubrimiento activo: dispositivos=%d zeroconf=%s",
                                    len(discovered), bool(getattr(discovered_browser, 'zc', None)))
                        if old_browser is not None and old_browser is not discovered_browser:
                            threading.Thread(target=self._close_browser_later,
                                             args=(old_browser,), daemon=True).start()
                    finally:
                        self.cast_busy = False

                self.root.after(0, update)
                transferred = True
            except ImportError:
                self.root.after(0, lambda: messagebox.showerror(
                    "Falta Google Cast", "Instala la dependencia opcional:\npython -m pip install PyChromecast\n\nUsa el entorno virtual activo."))
            except Exception as exc:
                detail = safe_error(exc)
                logger.warning("Descubrimiento Google Cast: %s", detail)
                self.root.after(0, lambda d=detail: self.status_var.set(f"Error buscando dispositivos: {d}"))
            finally:
                if browser is not None and not transferred:
                    try:
                        browser.stop_discovery()
                    except Exception:
                        pass
                if not transferred:
                    try:
                        self.root.after(0, lambda: setattr(self, "cast_busy", False))
                    except RuntimeError:
                        pass
        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _close_browser_later(browser, delay=3):
        time.sleep(delay)
        try:
            browser.stop_discovery()
        except Exception as exc:
            logger.debug("Cierre descubrimiento Google Cast: %s", type(exc).__name__)

    @staticmethod
    def cast_mime(url):
        """Use a content-type hint; the receiver still decides actual support."""
        path = urlsplit(url).path.lower()
        if path.endswith(".m3u8"):
            return "application/vnd.apple.mpegurl"
        if path.endswith((".ts", ".m2ts")):
            return "video/mp2t"
        if path.endswith(".mp4"):
            return "video/mp4"
        if path.endswith(".mpd"):
            return "application/dash+xml"
        # Unknown endpoint: do not claim MPEG-TS without examining the stream.
        return None

    def export_vod_diagnostics(self):
        """Export only an allowlisted metrics report, never Xtream URLs."""
        report = self.vod_report
        if report is None:
            messagebox.showinfo("Diagnóstico VOD", "Reproduce primero una película o episodio en Cast.")
            return
        path = filedialog.asksaveasfilename(
            title="Exportar diagnóstico VOD (sin credenciales)",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
            initialfile="iptv-vod-diagnostico.json")
        if not path:
            return
        try:
            report.write(path)
            self.status_var.set("Informe VOD exportado. No contiene URL ni credenciales.")
        except OSError:
            messagebox.showerror("Diagnóstico VOD", "No se pudo guardar el informe.")

    def reconnect_cast(self):
        """Reconnect only the last Cast session. Never restart indefinitely."""
        item = self.cast_last_item
        destination = self.cast_last_device
        if item is None or destination is None or destination not in self.cast_devices:
            messagebox.showinfo("Google Cast", "No hay una sesión Cast reciente. Selecciona un canal y un dispositivo.")
            return
        self.cast_var.set(destination)
        self.play_cast(item, keep_local=self.cast_last_keep_local)

    def _auto_recover_cast(self, session, tracker, action, bridge, cast):
        """Never block Tk: receiver-only reload first, full rebuild second."""
        if session != self.cast_session or not self.cast_auto_recover_var.get():
            tracker.action_complete(False)
            return
        if action == "restart":
            # Recreate FFmpeg and Cast only when the prior session is truly stale.
            # This hands the same bounded tracker to the next session.
            item = self.cast_last_item
            if item is None or self.cast_last_device not in self.cast_devices:
                tracker.action_complete(False)
                return
            logger.warning("Cast recuperación automática: reinicio completo controlado")
            self.status_var.set("Recuperación: reconstruyendo HLS y sesión Cast…")
            self.cast_var.set(self.cast_last_device)
            self.play_cast(item, keep_local=self.cast_last_keep_local,
                           _recovery_tracker=tracker)
            return
        if action != "reload":
            return
        media_url = self.bridge_media_url if bridge is not None else (
            self.cast_last_item.url if self.cast_last_item is not None else None)
        mime = ("application/vnd.apple.mpegurl" if bridge is not None else
                self.cast_mime(media_url) if media_url else None)
        if not media_url or not mime:
            tracker.action_complete(False)
            return
        logger.warning("Cast recuperación automática: recargando solo receptor")
        self.status_var.set("Recuperación: recargando Chromecast sin reiniciar FFmpeg…")
        def worker():
            success = False
            try:
                if session != self.cast_session:
                    return
                cast.media_controller.play_media(
                    media_url, mime,
                    title=self.cast_last_item.title,
                    stream_type=cast_stream_type(self.vod_kind, transcoded=bridge is not None))
                success = True
            except Exception:
                logger.warning("Cast: no se pudo solicitar recarga del receptor")
            finally:
                try:
                    self.root.after(0, lambda: tracker.action_complete(success))
                except RuntimeError:
                    pass
        threading.Thread(target=worker, daemon=True).start()

    def _monitor_cast_session(self, session, bridge, cast, started_at):
        """Schedule lightweight snapshots on Tk's main loop; stop on session change."""
        if session != self.cast_session or not self.root.winfo_exists():
            return
        if bridge is not None:
            snapshot = bridge.snapshot()
            try:
                state = cast.media_controller.status.player_state or ""
            except Exception:
                state = ""
            kind, description = assess_hls(snapshot, elapsed=time.monotonic() - started_at,
                                           cast_state=state)
            detail = (" Último segmento: " + format_age(snapshot.latest_segment_age) +
                      "; última petición Chromecast: " +
                      format_age(snapshot.last_segment_request_age) + ".")
            message = "Monitor Cast: " + description + detail
            if kind != self._cast_monitor_state:
                logger.info("Monitor Cast transición: %s", kind)
                if kind in ("source_stopped", "source_stalled", "receiver_stalled", "receiver_idle", "receiver_buffering"):
                    self.status_var.set(description + " Puedes usar Reconectar Cast.")
            self._cast_monitor_state = kind
        else:
            try:
                state = cast.media_controller.status.player_state or "UNKNOWN"
            except Exception:
                state = "UNKNOWN"
            message = "Monitor Cast directo: estado del receptor " + state + "."
        tracker = self.cast_recovery_tracker
        if tracker is not None:
            # Rebuilding VOD HLS currently loses the seek position. Until a
            # seekable VOD bridge is implemented, never auto-restart movies.
            tracker.automatic = self.cast_auto_recover_var.get() and self.vod_report is None
            now = time.monotonic()
            if bridge is not None:
                observed = kind
            else:
                # Direct Cast has no HLS telemetry; only unequivocal IDLE
                # after startup can trigger an outage. No speculative reload.
                observed = (
                    "receiver_idle" if state == "IDLE" and now - started_at >= 45 else
                    "receiver_buffering" if state == "BUFFERING" and now - started_at >= 45 else
                    "healthy" if state == "PLAYING" else "initializing")
            decision = tracker.observe(observed, now=now)
            if decision == "recovered" and tracker.last_event:
                e = tracker.last_event
                self.status_var.set(
                    f"Corte resuelto en {e.duration:.0f} s ({e.recovery}).")
            elif decision == "exhausted":
                self.status_var.set(
                    "Recuperación automática agotada: utiliza Reconectar Cast.")
            elif decision in ("reload", "restart"):
                self._auto_recover_cast(session, tracker, decision, bridge, cast)
            message += " " + tracker.describe(now=now)
        report = self.vod_report
        if report is not None:
            if tracker is not None:
                report.interruptions = [
                    {"cause": event.cause, "duration_s": round(event.duration, 1),
                     "recovery": event.recovery}
                    for event in tracker.events[-100:]]
            try:
                cast_position = cast.media_controller.status.current_time
            except Exception:
                cast_position = None
            report.sample(
                snapshot=bridge.snapshot() if bridge is not None else None,
                state=state, position=cast_position,
                progress=bridge.progress_snapshot() if bridge is not None else None,
                elapsed=time.monotonic() - started_at)
        self.cast_monitor_var.set(message)
        self.root.after(5000, lambda: self._monitor_cast_session(session, bridge, cast, started_at))

    def play_cast(self, item, *, keep_local=False, _recovery_tracker=None):
        name = self.cast_var.get()
        cast_info = self.cast_devices.get(name)
        if cast_info is None:
            messagebox.showwarning("Procesador no disponible", "Vuelve a buscar el dispositivo o selecciona Local.")
            return
        if urlsplit(item.url).scheme not in ("http", "https"):
            messagebox.showwarning("Formato no compatible", "Cast requiere una URL HTTP(S).")
            return
        selected_mode = self.cast_mode.get()
        requested_direct = selected_mode == "Directo (menos CPU)"
        kind = content_kind(item)
        vod = kind in ("movie", "episode")
        direct_mime = self.cast_mime(item.url)
        compatibility, effective_mode = playback_mode_label(requested_direct, direct_mime)
        stable_hls = selected_mode == "Compatible (HLS estable)"
        if stable_hls:
            compatibility = True
            effective_mode = "Compatible (HLS estable · búfer ampliado)"
        light_hls = selected_mode == "Compatible (Vídeo ligero 480p)"
        if light_hls:
            compatibility = True
            effective_mode = "Compatible (Vídeo ligero · 480p / 25fps)"
        self.cast_effective_var.set("Salida efectiva: " + effective_mode +
                                    (" + Local (mpv)" if keep_local else "") +
                                    (" · VOD: autorecuperación suspendida para preservar la posición"
                                     if vod else ""))
        logger.info("Cast: modo solicitado=%s modo efectivo=%s", self.cast_mode.get(), effective_mode)
        if compatibility and not shutil.which('ffmpeg'):
            messagebox.showerror("Falta FFmpeg", "Instala el conversor: sudo apt install ffmpeg")
            return
        if keep_local:
            self._stop_cast_only()
        else:
            self.stop()
        session = self.cast_session
        self.vod_kind = kind
        self.vod_report = VODSessionReport(
            kind=kind, mode=("hls-light" if light_hls else
                             "hls-stable" if stable_hls else
                             "hls-standard" if compatibility else "direct")) if vod else None
        self.cast_recovery_tracker = _recovery_tracker or CastRecoveryTracker(
            automatic=self.cast_auto_recover_var.get())
        self.cast_last_item = item
        self.cast_last_device = name
        self.cast_last_keep_local = keep_local
        self.cast_monitor_var.set("Monitor Cast: preparando emisión…")
        self._cast_monitor_state = None
        self.playing_channel = item
        self.playing_var.set(f"⇥ {item.title} → {name}")
        self.status_var.set(("Comprobando origen y preparando HLS…" if compatibility else
                             "Enviando URL directamente al televisor…") +
                            " | " + effective_mode)

        def worker():
            bridge = None
            cast = None
            stage = "cast_connection"
            try:
                import pychromecast
                browser = self.cast_browser
                if browser is None:
                    raise RuntimeError("La sesión de descubrimiento Cast no está activa: busca dispositivos de nuevo.")
                # A fresh Chromecast object / worker per attempt. No restarted threads.
                cast = pychromecast.get_chromecast_from_cast_info(
                    cast_info, zconf=browser.zc, tries=2, timeout=10, retry_wait=2)
                self.cast_device = cast
                logger.info("Google Cast conexión iniciada: dispositivo=%s host=%s",
                            name, cast_info.host)
                cast.wait(timeout=15)
                logger.info("Google Cast conectado: dispositivo=%s", name)
                logger.info("Google Cast receptor: app=%s estado=%s", cast.status.app_id, cast.status.display_name)
                media_url, mime = item.url, direct_mime
                if compatibility:
                    stage = "transcoding"
                    host = getattr(cast, 'host', None) or getattr(cast.cast_info, 'host', None)
                    if not host:
                        raise RuntimeError('No se pudo identificar la dirección IP del televisor.')
                    bridge = HLSBridge(item.url, host, profile=(
                        "light" if light_hls else "stable" if stable_hls else "standard"),
                        vod=vod, report=self.vod_report)
                    # Avoid accumulating stale bridge sessions after switching channels.
                    if session != self.cast_session:
                        return
                    media_url = bridge.start()
                    mime = 'application/vnd.apple.mpegurl'
                    if session != self.cast_session:
                        return
                    self.bridge = bridge
                    self.bridge_media_url = media_url
                if session != self.cast_session:
                    return
                stage = "receiver"
                cast.media_controller.play_media(media_url, mime, title=item.title,
                                                 stream_type=cast_stream_type(kind, transcoded=compatibility))
                if _recovery_tracker is not None:
                    self.root.after(0, lambda: _recovery_tracker.action_complete(True))
                # Track playback beyond the initial 22-second Cast handshake.
                self.root.after(0, lambda: self._monitor_cast_session(
                    session, bridge if compatibility else None, cast, time.monotonic()))
                logger.info("Cast LOAD solicitado: dispositivo=%s modo=%s tipo=%s servidor=%s", name,
                            'HLS compatible' if compatibility else 'directo', mime,
                            urlsplit(media_url).hostname)
                # play_media queues a LOAD command; it does not prove playback succeeded.
                # Inspect the receiver state instead of claiming delivery.
                controller = cast.media_controller
                last_state = None
                last_reason = None
                outcome = None
                start = time.monotonic()
                while time.monotonic() - start < 22:
                    if session != self.cast_session:
                        return
                    status = controller.status
                    state = status.player_state or "UNKNOWN"
                    reason = status.idle_reason or ""
                    if (state, reason) != (last_state, last_reason):
                        logger.info("Google Cast estado: dispositivo=%s estado=%s motivo=%s app=%s",
                                    name, state, reason or "(ninguno)", cast.status.display_name)
                        last_state, last_reason = state, reason
                        def update(st=state, why=reason):
                            if session == self.cast_session:
                                self.status_var.set(f"Google TV: {st}" + (f" ({why})" if why else ""))
                        self.root.after(0, update)
                    if state == "PLAYING":
                        outcome = "PLAYING"
                        break
                    if state == "IDLE" and reason in ("ERROR", "LOAD_FAILED", "CANCELLED"):
                        outcome = f"IDLE/{reason}"
                        break
                    time.sleep(0.5)
                if session == self.cast_session:
                    status = controller.status
                    result = outcome or f"sin confirmar (estado {status.player_state}, motivo {status.idle_reason})"
                    logger.info("Google Cast resultado tras 22s: %s", result)
                    if result != "PLAYING":
                        logger.warning("Cast no confirma vídeo: icono Cast en TV solo confirma apertura del receptor. "
                                       "Comprueba accesibilidad del URL desde TV, MIME/códecs, HTTP/HTTPS y, "
                                       "en modo HLS, acceso al servidor temporal en Ubuntu.")
                    def finish_status(r=result, st=state, why=reason):
                        if session != self.cast_session:
                            return
                        if r == "PLAYING":
                            self.status_var.set("Google Cast: reproduciendo. " + effective_mode)
                        else:
                            kind, explanation = cast_receiver_diagnosis(st, why)
                            self.status_var.set(explanation)
                            logger.warning("Cast receptor: categoría=%s estado=%s motivo=%s",
                                           kind, st, why)
                    self.root.after(0, finish_status)
            except Exception as exc:
                if isinstance(exc, BridgeStartError):
                    category = exc.category
                    detail = str(exc)
                else:
                    category = stage
                    detail = {
                        "cast_connection": "No se pudo conectar con Chromecast. Comprueba que esté disponible en la misma red.",
                        "transcoding": "No se pudo preparar el flujo FFmpeg/HLS. Comprueba FFmpeg, red y Diagnóstico.",
                        "receiver": "El receptor Google Cast no ha aceptado la reproducción. Comprueba formato y conectividad.",
                    }.get(stage, "No se pudo completar la reproducción.")
                logger.warning("Error de reproducción: categoría=%s modo=%s dispositivo=%s",
                               category, effective_mode, name)
                def fail():
                    if session == self.cast_session:
                        if self.cast_device is cast:
                            self.cast_device = None
                        if self.player is None or self.player.poll() is not None:
                            self.playing_channel = None
                            self.playing_var.set("Sin reproducción")
                        else:
                            self.playing_var.set(f"▶ {item.title} (mpv)")
                        self.status_var.set(detail)
                        self.cast_monitor_var.set("Monitor Cast: error · " + category)
                        if _recovery_tracker is not None:
                            _recovery_tracker.action_complete(False)
                            self.status_var.set(detail + " Reintentos limitados; revisa el monitor.")
                        else:
                            messagebox.showerror("Error de reproducción · " + category, detail)
                try:
                    self.root.after(0, fail)
                except RuntimeError:
                    pass
            finally:
                if cast is not None and (session != self.cast_session or self.cast_device is not cast):
                    try:
                        cast.disconnect()
                    except Exception:
                        pass
                if bridge is not None and (session != self.cast_session or self.bridge is not bridge):
                    bridge.stop()
        threading.Thread(target=worker, daemon=True).start()

    def on_close(self):
        self.request_number += 1
        self.cast_request_number += 1
        self.stop()
        browser = self.cast_browser
        self.cast_browser = None
        if browser is not None:
            threading.Thread(target=self._close_browser_later, args=(browser,), daemon=True).start()
        self.root.destroy()
        self.catalog.close()


def main():
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "clam" in style.theme_names():
            style.theme_use("clam")
    except tk.TclError:
        pass
    VideoIPTVApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
