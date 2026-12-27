import os
import tempfile
import unittest
from datetime import datetime

from gedcom import GedcomDocument
from history import History, Snapshot, create_backup

TEXT = "0 HEAD\n1 CHAR ANSI\n0 @I1@ INDI\n1 NAME A /B/\n1 NOTE Er wohnte\n2 CONC  in Berlin \n0 TRLR\n"


class HistoryTests(unittest.TestCase):
    def test_undo_and_redo_restore_exact_content(self):
        document = GedcomDocument.parse(TEXT, "cp1252")
        history = History()
        history.record("Löschen", Snapshot.take(document, "@I1@", 1))
        document.delete_person("@I1@")
        deleted = document.to_text()
        before = history.undo(Snapshot.take(document, None, 2))
        self.assertEqual((TEXT, "cp1252"), (before.restore().to_text(), before.restore().encoding))
        self.assertEqual(("@I1@", 1), (before.selected_xref, before.revision))
        after = history.redo(before)
        self.assertEqual(deleted, after.restore().to_text())
        self.assertIsNone(history.redo(after))

    def test_new_change_clears_redo_and_limit_applies(self):
        history = History(limit=3)
        steps = [Snapshot.take(GedcomDocument.parse(TEXT), None, number) for number in range(6)]
        for number in range(5):
            history.record(str(number), steps[number])
        self.assertEqual(["2", "3", "4"], [label for label, _step in history.undo_steps])
        history.undo(steps[5])
        self.assertEqual(1, len(history.redo_steps))
        history.record("neu", steps[4])
        self.assertEqual([], history.redo_steps)

    def test_snapshot_keeps_invalid_bytes(self):
        document = GedcomDocument.parse("0 HEAD\n1 NOTE Gr\udc8f\n", "utf-8", "surrogateescape")
        restored = Snapshot.take(document, None, 0).restore()
        self.assertEqual((document.to_text(), "surrogateescape"), (restored.to_text(), restored.encoding_errors))


class BackupTests(unittest.TestCase):
    def test_keeps_newest_backups_and_foreign_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "Baum [1].ged")
            self.assertIsNone(create_backup(path))
            folder = os.path.join(directory, "Sicherungen")
            for number in range(5):
                with open(path, "w") as target:
                    target.write(str(number))
                create_backup(path, datetime(2026, 1, 1, 12, 0, number), keep=3)
                if number == 0:
                    for foreign in ("Baum [1] Notiz.ged", "Anderer 2020-01-01 00-00-00.ged"):
                        open(os.path.join(folder, foreign), "w").close()
            self.assertEqual(
                ["Anderer 2020-01-01 00-00-00.ged"]
                + [f"Baum [1] 2026-01-01 12-00-0{number}.ged" for number in (2, 3, 4)] + ["Baum [1] Notiz.ged"],
                sorted(os.listdir(folder)),
            )

    def test_skips_identical_and_separates_same_second(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "a.ged")
            moment = datetime(2026, 1, 1)
            for text in ("eins", "eins", "zwei"):
                with open(path, "w") as target:
                    target.write(text)
                newest = create_backup(path, moment)
            self.assertEqual("a 2026-01-01 00-00-00-02.ged", os.path.basename(newest))
            self.assertEqual(2, len(os.listdir(os.path.dirname(newest))))


if __name__ == "__main__":
    unittest.main()
