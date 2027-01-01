#!/bin/sh
# Gedcom Viewer unter Linux starten (braucht Python 3.10 oder neuer mit Tkinter, z. B. Paket python3-tk)
cd "$(dirname "$0")" || exit 1
exec python3 app.pyw "$@"
