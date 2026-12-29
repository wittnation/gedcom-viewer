import unittest

from gedcom import GedcomDocument


def family_doc():
    return GedcomDocument.parse(
        "0 HEAD\n0 @K@ INDI\n1 NAME Kind /Alt/\n0 @V@ INDI\n1 NAME Otto /Alt/\n1 SEX M\n"
        "0 @M@ INDI\n1 NAME Erna /Neu/\n1 SEX F\n0 @S@ INDI\n1 NAME Karl /Stief/\n1 SEX M\n0 TRLR\n")


class SetParentsTests(unittest.TestCase):
    def test_new_parents_without_marriage(self):
        doc = family_doc()
        doc.set_parents("@K@", "@V@", "@M@")
        self.assertEqual(doc.birth_parents("@K@"), ("@V@", "@M@"))
        family = doc.families[0]
        self.assertEqual((family.refs("HUSB"), family.refs("WIFE"), family.refs("CHIL")), (["@V@"], ["@M@"], ["@K@"]))
        self.assertIsNone(family.record.first("MARR"), "Eltern müssen nicht verheiratet sein")
        self.assertEqual(doc.person("@V@").record.first("FAMS").value, family.xref)

    def test_only_mother(self):
        doc = family_doc()
        doc.set_parents("@K@", None, "@M@")
        self.assertEqual(doc.birth_parents("@K@"), (None, "@M@"))
        self.assertEqual(doc.families[0].refs("HUSB"), [])

    def test_change_father_keeps_mother_and_reuses_existing_couple(self):
        doc = family_doc()
        doc.add_partner("@S@", "@M@")
        doc.set_marriage_details("@S@", "@M@", "1 MAY 1920", "Altdorf")
        doc.set_parents("@K@", "@V@", "@M@")
        doc.set_parents("@K@", "@S@", "@M@")
        self.assertEqual(doc.birth_parents("@K@"), ("@S@", "@M@"))
        self.assertEqual(len(doc.families), 1, "die alte, nun leere Familie mit Otto fällt weg; Ehe Karl–Erna bleibt")
        self.assertEqual(doc.marriage_date("@S@", "@M@"), "1 MAY 1920")
        self.assertIsNone(doc.person("@V@").record.first("FAMS"))

    def test_remove_parents(self):
        doc = family_doc()
        doc.set_parents("@K@", "@V@", "@M@")
        doc.set_parents("@K@", None, None)
        self.assertEqual(doc.birth_parents("@K@"), (None, None))
        self.assertEqual(doc.families, [], "das Paar war nur als Eltern eingetragen")
        self.assertIsNone(doc.person("@M@").record.first("FAMS"))

    def test_marriage_stays_when_child_leaves(self):
        doc = family_doc()
        doc.set_parents("@K@", "@V@", "@M@")
        doc.set_marriage_details("@V@", "@M@", "1900", "")
        doc.set_parents("@K@", None, None)
        self.assertEqual(doc.marriage_date("@V@", "@M@"), "1900")

    def test_other_children_stay(self):
        doc = family_doc()
        doc.set_parents("@K@", "@V@", "@M@")
        doc.set_parents("@S@", "@V@", "@M@")
        doc.set_parents("@K@", None, "@M@")
        self.assertEqual(doc.birth_parents("@S@"), ("@V@", "@M@"))
        self.assertEqual(doc.birth_parents("@K@"), (None, "@M@"))

    def test_refuses_loops(self):
        doc = family_doc()
        doc.set_parents("@K@", "@V@", None)
        with self.assertRaises(ValueError):
            doc.set_parents("@V@", "@K@", None)
        with self.assertRaises(ValueError):
            doc.set_parents("@K@", "@K@", None)
        with self.assertRaises(ValueError):
            doc.set_parents("@K@", "@M@", "@M@")

    def test_adoption_stays(self):
        doc = GedcomDocument.parse(
            "0 HEAD\n0 @K@ INDI\n1 NAME Kind /Alt/\n1 FAMC @F1@\n1 FAMC @F2@\n2 PEDI adopted\n"
            "0 @V@ INDI\n1 NAME Otto /Alt/\n1 FAMS @F1@\n0 @A@ INDI\n1 NAME Ada /Pflege/\n1 FAMS @F2@\n"
            "0 @M@ INDI\n1 NAME Erna /Neu/\n"
            "0 @F1@ FAM\n1 HUSB @V@\n1 CHIL @K@\n0 @F2@ FAM\n1 WIFE @A@\n1 CHIL @K@\n0 TRLR\n")
        doc.set_parents("@K@", "@V@", "@M@")
        self.assertEqual(doc.birth_parents("@K@"), ("@V@", "@M@"))
        self.assertIn("@K@", doc.family("@F2@").refs("CHIL"))
        famc = [line.value for line in doc.person("@K@").record.all("FAMC")]
        self.assertEqual(famc[1], "@F2@")


if __name__ == "__main__":
    unittest.main()
