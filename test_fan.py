import unittest

from fan import ancestors, layout, svg, years
from gedcom import GedcomDocument


def tree(*lines):
    return GedcomDocument.parse("\n".join(["0 HEAD", *lines, "0 TRLR"]))


FAMILY = tree(
    "0 @K@ INDI", "1 NAME Kind /Muster/", "1 BIRT", "2 DATE 1950",
    "0 @V@ INDI", "1 NAME Vater /Muster/", "1 BIRT", "2 DATE ABT 1920", "1 DEAT", "2 DATE 1990",
    "0 @M@ INDI", "1 NAME Mutter /Beispiel/",
    "0 @GV@ INDI", "1 NAME Opa /Muster/", "1 DEAT", "2 DATE 1960",
    "0 @F1@ FAM", "1 HUSB @V@", "1 WIFE @M@", "1 CHIL @K@",
    "0 @F2@ FAM", "1 HUSB @GV@", "1 CHIL @V@",
)


class AncestorTests(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(ancestors(FAMILY, "@K@", 4), {1: "@K@", 2: "@V@", 3: "@M@", 4: "@GV@"})
        self.assertEqual(ancestors(FAMILY, "@K@", 2), {1: "@K@", 2: "@V@", 3: "@M@"})
        self.assertEqual(ancestors(FAMILY, "@X@", 4), {})

    def test_mother_only_family_keeps_her_place(self):
        doc = tree("0 @K@ INDI", "0 @M@ INDI", "0 @F@ FAM", "1 WIFE @M@", "1 CHIL @K@")
        self.assertEqual(ancestors(doc, "@K@", 3), {1: "@K@", 3: "@M@"})

    def test_cycle_stops(self):
        doc = tree("0 @A@ INDI", "0 @B@ INDI", "0 @F1@ FAM", "1 HUSB @B@", "1 CHIL @A@",
                   "0 @F2@ FAM", "1 HUSB @A@", "1 CHIL @B@")
        self.assertEqual(ancestors(doc, "@A@", 6), {1: "@A@", 2: "@B@"})

    def test_years(self):
        self.assertEqual(years(FAMILY.person("@V@")), "1920–1990")
        self.assertEqual(years(FAMILY.person("@K@")), "1950–")
        self.assertEqual(years(FAMILY.person("@GV@")), "?–1960")
        self.assertEqual(years(FAMILY.person("@M@")), "")


class LayoutTests(unittest.TestCase):
    def test_wedges(self):
        wedges = {w.number: w for w in layout(FAMILY, "@K@", 3, 300)}
        # Großmutter väterlicherseits fehlt (leeres Feld), die Eltern der Mutter ebenso; ihre Kinder sind bekannt
        self.assertEqual(sorted(wedges), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual((wedges[2].start, wedges[2].end), (180, 90))
        self.assertEqual((wedges[3].start, wedges[3].end), (90, 0))
        self.assertEqual(wedges[1].inner, 0)
        self.assertAlmostEqual(wedges[7].outer, 300)
        self.assertIsNone(wedges[5].xref)
        self.assertEqual(wedges[1].lines, ["Kind", "Muster", "1950–"])
        self.assertTrue(wedges[2].colour != wedges[3].colour)

    def test_no_empty_fields_beyond_a_gap(self):
        numbers = {w.number for w in layout(FAMILY, "@K@", 5, 400)}
        self.assertIn(8, numbers)        # Vater des Opas: leer, aber das Kind (4) ist bekannt
        self.assertNotIn(10, numbers)    # unter der unbekannten Großmutter (5) nichts mehr
        self.assertNotIn(12, numbers)    # ebenso unter den unbekannten Eltern der Mutter

    def test_narrow_fields_shorten_names(self):
        for wedge in layout(FAMILY, "@K@", 9, 200):
            for line in wedge.lines:
                self.assertLessEqual(len(line), 40)

    def test_svg(self):
        text = svg(layout(FAMILY, "@K@", 4, 300), 300)
        self.assertTrue(text.startswith("<svg") and text.endswith("</svg>"))
        self.assertIn(">Vater</tspan>", text)
        self.assertEqual(text.count("<polygon"), len(layout(FAMILY, "@K@", 4, 300)))


if __name__ == "__main__":
    unittest.main()
