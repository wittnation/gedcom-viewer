"""Helles und dunkles Design.

Das Programm zeichnet überall mit den Farben des hellen Designs. Im dunklen Design übersetzt DARK jede dieser Farben:
Zeichenflächen (ThemedCanvas), Listen (ThemedTreeview) und alle übrigen Fenster (apply) gehen durch color()."""
import json
import os
import tkinter as tk
from tkinter import ttk

from system import config_folder

LIGHT, DARK_MODE, SYSTEM = "hell", "dunkel", "system"
MODES = ((LIGHT, "Hell"), (DARK_MODE, "Dunkel"), (SYSTEM, "Wie Windows"))

# Farbe im hellen Design -> Farbe im dunklen
DARK = {
    # Flächen
    "#ffffff": "#2b3039", "#e8e8e8": "#1b1e24", "#f0f0f0": "#23272e", "systembuttonface": "#23272e",
    "systemwindow": "#2b3039", "systemmenu": "#2b3039", "systemmenutext": "#e5e7eb",
    # Schrift
    "#1f2937": "#e5e7eb", "#000000": "#e5e7eb", "systemwindowtext": "#e5e7eb", "systembuttontext": "#e5e7eb",
    "#596579": "#9aa4b2", "#7b8494": "#8b95a5",
    # Linien und Rahmen
    "#94a3b8": "#5b6575", "#9aa7b8": "#5b6575", "#cbd5e1": "#4b5563",
    # Hervorhebungen
    "#2563eb": "#60a5fa", "#1d4ed8": "#93c5fd", "#0563b1": "#7cb7ff", "#dbeafe": "#1e3a5f",
    "#fde68a": "#6b5313", "#b45309": "#f59e0b",
    # Fächer: Vaterseite, Mutterseite, leere Felder
    "#bfdbfe": "#2b4a78", "#cfe3fd": "#284470", "#e3eefd": "#253e66", "#eaf2fe": "#23395e",
    "#f0f6ff": "#213556", "#f4f8ff": "#1f3250", "#f7faff": "#1e2f4b", "#f9fbff": "#1d2d47",
    "#fbcfe8": "#6b2f52", "#fcd9ec": "#632c4c", "#fce7f3": "#5a2945", "#fdecf5": "#532741",
    "#fdf0f7": "#4c253c", "#fef3f8": "#462338", "#fef6fa": "#402134", "#fff8fb": "#3b1f30", "#fffafc": "#371d2d",
    "#f3f4f6": "#30343b",
}
PALETTE = {
    "window": "#23272e", "field": "#2b3039", "text": "#e5e7eb", "muted": "#9aa4b2", "line": "#3d4450",
    "select": "#2f5f9e", "button": "#323843", "button_active": "#3b4350", "tab": "#2a2f37",
}
COLOR_OPTIONS = ("background", "foreground", "selectbackground", "selectforeground", "insertbackground",
                 "highlightbackground", "highlightcolor", "activebackground", "activeforeground", "disabledforeground",
                 "selectcolor", "troughcolor")
_dark = False
_light_theme = None


def is_dark() -> bool:
    return _dark


def color(value):
    """Die Farbe für das aktuelle Design; Farben ohne Übersetzung bleiben."""
    if not _dark or not isinstance(value, str):
        return value
    return DARK.get(value.lower(), value)


def _themed(options: dict) -> dict:
    return {key: color(value) if key in ("fill", "outline", "activefill", "activeoutline", "disabledfill") else value
            for key, value in options.items()}


class ThemedCanvas(tk.Canvas):
    """Canvas, deren Zeichenfarben dem Design folgen."""

    def _create(self, item_type, args, kw):
        return super()._create(item_type, args, _themed(kw or {}))

    def itemconfigure(self, tag_or_id, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = _themed(cnf)
        return super().itemconfigure(tag_or_id, cnf, **_themed(kw))

    itemconfig = itemconfigure


class ThemedTreeview(ttk.Treeview):
    """Treeview, deren Zeilenfarben (tag_configure) dem Design folgen und beim Umschalten nachgezogen werden."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._tag_colors = {}

    def tag_configure(self, tagname, option=None, **kw):
        colors = {key: value for key, value in kw.items() if key in ("foreground", "background")}
        if colors:
            self._tag_colors.setdefault(tagname, {}).update(colors)
        return super().tag_configure(tagname, option, **{key: color(value) if key in colors else value for key, value in kw.items()})

    def retheme(self):
        for tagname, colors in self._tag_colors.items():
            super().tag_configure(tagname, **{key: color(value) for key, value in colors.items()})


def windows_dark() -> bool:
    """Ob Windows für Programme das dunkle Design eingestellt hat."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (OSError, ImportError):
        return False


def wants_dark(mode: str) -> bool:
    return mode == DARK_MODE or (mode == SYSTEM and windows_dark())


def _style(root, dark: bool):
    global _light_theme
    style = ttk.Style(root)
    if _light_theme is None:
        _light_theme = style.theme_use()
        if _light_theme == "default":  # Linux: das schlichte Tk-Grunddesign, clam sieht zeitgemäßer aus
            _light_theme = "clam"
    if not dark:
        style.theme_use(_light_theme)
        return
    style.theme_use("clam")
    p = PALETTE
    style.configure(".", background=p["window"], foreground=p["text"], fieldbackground=p["field"],
                    bordercolor=p["line"], lightcolor=p["window"], darkcolor=p["window"], troughcolor=p["window"],
                    selectbackground=p["select"], selectforeground="#ffffff", insertcolor=p["text"],
                    arrowcolor=p["text"], focuscolor=p["line"])
    style.map(".", foreground=[("disabled", "#6b7280")], background=[("disabled", p["window"])])
    style.configure("TButton", background=p["button"], padding=(8, 3))
    style.map("TButton", background=[("pressed", p["select"]), ("active", p["button_active"]), ("disabled", p["window"])])
    style.configure("Toolbutton", background=p["window"], padding=(6, 3))
    style.map("Toolbutton", background=[("selected", p["select"]), ("active", p["button_active"])])
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, indicatorbackground=p["field"], indicatorforeground=p["text"])
        style.map(name, background=[("active", p["window"])], indicatorbackground=[("selected", p["select"])])
    style.configure("TEntry", fieldbackground=p["field"], foreground=p["text"])
    style.configure("TSpinbox", fieldbackground=p["field"], foreground=p["text"], background=p["button"])
    style.map("TSpinbox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["text"])])
    style.configure("TCombobox", fieldbackground=p["field"], foreground=p["text"], background=p["button"])
    style.map("TCombobox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["text"])])
    style.configure("TNotebook", background=p["window"], bordercolor=p["line"], tabmargins=(2, 2, 2, 0))
    style.configure("TNotebook.Tab", background=p["tab"], foreground=p["muted"], padding=(8, 3), bordercolor=p["line"])
    style.map("TNotebook.Tab", background=[("selected", p["field"])], foreground=[("selected", p["text"])],
              expand=[("selected", (1, 1, 1, 0))])
    style.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["text"], bordercolor=p["line"])
    style.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", "#ffffff")])
    style.configure("Treeview.Heading", background=p["button"], foreground=p["text"], bordercolor=p["line"])
    style.map("Treeview.Heading", background=[("active", p["button_active"])])
    style.configure("TScrollbar", background=p["button"], troughcolor=p["window"], bordercolor=p["window"], arrowcolor=p["muted"])
    style.map("TScrollbar", background=[("active", p["button_active"])])
    style.configure("TLabelframe", background=p["window"], bordercolor=p["line"])
    style.configure("TLabelframe.Label", background=p["window"], foreground=p["text"])
    style.configure("TProgressbar", background=p["select"], troughcolor=p["field"])
    style.configure("Sash", background=p["line"])


def _recolor(widget):
    """Setzt die Farboptionen eines Fensters und aller darin; die hellen Werte werden beim ersten Mal gemerkt."""
    light = getattr(widget, "_light_colors", None)
    if light is None:
        light = {}
        for option in COLOR_OPTIONS:
            try:
                value = widget.cget(option)
            except tk.TclError:
                continue
            if isinstance(value, str) and value:
                light[option] = value
        widget._light_colors = light
    for option, value in light.items():
        try:
            widget.configure({option: color(value)})
        except tk.TclError:
            pass
    if isinstance(widget, tk.Text):
        for tagname in widget.tag_names():
            colors = getattr(widget, "_tag_colors", {}).get(tagname)
            if colors is None:
                colors = {key: widget.tag_cget(tagname, key) for key in ("foreground", "background")}
                colors = {key: value for key, value in colors.items() if value}
                widget.__dict__.setdefault("_tag_colors", {})[tagname] = colors
            if colors:
                widget.tag_configure(tagname, **{key: color(value) for key, value in colors.items()})
    if isinstance(widget, ThemedTreeview):
        widget.retheme()
    for child in widget.winfo_children():
        _recolor(child)


def apply(root, dark: bool):
    """Schaltet das Design um; Zeichenflächen müssen danach neu gezeichnet werden."""
    global _dark
    _dark = dark
    _style(root, dark)
    root.option_add("*Menu.background", PALETTE["field"] if dark else "SystemMenu")
    root.option_add("*Menu.foreground", PALETTE["text"] if dark else "SystemMenuText")
    _recolor(root)
    _title_bar(root, dark)


def recolor_window(window):
    """Für Fenster, die nach dem Umschalten geöffnet werden (Dialoge)."""
    _recolor(window)
    _title_bar(window, _dark)


def _title_bar(window, dark: bool):
    """Windows 10/11: die Titelleiste dunkel oder hell zeichnen lassen."""
    try:
        import ctypes
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, ältere Windows-10-Versionen
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except (AttributeError, OSError):
        pass


def settings_path() -> str:
    return os.path.join(config_folder(), "Gedcom Viewer", "einstellungen.json")


def load_mode() -> str:
    try:
        with open(settings_path(), encoding="utf-8") as file:
            mode = json.load(file).get("design", LIGHT)
    except (OSError, ValueError, AttributeError):
        return LIGHT
    return mode if mode in dict(MODES) else LIGHT


def save_mode(mode: str) -> None:
    path = settings_path()
    try:
        data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
        data["design"] = mode
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=1)
    except (OSError, ValueError):
        pass  # Das Design gilt dann nur bis zum Beenden.
