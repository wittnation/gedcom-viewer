import unittest
from datetime import date

from gedcom import GedcomDocument
from stats import collect_statistics

TODAY = date(2026, 12, 27)


def person(ref, name, sex="", birth="", death="", place=""):
    lines = [f"0 @{ref}@ INDI", f"1 NAME {name}"] + ([f"1 SEX {sex}"] if sex else [])
    lines += ["1 BIRT"] + ([f"2 DATE {birth}"] if birth else []) + ([f"2 PLAC {place}"] if place else [])
    return "\n".join(lines + (["1 DEAT", f"2 DATE {death}"] if death else []))


def statistics(*records, hidden=lambda ref: False):
    document = GedcomDocument.parse("\n".join(["0 HEAD", *records, "0 TRLR"]))
    return {section.title: {row.label: row.value for row in section.rows}
            for section in collect_statistics(document, TODAY, hidden)}


class StatisticsTests(unittest.TestCase):
    def test_empty_document(self):
        self.assertEqual({"Überblick": {"Personen": "0", "Männer": "0", "Frauen": "0"}}, statistics())

    def test_ages_are_exact_or_marked_and_ignore_vague_or_impossible_dates(self):
        found = statistics(
            person("I1", "Genau /X/", "M", "2 JUN 1900", "1 JUN 1980"),
            person("I2", "Jahr /X/", "F", "1900", "1990"),
            person("I3", "Etwa /X/", "F", "ABT 1800", "1890"),
            person("I4", "Falsch /X/", "F", "1900", "1850"),
            person("I5", "Zualt /X/", "F", "1700", "1890"),
        )
        self.assertEqual({"Jahr X": "etwa 90 Jahre", "Genau X": "79 Jahre"}, found["Am ältesten geworden"])
        self.assertEqual({"Durchschnitt": "84,5 Jahre", "Männer": "79,0 Jahre", "Frauen": "90,0 Jahre"}, found["Lebensalter"])

    def test_names_places_and_centuries(self):
        found = statistics(
            person("I1", "Karl Otto /Müller/", "M", "1900", place="Bonn"), person("I2", "Karl /MÜLLER/", "M", "1901", place="bonn"),
            person("I3", "Eva /Müller/", "F"), person("I4", "? /Unbekannt/", "F"),
        )
        self.assertEqual({"Müller": "3"}, found["Häufigste Nachnamen"])
        self.assertEqual({"Karl": "2"}, found["Häufigste Vornamen (Männer)"])
        self.assertEqual({"Eva": "1"}, found["Häufigste Vornamen (Frauen)"])
        self.assertEqual({"1900–1999": "2"}, found["Geburten nach Jahrhundert"])
        self.assertEqual("2", next(iter(found["Häufigste Geburtsorte"].values())))

    def test_families_and_hidden_people(self):
        records = (
            person("I1", "Karl /A/", "M", "1 JAN 1900"), person("I2", "Eva /B/", "F", "1 JAN 1905"),
            person("I3", "Geheim /A/", "M", "1 JAN 1930"), person("I4", "Kind /A/", "F"),
            "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n1 CHIL @I4@\n1 CHIL @FEHLT@\n1 MARR\n2 DATE 1 JUN 1925",
        )
        self.assertEqual({
            "Familien mit Kindern": "1", "Kinder je Familie mit Kindern": "2,0", "Meiste Kinder: Karl A und Eva B": "2",
            "Alter bei der Hochzeit (Männer)": "25,0 Jahre", "Alter bei der Hochzeit (Frauen)": "20,0 Jahre",
        }, statistics(*records)["Familien"])
        safe = statistics(*records, hidden=lambda ref: ref == "@I3@")
        self.assertEqual("3", safe["Überblick"]["Personen"])
        self.assertNotIn("Familien", safe)
        self.assertNotIn("Geheim", str(safe))


if __name__ == "__main__":
    unittest.main()
