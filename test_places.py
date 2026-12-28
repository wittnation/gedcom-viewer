import unittest

from gedcom import GedcomDocument
from places import collect_places, rename_place, similar, sort_places


def document(*lines):
    return GedcomDocument.parse("\n".join(["0 HEAD", *lines, "0 TRLR"]))


SAMPLE = document(
    "0 @I1@ INDI", "1 NAME Hans /Beispiel/", "1 SEX M",
    "1 BIRT", "2 DATE 12 MAR 1840", "2 PLAC Frankfurt am Main",
    "1 DEAT", "2 DATE 1901", "2 PLAC Offenbach",
    "0 @I2@ INDI", "1 NAME Erna /Muster/", "1 SEX F",
    "1 BIRT", "2 DATE ABT 1845", "2 PLAC Frankfurt a.M.",
    "1 RESI", "2 PLAC Frankfurt am Main",
    "1 EVEN", "2 TYPE Auszug", "2 DATE 1870", "2 PLAC Offenbach",
    "0 @F1@ FAM", "1 HUSB @I1@", "1 WIFE @I2@", "1 MARR", "2 DATE 1866", "2 PLAC Frankfurt am Main",
)


class CollectTests(unittest.TestCase):
    def test_person_and_family_events_with_years(self):
        places = {place.name: place for place in collect_places(SAMPLE)}
        self.assertEqual(set(places), {"Frankfurt am Main", "Frankfurt a.M.", "Offenbach"})
        frankfurt = places["Frankfurt am Main"]
        self.assertEqual([(event.kind, event.date) for event in frankfurt.events],
                         [("Geburt", "12 MAR 1840"), ("Heirat", "1866"), ("Wohnort", "")])
        self.assertEqual(frankfurt.events[1].label, "Hans Beispiel ∞ Erna Muster")
        self.assertEqual(frankfurt.events[1].ref, "@I1@")
        self.assertEqual(frankfurt.period, "1840–1866")
        self.assertEqual([event.kind for event in places["Offenbach"].events], ["Auszug", "Tod"])
        self.assertEqual(places["Frankfurt a.M."].period, "1845")

    def test_sorting(self):
        places = collect_places(SAMPLE)
        self.assertEqual([p.name for p in sort_places(places, "count")], ["Frankfurt am Main", "Offenbach", "Frankfurt a.M."])
        self.assertEqual([p.name for p in sort_places(places, "name")], ["Frankfurt a.M.", "Frankfurt am Main", "Offenbach"])
        self.assertEqual([p.name for p in sort_places(places, "period")], ["Frankfurt am Main", "Frankfurt a.M.", "Offenbach"])

    def test_empty_document(self):
        self.assertEqual(collect_places(document()), [])


class SimilarTests(unittest.TestCase):
    def check(self, name, others, expected):
        self.assertEqual(similar(name, others), expected)

    def test_abbreviations_and_missing_parts(self):
        others = ["Frankfurt am Main", "Frankfurt a.M.", "Frankfurt", "Frankfurt (Oder)", "Offenbach"]
        self.check("Frankfurt am Main", others, ["Frankfurt a.M.", "Frankfurt"])
        self.check("Frankfurt", others, ["Frankfurt am Main", "Frankfurt a.M.", "Frankfurt (Oder)"])

    def test_case_umlauts_and_typos(self):
        self.check("Mühlheim", ["Muehlheim", "MÜHLHEIM", "Mülheim", "Mannheim"], ["Muehlheim", "MÜHLHEIM", "Mülheim"])
        self.check("Darmstadt", ["Darmstatd", "Darmstadt-Eberstadt", "Hamburg"], ["Darmstatd", "Darmstadt-Eberstadt"])

    def test_different_regions_are_not_similar(self):
        self.check("Neustadt, Hessen", ["Neustadt, Sachsen", "Neustadt", "Neustadt, Hessen, Deutschland"], ["Neustadt"])

    def test_distinct_names(self):
        self.check("Hamburg", ["Homburg", "Hamm", "Bremen"], [])


class RenameTests(unittest.TestCase):
    def test_renames_every_matching_place_only(self):
        doc = document(
            "0 @I1@ INDI", "1 NAME A /B/", "1 BIRT", "2 PLAC Frankfurt a.M.", "1 DEAT", "2 PLAC Offenbach",
            "1 SOUR @S1@", "2 PAGE x",
            "0 @F1@ FAM", "1 HUSB @I1@", "1 MARR", "2 PLAC  Frankfurt a.M.",
        )
        self.assertEqual(rename_place(doc, ["Frankfurt a.M."], "Frankfurt am Main"), 2)
        text = doc.to_text()
        self.assertEqual(text.count("2 PLAC Frankfurt am Main"), 2)
        self.assertIn("2 PLAC Offenbach", text)
        self.assertNotIn("a.M.", text)

    def test_unify_several(self):
        doc = document(*SAMPLE.to_text().splitlines()[1:-1])
        self.assertEqual(rename_place(doc, ["Frankfurt a.M.", "Frankfurt am Main"], "Frankfurt am Main"), 1)
        self.assertEqual([p.name for p in collect_places(doc) if p.name.startswith("Frankfurt")], ["Frankfurt am Main"])

    def test_empty_name_refused(self):
        with self.assertRaises(ValueError):
            rename_place(document(), ["X"], "  ")


if __name__ == "__main__":
    unittest.main()
