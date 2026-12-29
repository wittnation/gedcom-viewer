import unittest
from datetime import date

from checks import CONFLICT, DUPLICATE, MISSING, check_document, date_range
from gedcom import GedcomDocument

TODAY = date(2026, 12, 27)


def person(ref, sex="M", birth="", death="", place="Ort", name=None):
    lines = [f"0 @{ref}@ INDI", f"1 NAME {name or ref} /X/"] + ([f"1 SEX {sex}"] if sex else [])
    if birth or place:
        lines += ["1 BIRT"] + ([f"2 DATE {birth}"] if birth else []) + ([f"2 PLAC {place}"] if place else [])
    return lines + (["1 DEAT", f"2 DATE {death}"] if death else [])


def family(ref, *lines):
    return [f"0 @{ref}@ FAM", *lines]


def issues(*records, category=CONFLICT):
    text = "\n".join(["0 HEAD", *(line for record in records for line in record), "0 TRLR"])
    return [(item.xref.strip("@"), item.text) for item in check_document(GedcomDocument.parse(text), TODAY)
            if item.category == category]


def child_issue(father=None, mother=None, birth="1950"):
    links = (["1 HUSB @V@"] if father else []) + (["1 WIFE @M@"] if mother else []) + ["1 CHIL @K@"]
    found = issues(*(record for record in (father, mother) if record), person("K", birth=birth), family("F", *links))
    return found[0][1] if found else ""


class CheckTests(unittest.TestCase):
    def test_reads_date_ranges(self):
        self.assertEqual((1900, 1900), tuple(int(value) for value in date_range("12 JAN 1900")))
        self.assertLess(date_range("1 JAN 1900")[1], date_range("2 JAN 1900")[0])
        self.assertEqual((1895, 1905), tuple(int(value) for value in date_range("ABT 1900")))
        self.assertEqual((1900, 1910), tuple(int(value) for value in date_range("BET 1900 AND 1910")))
        self.assertEqual(float("-inf"), date_range("BEF 1900")[0])
        self.assertEqual(float("inf"), date_range("AFT MAR 1900")[1])
        self.assertEqual((1699, 1700), tuple(int(value) for value in date_range("@#DJULIAN@ 1 FEB 1699/00")))
        for text in ("", "5 MAY", "44 B.C.", "(unbekannt)"):
            self.assertEqual(float("inf"), date_range(text)[1])
        for text in ("31 APR 1900", "irgendwann", "12 XYZ 1900", "1.13.1900", "BET 1900 AND x"):
            self.assertIsNone(date_range(text), text)

    def test_finds_conflicts_of_one_person(self):
        for birth, death, expected in (
            ("1900", "1890", "liegt vor der Geburt"), ("1800", "1950", "über 110 Jahre"),
            ("2030", "", "in der Zukunft"), ("31 APR 1900", "1950", "nicht lesbar"),
        ):
            with self.subTest(birth=birth):
                self.assertIn(expected, issues(person("A", birth=birth, death=death))[0][1])
        for birth, death in (("1900", "1900"), ("ABT 1900", "1897"), ("BEF 1900", "1890"), ("1900", "2010"), ("", "1950")):
            with self.subTest(birth=birth, death=death):
                self.assertEqual([], issues(person("A", birth=birth, death=death)))

    def test_compares_children_with_parents(self):
        self.assertIn("Vor dem Elternteil", child_issue(father=person("V", birth="1960", death="2000")))
        self.assertIn("jünger als 14", child_issue(mother=person("M", "F", "1940")))
        self.assertIn("älter als 55", child_issue(mother=person("M", "F", "1890", "1960")))
        self.assertIn("älter als 80", child_issue(father=person("V", birth="1860", death="1955")))
        self.assertIn("Nach dem Tod von Mutter", child_issue(mother=person("M", "F", "1920", "1948")))
        self.assertIn("Nach dem Tod von Vater", child_issue(father=person("V", birth="1920", death="1948")))
        self.assertEqual("", child_issue(father=person("V", birth="1920", death="1 DEC 1949"), birth="1 JUL 1950"))
        self.assertEqual("", child_issue(mother=person("M", "F", "ABT 1934", "1990")))
        self.assertEqual("", child_issue(mother=person("M", "F", "1925", "1950"), father=person("V", birth="1890", death="1970")))

    def test_checks_marriages_links_and_cycles(self):
        found = dict(issues(
            person("A", birth="1900", death="1950"), person("B", "F", "1945", "1999"), person("C", "F", "1970"),
            family("F1", "1 HUSB @A@", "1 WIFE @C@", "1 MARR", "2 DATE 1955"),
            family("F2", "1 WIFE @B@", "1 HUSB @Weg@", "1 MARR", "2 DATE 1950"),
        ))
        self.assertIn("nach dem Tod", found["A"])
        self.assertIn("vor der Geburt", found["C"])
        self.assertTrue(any("@Weg@" in text for _ref, text in issues(person("B"), family("F", "1 WIFE @B@", "1 HUSB @Weg@"))))
        cycle = issues(person("A"), person("B"), person("C"), person("D"),
                       family("F1", "1 HUSB @A@", "1 CHIL @B@"), family("F2", "1 HUSB @B@", "1 CHIL @A@"),
                       family("F3", "1 HUSB @B@", "1 CHIL @C@"), family("F4", "1 HUSB @C@", "1 CHIL @D@"))
        self.assertEqual({"A", "B"}, {ref for ref, text in cycle if "eigener Vorfahre" in text})

    def test_finds_duplicates_by_name_and_year(self):
        found = issues(
            person("I1", birth="1 JAN 1900", name="Max"), person("I2", birth="1900", name="max", place=""),
            person("I3", birth="1901", name="Max"), person("I4", birth="ABT 1900", name="Max"), person("I5", name="Max"),
            category=DUPLICATE,
        )
        self.assertEqual([("I1", "Geboren 1 JAN 1900, Ort  (@I1@, gleicht @I2@)"),
                          ("I2", "Geboren 1900, Ort unbekannt  (@I2@, gleicht @I1@)")], found)

    def test_lists_missing_information(self):
        found = dict(issues(person("A", sex="", place=""), person("B", birth="1850"), person("C", birth="1990"), category=MISSING))
        self.assertEqual("Fehlt: Geburtsdatum, Geburtsort, Geschlecht", found["A"])
        self.assertIn("Sterbeeintrag", found["B"])
        self.assertNotIn("C", found)

    def test_baptism_and_burial_in_order(self):
        def found(*lines, **dates):
            return issues(person("A", **dates) + list(lines))
        self.assertIn("Taufe (1 JAN 1900) liegt vor der Geburt (5 JAN 1900)",
                      found("1 CHR", "2 DATE 1 JAN 1900", birth="5 JAN 1900")[0][1])
        self.assertIn("Beerdigung (1 MAR 1950) liegt vor dem Tod (5 MAR 1950)",
                      found("1 BURI", "2 DATE 1 MAR 1950", birth="1900", death="5 MAR 1950")[0][1])
        self.assertIn("Einäscherung (1880) liegt vor der Geburt", found("1 CREM", "2 DATE 1880", birth="1900")[0][1])
        self.assertEqual([], found("1 BAPM", "2 DATE JAN 1900", "1 BURI", "2 DATE ABT 1950", birth="5 JAN 1900", death="1950"))

    def test_siblings_born_too_close(self):
        def found(first, second, sex="F"):
            return issues(person("M", sex, "1870", "1940"), person("K1", birth=first), person("K2", birth=second),
                          family("F1", "1 WIFE @M@", "1 CHIL @K1@"), family("F2", "1 WIFE @M@", "1 CHIL @K2@"))
        result = found("1 JAN 1900", "1 MAY 1900")
        self.assertEqual("K2", result[0][0])
        self.assertIn("weniger als ein halbes Jahr nach dem Geschwister K1 X (1 JAN 1900), Mutter M X", result[0][1])
        self.assertEqual([], found("28 FEB 1900", "1 MAR 1900"), "Zwillinge über den Monatswechsel")
        self.assertEqual([], found("1 JAN 1900", "1 AUG 1900"))
        self.assertEqual([], found("1900", "MAY 1900"), "nur genaue Daten")
        self.assertEqual([], found("1 JAN 1900", "1 MAY 1900", sex="M"), "Väter nicht")

    def test_couple_without_marriage_where_file_records_marriages(self):
        people = [person(ref, sex) for ref, sex in (("A", "M"), ("B", "F"), ("C", "M"), ("D", "F"), ("E", "M"),
                                                   ("G", "F"), ("H", "M"), ("J", "F"))]
        couples = [family("F1", "1 HUSB @A@", "1 WIFE @B@", "1 MARR"), family("F2", "1 HUSB @C@", "1 WIFE @D@", "1 MARR"),
                   family("F3", "1 HUSB @E@", "1 WIFE @G@", "1 MARR"), family("F4", "1 HUSB @H@", "1 WIFE @J@")]
        found = [item for item in issues(*people, *couples, category=MISSING) if "Hochzeit" in item[1]]
        self.assertEqual([("J", "Fehlt: Hochzeitseintrag mit H X (die meisten Paare der Datei haben einen; "
                                "ohne ihn steht das Paar im Familienbuch als Partner)")], found)
        couples[0] = family("F1", "1 HUSB @A@", "1 WIFE @B@")
        self.assertFalse(any("Hochzeit" in text for _ref, text in issues(*people, *couples, category=MISSING)),
                         "Datei trägt Hochzeiten kaum ein")

    def test_sorts_by_surname_then_given_name(self):
        text = "0 HEAD\n" + "".join(
            f"0 @I{index}@ INDI\n1 NAME {name}\n"
            for index, name in enumerate(("Anna /Zander/", "Max /Berg/", "Zoe /Adler/", "Eva /Berg/"))
        ) + "0 TRLR"
        found = check_document(GedcomDocument.parse(text), TODAY)
        self.assertEqual(["Adler Zoe", "Berg Eva", "Berg Max", "Zander Anna"], [item.name for item in found])


if __name__ == "__main__":
    unittest.main()
