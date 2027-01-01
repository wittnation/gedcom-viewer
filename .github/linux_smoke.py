"""Probelauf der Oberfläche unter Linux (in GitHub Actions mit xvfb): öffnet beispiel.ged, wählt Personen,
blättert mit dem Mausrad (X11: Tasten 4 und 5), erzeugt jede Druckseite und speichert eine PDF über Chrome.

    xvfb-run -a python3 .github/linux_smoke.py"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
loader = importlib.machinery.SourceFileLoader("app", str(HERE / "app.pyw"))
spec = importlib.util.spec_from_loader("app", loader)
app = importlib.util.module_from_spec(spec)
loader.exec_module(app)

import pdfprint  # noqa: E402

root = tk.Tk()
viewer = app.FamilyTreeApp(root)
assert getattr(viewer, "icon", None) is not None, "Programmsymbol (symbol.png) fehlt"
with mock.patch.object(app.filedialog, "askopenfilename", return_value=str(HERE / "beispiel.ged")):
    viewer._open()
root.update()
assert viewer.visible_xrefs, "beispiel.ged wurde nicht geladen"
print("Personen:", len(viewer.visible_xrefs))

for ref in viewer.visible_xrefs:
    viewer._select(ref)
root.update()

# Mausrad: in einem kleinen Fenster muss sich die Familienansicht bewegen
root.geometry("800x550")
viewer._select(viewer.visible_xrefs[0])
root.update()
canvas = viewer.canvas
canvas.configure(scrollregion=(0, 0, 4000, 4000))
before = canvas.yview()
canvas.event_generate("<Button-5>", x=10, y=10)
root.update()
assert canvas.yview() != before, f"Mausrad (Taste 5) blättert nicht: {before} -> {canvas.yview()}"
canvas.event_generate("<Button-4>", x=10, y=10)
root.update()
assert canvas.yview() == before, "Mausrad (Taste 4) blättert nicht zurück"
print("Mausrad: ok")

messages = []
for name in ("showerror", "askyesno", "showinfo", "showwarning"):
    mock.patch.object(app.messagebox, name, side_effect=lambda *a, n=name, **k: messages.append((n, a)) or False).start()

dialog = app.ExportDialog(viewer)
root.update()
kinds = ("person", "ancestors", "descendants", "birthdays", "people", "issues", "statistics", "book")
for kind in kinds:
    dialog.kind.set(kind)
    dialog._update_controls()
    title, page = dialog._page()
    assert page.startswith("<!DOCTYPE html>") and len(page) > 500, kind
print("Druckseiten: ok", ", ".join(kinds))

browser = pdfprint.find_browser()
print("Browser:", browser)
assert browser, "kein Chrome/Chromium gefunden"
with tempfile.TemporaryDirectory() as folder:
    target = os.path.join(folder, "buch.pdf")
    with mock.patch.object(app.filedialog, "asksaveasfilename", return_value=target):
        dialog._save_pdf()
    end = time.time() + 120
    while time.time() < end and str(dialog.pdf_button.cget("state")) == "disabled":
        root.update()
        time.sleep(0.1)
    assert os.path.isfile(target) and os.path.getsize(target) > 10000, f"keine PDF: {messages}"
    assert open(target, "rb").read(5) == b"%PDF-"
    print("PDF: ok", os.path.getsize(target), "Bytes")
    dialog._save_word()
    assert messages[-1][0] == "showerror" and "nur unter Windows" in messages[-1][1][1], messages[-1]
    print("Word-Hinweis: ok")

root.destroy()
print("Probelauf bestanden")
