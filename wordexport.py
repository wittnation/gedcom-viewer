"""Druckseiten als Word-Dokument (.docx) speichern, mit dem installierten Microsoft Word ohne sichtbares Fenster.

Word öffnet die HTML-Seite und speichert sie als .docx. In die Seite eingebettete SVG-Grafiken (Bäume, Fächer)
übernimmt Word nicht; sie werden vorher als eigene Bilddateien abgelegt, die Word dann in das Dokument einbettet."""
import base64
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

TIMEOUT = 300  # Sekunden; Word braucht für ein großes Familienbuch einige Zeit
PAGE_WIDTH = 600  # nutzbare Breite einer A4-Seite in Word, in Bildpunkten
SVG = re.compile(r"<svg\b.*?</svg>", re.DOTALL | re.IGNORECASE)
VIEW_BOX = re.compile(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"')
PAGE_BREAK = '<br clear="all" style="page-break-before: always">'
# Word versteht weder absolut gesetzte Nummern noch white-space: pre-line: Nummer mit hängendem Einzug und Tabulator,
# jede Zeile einer Biografie als eigener Absatz (ein Zeilenumbruch würde im Blocksatz die Zeile auseinanderziehen).
WORD_STYLE = ("<style>.text .entry { padding-left: 0; margin-left: 3.4em; text-indent: -3.4em; } "
              ".text .more { padding-left: 0; margin-left: 3.4em; }</style></head>")
NUMBER = re.compile(r'(<span class="nr"[^>]*>.*?</span>)', re.DOTALL)
MORE = re.compile(r'(<p class="more[^"]*">)(.*?)(</p>)', re.DOTALL)
SEPARATE = re.compile(r'<div class="separate">.*?</section>', re.DOTALL)
SEPARATE_START = re.compile(r'<div class="(?:gen|person)">')
AFTER_HEADING = re.compile(r'(?:<div class="gen">[^<]*</div>|</h2>)$')
SCRIPT = r"""
$ErrorActionPreference = "Stop"
try {
$word = New-Object -ComObject Word.Application
try {
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($env:GEDCOM_VIEWER_HTML, $false, $true, $false)
    foreach ($shape in @($doc.InlineShapes)) {
        if ($shape.LinkFormat) { $shape.LinkFormat.SavePictureWithDocument = $true; $shape.LinkFormat.BreakLink() }
    }
    $doc.ActiveWindow.View.Type = 3
    $doc.SaveAs2($env:GEDCOM_VIEWER_DOCX, 16)
    $doc.Close(0)
} finally {
    # Nur beenden, wenn kein anderes Dokument offen ist (falls Word schon lief).
    if ($word.Documents.Count -eq 0) { $word.Quit() }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}
} catch {
    [IO.File]::WriteAllText($env:GEDCOM_VIEWER_ERROR, $_.Exception.Message)
}
"""


def find_word() -> str | None:
    """Pfad zu WINWORD.EXE, oder None, wenn Word nicht installiert ist."""
    try:
        import winreg
    except ImportError:
        return None
    key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\winword.exe"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key_path) as key:
                path = winreg.QueryValue(key, None)
        except OSError:
            continue
        if path and os.path.isfile(path.strip('"')):
            return path.strip('"')
    return None


def word_html(page: str, folder: Path) -> str:
    """Legt eingebettete SVG-Grafiken als Dateien in folder ab und verweist mit <img> auf sie."""
    count = 0

    def picture(match):
        nonlocal count
        count += 1
        svg = match.group(0)
        name = f"grafik-{count}.svg"
        (folder / name).write_text(svg, encoding="utf-8")
        size = VIEW_BOX.search(svg)
        if not size:
            return f'<img src="{name}">'
        width, height = float(size.group(1)), float(size.group(2))
        scale = min(1.0, PAGE_WIDTH / width) if width else 1.0
        return f'<img src="{name}" width="{round(width * scale)}" height="{round(height * scale)}">'

    page = SVG.sub(picture, page)
    page = NUMBER.sub(lambda match: match.group(1) + "<span style='mso-tab-count:1'>\t</span>", page)
    page = MORE.sub(lambda match: match.group(1) + re.sub(r"\s*\n\s*", "</p><p class=\"more\">", match.group(2).strip()) + match.group(3), page)
    page = SEPARATE.sub(lambda match: _separate_pages(match.group(0)), page)
    page = page.replace('<section class="chapter"', PAGE_BREAK + '<section class="chapter"')
    return page.replace("</head>", WORD_STYLE, 1)


def _separate_pages(part: str) -> str:
    """Jede Person und jede Generation auf eine neue Seite, außer direkt nach einer Überschrift."""
    pieces, last = [], 0
    for match in SEPARATE_START.finditer(part):
        before = part[last:match.start()]
        pieces.append(before)
        if not AFTER_HEADING.search("".join(pieces)[-300:]):
            pieces.append(PAGE_BREAK)
        last = match.start()
    pieces.append(part[last:])
    return "".join(pieces)


def html_to_docx(page: str, docx_path: str | Path, timeout: int = TIMEOUT) -> None:
    """Speichert eine HTML-Seite über Word als .docx; OSError, wenn das nicht gelingt."""
    if not find_word():
        raise OSError("Microsoft Word wurde nicht gefunden.")
    with tempfile.TemporaryDirectory(prefix="familienbaum-word-", ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        source = folder / "seite.html"
        source.write_text(word_html(page, folder), encoding="utf-8", errors="replace")
        target = folder / "ausgabe.docx"
        problem = folder / "fehler.txt"
        environment = dict(os.environ, GEDCOM_VIEWER_HTML=str(source), GEDCOM_VIEWER_DOCX=str(target),
                           GEDCOM_VIEWER_ERROR=str(problem))
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                   base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")]
        try:
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=environment, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        except subprocess.TimeoutExpired as error:
            raise OSError("Word hat das Dokument nicht rechtzeitig erstellt.") from error
        if not target.is_file() or target.stat().st_size == 0:
            detail = problem.read_text(encoding="utf-8", errors="replace").strip() if problem.is_file() else ""
            raise OSError("Word hat kein Dokument erstellt." + (f"\n\n{detail}" if detail else ""))
        try:
            shutil.copyfile(target, docx_path)
        except PermissionError as error:
            raise OSError(f"{docx_path} kann nicht überschrieben werden. Ist die Datei noch in Word geöffnet?") from error
