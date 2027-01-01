"""Druckseiten als PDF speichern, mit Microsoft Edge (oder Chrome) ohne sichtbares Fenster.

So enthält die PDF weder Dateiname noch Pfad, die der Browser beim Drucken sonst in Kopf- und Fußzeile setzt."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

BROWSERS = (
    os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join("Google", "Chrome", "Application", "chrome.exe"),
)
TIMEOUT = 180  # Sekunden; ein großes Familienbuch braucht einige Zeit


def find_browser(roots=None) -> str | None:
    """Pfad zu Edge oder Chrome, oder None."""
    if roots is None:
        roots = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for relative in BROWSERS:
        for root in roots:
            if root and os.path.isfile(os.path.join(root, relative)):
                return os.path.join(root, relative)
    # Linux (und Windows über PATH)
    for name in ("msedge", "chrome", "microsoft-edge", "microsoft-edge-stable", "google-chrome",
                 "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def html_to_pdf(html_path: str | Path, pdf_path: str | Path, browser: str | None = None, timeout: int = TIMEOUT) -> None:
    """Wandelt eine HTML-Datei in eine PDF um; OSError, wenn das nicht gelingt."""
    browser = browser or find_browser()
    if not browser:
        raise OSError("Es wurde weder Microsoft Edge noch Google Chrome gefunden.")
    pdf_path = Path(pdf_path)
    # Ein eigenes, leeres Profil: ein bereits offenes Edge-Fenster bleibt unberührt.
    # Ein Snap-Browser (Ubuntu) sieht /tmp nicht; dann liegt alles in einem Ordner im Benutzerverzeichnis.
    base = os.path.expanduser("~") if "/snap/" in os.path.realpath(browser) else None
    with tempfile.TemporaryDirectory(prefix="familienbaum-pdf-", dir=base, ignore_cleanup_errors=True) as profile:
        target = Path(profile) / "ausgabe.pdf"
        page = Path(profile) / "seite.html"
        shutil.copyfile(html_path, page)
        command = [browser, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                   "--disable-extensions", f"--user-data-dir={profile}", "--no-pdf-header-footer",
                   f"--print-to-pdf={target}", page.resolve().as_uri()]
        try:
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        except subprocess.TimeoutExpired as error:
            raise OSError("Die PDF konnte nicht rechtzeitig erstellt werden.") from error
        if not target.is_file() or target.stat().st_size == 0:
            raise OSError("Der Browser hat keine PDF erstellt.")
        shutil.copyfile(target, pdf_path)
