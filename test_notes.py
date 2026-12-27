import unittest

from gedcom import EditableNote, GedcomDocument

SOURCE = """0 HEAD
0 @I1@ INDI
1 NAME A /X/
1 NOTE Eigene
2 CONC r Text
2 CONT Zeile 2
2 SOUR @S1@
1 NOTE @N1@
1 NOTE @FEHLT@
1 SEX M
0 @I2@ INDI
1 NAME B /X/
1 BIRT
2 NOTE @N1@
0 @N1@ NOTE Gemeinsam
1 CONT hier
0 TRLR
"""


class NoteTests(unittest.TestCase):
    def setUp(self):
        self.document = GedcomDocument.parse(SOURCE)
        self.person = self.document.person("@I1@")
        self.notes = self.document.editable_notes(self.person)

    def reread(self):
        return GedcomDocument.parse(self.document.to_text())

    def test_lists_own_and_shared_notes(self):
        self.assertEqual([("Eigener Text\nZeile 2", 0), ("Gemeinsam\nhier", 1)], [(note.text, note.other_uses) for note in self.notes])

    def test_changes_only_the_text(self):
        self.document.update_note(self.person, self.notes[0], "Neu\r\n\r\n  eingerückt\n")
        self.assertIn("1 NOTE Neu\n2 CONT\n2 CONT   eingerückt\n2 SOUR @S1@\n1 NOTE @N1@\n", self.document.to_text())
        self.assertEqual("Neu\n\n  eingerückt", self.document.editable_notes(self.person)[0].text)

    def test_shared_note_changes_the_record_and_is_only_unlinked_when_emptied(self):
        self.document.update_note(self.person, self.notes[1], "Anders")
        self.assertIn("0 @N1@ NOTE Anders\n0 TRLR", self.document.to_text())
        self.document.update_note(self.person, self.notes[1], "  \n")
        text = self.document.to_text()
        self.assertNotIn("1 NOTE @N1@", text)
        self.assertIn("2 NOTE @N1@", text)
        self.assertIn("0 @N1@ NOTE Anders", text)

    def test_emptied_note_keeps_its_source(self):
        self.document.update_note(self.person, self.notes[0], "")
        self.assertIn("1 NOTE\n2 SOUR @S1@\n", self.document.to_text())

    def test_new_and_removed_note(self):
        person = self.document.person("@I2@")
        self.assertEqual([], self.document.editable_notes(person))
        self.document.update_note(person, EditableNote(""), " \n")
        self.assertEqual(SOURCE, self.document.to_text())
        self.document.update_note(person, EditableNote(""), "Neu")
        self.assertEqual("Neu", self.reread().person("@I2@").biography)
        self.document.update_note(person, self.document.editable_notes(person)[0], "")
        self.assertEqual(SOURCE, self.document.to_text())

    def test_long_and_unusual_texts_survive_a_round_trip(self):
        for text in ("Wort " * 300 + "Ende", "x" * 1000, " " * 500 + "x", "@N1@", "0 @I9@ INDI\n1 SEX F", "a\n\n\nb", "Tab\tund ⚭ '''fett'''", "y" * 200, "y" * 201):
            with self.subTest(text=text[:20]):
                self.document.update_note(self.person, self.notes[0], text)
                again = self.reread()
                self.assertEqual(text, again.editable_notes(again.person("@I1@"))[0].text)
                self.assertEqual(2, len(again.persons))
                self.assertLessEqual(max(map(len, self.document.to_text().splitlines())), 255)


if __name__ == "__main__":
    unittest.main()
