import os
import tempfile
import unittest

from decoding import decode_gedcom
from gedcom import GedcomDocument
from history import Snapshot

HEAD = b"0 HEAD\r\n1 CHAR %s\r\n0 @I1@ INDI\r\n1 NAME "


def load(data):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "t.ged")
        with open(path, "wb") as target:
            target.write(data)
        document = GedcomDocument.load(path)
        with open(path, "rb") as source:
            assert source.read() == data, "Laden darf die Datei nicht verändern"
        document.save(path)
        with open(path, "rb") as source:
            return document, source.read()


class DecodingTests(unittest.TestCase):
    def test_reads_ansel_and_saves_as_utf8(self):
        raw = HEAD % b"ANSEL" + b"J\xe8urgen Fran\xf0cois \xe2Eva Dvo\xe9r\xe2ak \xa2rsted /Gro\xcf \xb1/\r\n0 TRLR\r\n\x1a"
        document, saved = load(raw)
        self.assertEqual("Jürgen François Éva Dvořák Ørsted Groß ł", document.persons[0].given_first_name)
        self.assertEqual("ANSEL", document.converted_from)
        self.assertEqual([], document.problems)
        self.assertIn("1 CHAR UTF-8\n", saved.decode("utf-8"))
        self.assertIn("Jürgen", saved.decode("utf-8"))

    def test_two_marks_and_marks_without_letter(self):
        self.assertEqual("ệ", decode_gedcom(HEAD % b"ANSEL" + b"\xe3\xf2e").text[-1])
        self.assertTrue(decode_gedcom(HEAD % b"ANSEL" + b"\xe8u\xe8u\xe8\r\n1 SEX M").text.endswith("üü\u0308\r\n1 SEX M"))

    def test_wrongly_declared_ansel(self):
        for encoding in ("cp1252", "utf-8"):
            with self.subTest(encoding=encoding):
                document, saved = load(HEAD % b"ANSEL" + "Jörg Bärbel /Müller Groß/\r\n0 TRLR\r\n".encode(encoding))
                self.assertEqual("Jörg Bärbel Müller Groß", document.persons[0].given_first_name)
                self.assertIn("1 CHAR UTF-8", saved.decode("utf-8"))

    def test_reads_utf16_with_and_without_mark(self):
        text = "0 HEAD\r\n1 CHAR UNICODE\r\n0 @I1@ INDI\r\n1 NAME Jürgen /Łukasz/\r\n0 TRLR\r\n"
        for data in (text.encode("utf-16"), b"\xfe\xff" + text.encode("utf-16-be"), text.encode("utf-16-le"), text.encode("utf-16-be")):
            document, saved = load(data)
            self.assertEqual(("Jürgen Łukasz", "UTF-16"), (document.persons[0].given_first_name, document.converted_from))
            self.assertIn("1 CHAR UTF-8", saved.decode("utf-8"))
        self.assertTrue(load(text.encode("utf-16") + b"\n")[0].damaged_characters)

    def test_other_files_keep_their_encoding(self):
        for data, encoding in (
            (HEAD % b"ANSI" + "Jürgen\n".encode("cp1252"), "cp1252"), (HEAD % b"ANSI" + b"Karl\n", "cp1252"),
            (HEAD % b"UTF-8" + b"Karl\n", "utf-8"), (b"\xef\xbb\xbf" + HEAD % b"UTF-8" + "Jürgen\n".encode(), "utf-8-sig"),
        ):
            document, saved = load(data)
            self.assertEqual((encoding, ""), (document.encoding, document.converted_from))
            self.assertEqual(data.replace(b"\r\n", b"\n"), saved)


class RepairTests(unittest.TestCase):
    def repair(self, body):
        document, _saved = load(("0 HEAD\n0 @I1@ INDI\n1 NAME Karl /Probe/\n" + body + "\n0 @I2@ INDI\n1 NAME Eva /Probe/\n0 TRLR\n").encode())
        self.assertEqual(["Karl Probe", "Eva Probe"], [person.given_first_name for person in document.persons if person.xref in ("@I1@", "@I2@")])
        # Rückgängig liest den Text streng ein, deshalb muss das Ergebnis immer gültig sein.
        self.assertEqual(document.to_text(), Snapshot.take(document, None, 0).restore().to_text())
        return document, document.persons[0]

    def test_wrapped_note_keeps_every_line(self):
        document, person = self.repair("1 NOTE Er wohnte\nin Bonn.\n1890 zog er um.\n5 Kinder hatte er.\n1 Kind starb.\n0 Vermögen.\n1 SEX M")
        self.assertEqual("Er wohnte\nin Bonn.\n1890 zog er um.\n5 Kinder hatte er.\n1 Kind starb.\n0 Vermögen.", person.biography)
        self.assertEqual("M", person.sex)
        self.assertEqual([5, 6, 7, 8, 9], [problem.line for problem in document.problems])

    def test_text_after_indented_continuation(self):
        _document, person = self.repair("1 NOTE A\n2 CONT B\nC\n2 CONT D")
        self.assertEqual("A\nB\nC\nD", person.biography)

    def test_corrects_levels_and_missing_spaces(self):
        document, person = self.repair("1 BIRT\n3 DATE 1900\n2PLAC Bonn\n1SEX M\n1")
        self.assertEqual(("1900", "Bonn", "M"), (person.event_value("BIRT", "DATE"), person.event_value("BIRT", "PLAC"), person.sex))
        self.assertEqual(4, len(document.problems))

    def test_indentation_is_accepted_without_complaint(self):
        document, person = self.repair("  1 BIRT\n    2 DATE 1900")
        self.assertEqual(("1900", []), (person.event_value("BIRT", "DATE"), document.problems))

    def test_broken_record_does_not_leak_into_previous_person(self):
        document, person = self.repair("0 @I9@\n1 SEX F")
        self.assertEqual("", person.sex)
        self.assertIn("0 _FEHLER 0 @I9@\n1 SEX F\n", document.to_text())

    def test_spaces_in_identifiers_keep_families_connected(self):
        document, _person = self.repair("0 @I 3@ INDI\n1 NAME Kind /Probe/\n0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I 3@")
        self.assertEqual(["@I_3@"], document.children_of("@I1@"))
        self.assertIsNotNone(document.person("@I_3@"))

    def test_rejects_other_files(self):
        for data in (b"Hallo Welt\nkein Stammbaum\n", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\n\x01", b"PK\x03\x04\x14\x00", b"\0\0\0\0"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "keine GEDCOM-Datei"):
                load(data)


if __name__ == "__main__":
    unittest.main()
