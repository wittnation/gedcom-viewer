import unittest
from datetime import date

from birthdays import collect_birthdays, parse_exact_date
from gedcom import GedcomDocument


def document(*people):
    lines = ["0 HEAD"]
    for index, (name, birth, death) in enumerate(people):
        lines += [f"0 @I{index}@ INDI", f"1 NAME {name} /X/"]
        if birth is not None:
            lines += ["1 BIRT", f"2 DATE {birth}"]
        if death is not None:
            lines += [f"1 DEAT {death}"] if death == "Y" else ["1 DEAT", f"2 DATE {death}"]
    return GedcomDocument.parse("\n".join(lines + ["0 TRLR"]))


TODAY = date(2026, 12, 27)


class BirthdayTests(unittest.TestCase):
    def test_parses_exact_dates_only(self):
        for text, expected in (
            ("12 JAN 1900", (1, 12, 1900)), ("3 dec 1958", (12, 3, 1958)), ("29 FEB 1700", (2, 29, 1700)),
            ("5 MAY", (5, 5, None)), ("5 Mai 1950", (5, 5, 1950)), ("7. März 1950", (3, 7, 1950)),
            ("@#DJULIAN@ 1 FEB 1699/00", (2, 1, 1699)), ("24.12.1980", (12, 24, 1980)),
            ("ABT 12 JAN 1900", None), ("MAR 1900", None), ("1900", None), ("", None),
            ("31 APR 1900", None), ("30 FEB 1900", None), ("12 XYZ 1900", None), ("1.13.1900", None),
            ("BET 1 JAN 1900 AND 3 JAN 1900", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(expected, parse_exact_date(text))

    def test_sorts_by_month_and_day_and_describes_age(self):
        items, undated = collect_birthdays(document(
            ("Spaeter", "30 DEC 2001", None), ("Heute", "27 DEC 1990", None), ("Vorbei", "3 DEC 1958", None),
            ("Januar", "31 JAN 1970", None), ("Ohnejahr", "4 DEC", None), ("Baby", "5 DEC 2026", None),
            ("Ungenau", "ABT 1950", None), ("Leer", None, None),
        ), TODAY)
        self.assertEqual(
            [("Januar", "wurde 56"), ("Vorbei", "wurde 68"), ("Ohnejahr", ""), ("Baby", ""),
             ("Heute", "wird heute 36"), ("Spaeter", "wird 25")],
            [(item.person.name_parts[0], item.age_text) for item in items],
        )
        self.assertEqual(["Heute"], [item.person.name_parts[0] for item in items if item.is_today])
        self.assertEqual(2, undated)

    def test_marks_and_hides_deceased_people(self):
        people = document(
            ("Tot", "1 MAY 1900", "3 JUN 1975"), ("Ja", "2 MAY 1950", "Y"), ("Spanne", "3 MAY 1900", "BET 1970 AND 1975"),
            ("Alt", "4 MAY 1916", None), ("Lebt", "5 MAY 1917", None), ("Altungenau", "ABT 1850", None),
        )
        items, undated = collect_birthdays(people, TODAY)
        self.assertEqual(["† 1975", "†", "†", "vermutlich verstorben", "wurde 109"], [item.age_text for item in items])
        self.assertEqual([True, True, True, True, False], [item.deceased for item in items])
        self.assertEqual(1, undated)
        items, undated = collect_birthdays(people, TODAY, include_deceased=False)
        self.assertEqual(["Lebt"], [item.person.name_parts[0] for item in items])
        self.assertEqual(0, undated)


if __name__ == "__main__":
    unittest.main()
