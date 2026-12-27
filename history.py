"""Rückgängig/Wiederherstellen und Sicherungskopien."""
import os
import re
import shutil
import zlib
from dataclasses import dataclass
from datetime import datetime

from gedcom import GedcomDocument

BACKUP_FOLDER = "Sicherungen"


@dataclass
class Snapshot:
    """Komprimierter Stand eines Dokuments mit der damals ausgewählten Person."""

    data: bytes
    encoding: str
    encoding_errors: str
    selected_xref: str | None
    revision: int

    @classmethod
    def take(cls, document: GedcomDocument, selected_xref: str | None, revision: int) -> "Snapshot":
        data = zlib.compress(document.to_text().encode("utf-8", "surrogatepass"), 1)
        return cls(data, document.encoding, document.encoding_errors, selected_xref, revision)

    def restore(self) -> GedcomDocument:
        text = zlib.decompress(self.data).decode("utf-8", "surrogatepass")
        return GedcomDocument.parse(text, self.encoding, self.encoding_errors)


class History:
    def __init__(self, limit: int = 30):
        self.limit = limit
        self.undo_steps: list[tuple[str, Snapshot]] = []
        self.redo_steps: list[tuple[str, Snapshot]] = []

    def clear(self) -> None:
        self.undo_steps.clear()
        self.redo_steps.clear()

    def record(self, label: str, before: Snapshot) -> None:
        self.undo_steps.append((label, before))
        del self.undo_steps[:-self.limit]
        self.redo_steps.clear()

    def undo(self, current: Snapshot) -> Snapshot | None:
        return self._move(self.undo_steps, self.redo_steps, current)

    def redo(self, current: Snapshot) -> Snapshot | None:
        return self._move(self.redo_steps, self.undo_steps, current)

    @staticmethod
    def _move(source, target, current):
        if not source:
            return None
        label, snapshot = source.pop()
        target.append((label, current))
        return snapshot


def backup_folder(path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_FOLDER)


def create_backup(path: str, now: datetime | None = None, keep: int = 10) -> str | None:
    """Kopiert die vorhandene Datei in den Ordner „Sicherungen“ und behält die neuesten Kopien."""
    if not os.path.exists(path):
        return None
    folder = backup_folder(path)
    os.makedirs(folder, exist_ok=True)
    stem, extension = os.path.splitext(os.path.basename(path))
    pattern = re.compile(
        rf"{re.escape(stem)} \d{{4}}-\d\d-\d\d \d\d-\d\d-\d\d(?:-\d\d)?{re.escape(extension)}"
    )
    existing = sorted(
        (name for name in os.listdir(folder) if pattern.fullmatch(name)),
        key=lambda name: os.path.splitext(name)[0],
    )
    if existing and _same_content(path, os.path.join(folder, existing[-1])):
        return os.path.join(folder, existing[-1])
    base = f"{stem} {(now or datetime.now()):%Y-%m-%d %H-%M-%S}"
    name, number = base + extension, 2
    while os.path.exists(os.path.join(folder, name)):
        name, number = f"{base}-{number:02d}{extension}", number + 1
    target = os.path.join(folder, name)
    shutil.copy2(path, target)
    for old in (existing + [name])[:-keep]:
        try:
            os.remove(os.path.join(folder, old))
        except OSError:
            pass  # Eine gesperrte alte Sicherung darf das Speichern nicht verhindern.
    return target


def _same_content(first: str, second: str) -> bool:
    if os.path.getsize(first) != os.path.getsize(second):
        return False
    with open(first, "rb") as one, open(second, "rb") as two:
        return one.read() == two.read()
