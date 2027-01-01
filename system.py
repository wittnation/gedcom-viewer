"""Was je nach Betriebssystem anders ist: Dateien öffnen, Schrift, Einstellungsordner, Programmsymbol, Mausrad."""
import os
import subprocess
import sys

WINDOWS = sys.platform == "win32"
# Segoe UI gibt es nur unter Windows; DejaVu Sans ist bei fast jedem Linux dabei (sonst nimmt Tk seine Standardschrift).
UI_FONT = "Segoe UI" if WINDOWS else "DejaVu Sans"


def open_path(path) -> None:
    """Öffnet eine Datei oder einen Ordner mit dem zugehörigen Programm; OSError, wenn das nicht geht."""
    if WINDOWS:
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def config_folder() -> str:
    """Windows: %APPDATA%; Linux: $XDG_CONFIG_HOME oder ~/.config."""
    if os.environ.get("APPDATA"):
        return os.environ["APPDATA"]
    if WINDOWS:
        return os.path.expanduser("~")
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def wheel_up(event) -> bool:
    """Mausrad nach oben: Windows meldet delta, Linux (X11) die Tasten 4 und 5."""
    return event.delta > 0 if event.delta else getattr(event, "num", None) == 4


def bind_wheel(widget, handler, sequence_prefix="") -> None:
    """Bindet das Mausrad für Windows und Linux an handler(event)."""
    # Unter Windows sind die Tasten 4 und 5 die Seitentasten der Maus (vor/zurück).
    for name in ("MouseWheel",) + (() if WINDOWS else ("Button-4", "Button-5")):
        widget.bind(f"<{sequence_prefix}{name}>", handler)
