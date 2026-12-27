import unittest

from gedcom import GedcomDocument
from relationship import RelationshipFinder


def build(people, families):
    lines = ["0 HEAD"]
    for ref, sex in people.items():
        lines += [f"0 @{ref}@ INDI", f"1 NAME {ref} /X/"] + ([f"1 SEX {sex}"] if sex else [])
    for index, (spouses, children) in enumerate(families):
        lines.append(f"0 @F{index}@ FAM")
        lines += [f"1 {tag} @{ref}@" for tag, ref in zip(("HUSB", "WIFE"), spouses)]
        lines += [f"1 CHIL @{ref}@" for ref in children]
    return RelationshipFinder(GedcomDocument.parse("\n".join(lines + ["0 TRLR"])))


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.finder = build(
            dict(Opa="M", Oma="F", Papa="M", Mama="F", Tante="F", Onkel="M", Ich="M", Schwester="F",
                 Cousine="F", Cousinkind="M", Frau="F", Sohn="M", Halb="M", Zweite="F", Schwiegerpapa="M",
                 Schwaegerin="F", Enkelin="F", Schwiegertochter="F", Fremd="", Schwager="M"),
            [(("Opa", "Oma"), ("Papa", "Tante")), (("Papa", "Mama"), ("Ich", "Schwester")),
             (("Papa", "Zweite"), ("Halb",)), (("Onkel", "Tante"), ("Cousine",)),
             (("Ich", "Frau"), ("Sohn",)), (("Schwiegerpapa",), ("Frau", "Schwaegerin")),
             (("Sohn", "Schwiegertochter"), ("Enkelin",)), (("Schwager", "Schwester"), ()),
             (("Unbekannt", "Cousine"), ("Cousinkind",))],
        )

    def label(self, first, second):
        result = self.finder.find(f"@{first}@", f"@{second}@")
        return result.title.removeprefix(f"{second} X ist ").removesuffix(f" von {first} X.")

    def test_names_blood_relatives(self):
        for first, second, expected in (
            ("Ich", "Papa", "Vater"), ("Papa", "Ich", "Sohn"), ("Ich", "Oma", "Großmutter"),
            ("Sohn", "Opa", "Urgroßvater"), ("Enkelin", "Opa", "Ururgroßvater"), ("Opa", "Enkelin", "Ururenkelin"),
            ("Ich", "Schwester", "Schwester"), ("Ich", "Halb", "Halbbruder"), ("Ich", "Tante", "Tante"),
            ("Sohn", "Tante", "Großtante"), ("Tante", "Ich", "Neffe"), ("Tante", "Sohn", "Großneffe"),
            ("Enkelin", "Tante", "Urgroßtante"), ("Ich", "Cousine", "Cousine 1. Grades"),
            ("Sohn", "Cousinkind", "Cousin 2. Grades"),
            ("Ich", "Cousinkind", "Cousin 1. Grades (eine Generation jünger)"),
            ("Enkelin", "Cousine", "Cousine 1. Grades (2 Generationen älter)"),
        ):
            with self.subTest(first=first, second=second):
                self.assertEqual(expected, self.label(first, second))

    def test_names_relatives_by_marriage(self):
        for first, second, expected in (
            ("Ich", "Frau", "Partnerin"), ("Ich", "Schwiegerpapa", "Schwiegervater"),
            ("Schwiegerpapa", "Ich", "Schwiegersohn"), ("Ich", "Schwiegertochter", "Schwiegertochter"),
            ("Ich", "Schwaegerin", "Schwägerin"), ("Ich", "Schwager", "Schwager"),
            ("Ich", "Zweite", "Stiefmutter"), ("Zweite", "Ich", "Stiefsohn"),
        ):
            with self.subTest(first=first, second=second):
                self.assertEqual(expected, self.label(first, second))

    def test_describes_longer_chains_step_by_step(self):
        result = self.finder.find("@Frau@", "@Onkel@")
        self.assertIn("über Partnerschaften verbunden", result.title)
        self.assertEqual(
            ["Ich X ist Partner von Frau X", "Tante X ist Tante von Ich X", "Onkel X ist Partner von Tante X"],
            result.details,
        )

    def test_path_and_common_ancestors(self):
        result = self.finder.find("@Ich@", "@Cousine@")
        self.assertEqual(["@Ich@", "@Papa@", "@Opa@", "@Tante@", "@Cousine@"], result.path)
        self.assertEqual(["parent", "parent", "child", "child"], result.steps)
        self.assertEqual(["Nächste gemeinsame Vorfahren: Opa X und Oma X"], result.details)

    def test_unrelated_same_and_missing_people(self):
        self.assertIsNone(self.finder.find("@Ich@", "@Fremd@"))
        self.assertIsNone(self.finder.find("@Ich@", "@Weg@"))
        self.assertEqual([], self.finder.find("@Ich@", "@Ich@").steps)

    def test_married_cousins_and_cyclic_data(self):
        finder = build(dict(A="M", B="F", C="M", D="M", E="F"),
                       [(("A",), ("C", "D")), (("C",), ("B",)), (("D", "B"), ()), (("E",), ("A",)), (("B",), ("E",))])
        result = finder.find("@D@", "@B@")
        self.assertIn("Partnerin und zugleich Nichte", result.title)

    def test_abbreviates_distant_generations(self):
        people = {f"P{i}": "M" for i in range(8)}
        finder = build(people, [((f"P{i + 1}",), (f"P{i}",)) for i in range(7)])
        self.assertIn("ist Urururgroßvater von", finder.find("@P0@", "@P5@").title)
        self.assertIn("ist 5×Ur-Großvater von", finder.find("@P0@", "@P7@").title)


if __name__ == "__main__":
    unittest.main()
