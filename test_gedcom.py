import os
import tempfile
import unittest
from unittest import mock

from gedcom import GedcomDocument, find_web_links, new_document


SAMPLE = """0 HEAD
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Anna /Muster/
2 GIVN Anna
2 SURN Muster
1 BIRT
2 DATE 12 JAN 1900
2 PLAC Berlin
0 @I2@ INDI
1 NAME Max /Beispiel/
1 SEX M
0 @F1@ FAM
1 HUSB @I2@
1 WIFE @I1@
0 TRLR
"""


class GedcomDocumentTests(unittest.TestCase):
    def test_reads_people_and_relationships(self):
        document = GedcomDocument.parse(SAMPLE)
        anna = document.person("@I1@")
        self.assertEqual(anna.name_parts, ("Anna", "Muster"))
        self.assertEqual(anna.event_value("BIRT", "PLAC"), "Berlin")
        self.assertEqual(document.partners_of("@I1@"), ["@I2@"])

    def test_finds_unique_grandparents_through_both_parents(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I1@ INDI\n1 NAME Child /Example/\n"
            "0 @I2@ INDI\n1 NAME Father /Example/\n"
            "0 @I3@ INDI\n1 NAME Mother /Example/\n"
            "0 @I4@ INDI\n1 NAME Shared /Ancestor/\n"
            "0 @I5@ INDI\n1 NAME Paternal /Grandparent/\n"
            "0 @I6@ INDI\n1 NAME Maternal /Grandparent/\n"
            "0 @F1@ FAM\n1 HUSB @I2@\n1 WIFE @I3@\n1 CHIL @I1@\n"
            "0 @F2@ FAM\n1 HUSB @I4@\n1 WIFE @I5@\n1 CHIL @I2@\n"
            "0 @F3@ FAM\n1 HUSB @I4@\n1 WIFE @I6@\n1 CHIL @I3@\n"
            "0 TRLR\n"
        )
        self.assertEqual(
            document.grandparents_of("@I1@"),
            ["@I4@", "@I5@", "@I6@"],
        )

    def test_builds_ancestor_levels_up_to_six_generations(self):
        records = ["0 HEAD"]
        for generation in range(1, 7):
            count = 2 ** (generation - 1)
            records.extend(f"0 @I{generation}_{index}@ INDI\n1 NAME Person{generation}_{index} /Example/" for index in range(count))
        family_id = 1
        for generation in range(1, 6):
            parent_count = 2 ** (generation - 1)
            child_count = parent_count * 2
            for index in range(parent_count):
                parent_a = f"@I{generation + 1}_{index * 2}@"
                parent_b = f"@I{generation + 1}_{index * 2 + 1}@"
                child = f"@I{generation}_{index}@"
                records.append(
                    f"0 @F{family_id}@ FAM\n1 HUSB {parent_a}\n1 WIFE {parent_b}\n1 CHIL {child}"
                )
                family_id += 1
        records.append("0 TRLR")
        document = GedcomDocument.parse("\n".join(records))

        levels = document.ancestor_levels("@I1_0@", generations=6)
        self.assertEqual([len(level) for level in levels], [1, 2, 4, 8, 16, 32])
        self.assertEqual(levels[0], ["@I1_0@"])
        levels, edges = document.ancestor_tree("@I1_0@", generations=6)
        self.assertEqual([len(generation_edges) for generation_edges in edges], [2, 4, 8, 16, 32])
        with self.assertRaises(ValueError):
            document.ancestor_levels("@I1_0@", generations=7)

    def test_keeps_pedigree_collapse_edges_distinct(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I1@ INDI\n1 NAME Child /Example/\n"
            "0 @I2@ INDI\n1 NAME Parent One /Example/\n"
            "0 @I3@ INDI\n1 NAME Parent Two /Example/\n"
            "0 @I4@ INDI\n1 NAME Shared /Ancestor/\n"
            "0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I1@\n"
            "0 @F2@ FAM\n1 WIFE @I3@\n1 CHIL @I1@\n"
            "0 @F3@ FAM\n1 HUSB @I4@\n1 CHIL @I2@\n"
            "0 @F4@ FAM\n1 WIFE @I4@\n1 CHIL @I3@\n"
            "0 TRLR\n"
        )
        levels, edges = document.ancestor_tree("@I1@", generations=3)
        self.assertEqual(levels[2], ["@I4@", "@I4@"])
        self.assertEqual(edges[1], [(0, 0), (1, 1)])

    def test_sorts_people_by_surname_then_given_name(self):
        document = GedcomDocument.parse(SAMPLE)
        people = sorted(document.persons, key=lambda person: person.sort_key)
        self.assertEqual([person.name for person in people], ["Beispiel Max", "Muster Anna"])

    def test_sorts_using_gedcom_given_and_surname_subtags(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I1@ INDI\n1 NAME Alice Marie Zephyr\n2 GIVN Alice\n2 SURN Zephyr\n"
            "0 @I2@ INDI\n1 NAME Zoe Alpha\n2 GIVN Zoe\n2 SURN Alpha\n"
            "0 TRLR\n"
        )
        people = sorted(document.persons, key=lambda person: person.sort_key)
        self.assertEqual([person.name for person in people], ["Alpha Zoe", "Zephyr Alice Marie"])
        self.assertEqual(document.person("@I1@").name_parts, ("Alice Marie", "Zephyr"))

    def test_displays_custom_married_name_after_given_and_surname(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I10@ INDI\n"
            "1 NAME Clara Rosa /Blumenau/\n"
            "2 GIVN Clara\n"
            "2 _PGVN Rosa\n"
            "2 _MIDN Rosa\n"
            "2 SURN Blumenau\n"
            "2 _MARN Talbach\n"
            "0 TRLR\n"
        )
        person = document.person("@I10@")
        self.assertEqual(person.name_parts, ("Clara Rosa", "Blumenau"))
        self.assertEqual(person.name, "Blumenau Clara Rosa (Talbach)")
        self.assertEqual(person.given_first_name, "Clara Rosa Blumenau (Talbach)")
        self.assertEqual(person.sort_key, ("blumenau", "clara rosa"))

    def test_updates_and_clears_married_name(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I10@ INDI\n"
            "1 NAME Clara /Blumenau/\n"
            "2 GIVN Clara\n"
            "2 SURN Blumenau\n"
            "2 _MARN Steinhof\n"
            "0 TRLR\n"
        )
        person = document.person("@I10@")
        self.assertEqual(person.married_name, "Steinhof")

        document.update_person(
            person, "Clara", "Blumenau", "", "", "", "", "", "Talbach"
        )
        self.assertEqual(person.married_name, "Talbach")
        name_record = person.record.first("NAME")
        self.assertEqual(name_record.first("_MARN").value, "Talbach")

        document.update_person(
            person, "Clara", "Blumenau", "", "", "", "", "", ""
        )
        self.assertEqual(person.married_name, "")
        self.assertIsNone(person.record.first("NAME").first("_MARN"))

    def test_joins_wikitree_biography_continuations(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I10@ INDI\n"
            "1 NAME Clara Rosa /Blumenau/\n"
            "1 NOTE\n"
            "2 CONT == Biography ==\n"
            "2 CONC '''Clara Rosa Blumenau''' was born in Großmusterstad\n"
            "2 CONC t, Musterkreis, Beispielland.\n"
            "2 CONT Another paragraph.\n"
            "0 TRLR\n"
        )
        self.assertEqual(
            document.person("@I10@").biography,
            "== Biography =='''Clara Rosa Blumenau''' was born in Großmusterstadt, Musterkreis, Beispielland.\n"
            "Another paragraph.",
        )

    def test_converts_html_break_tags_to_display_line_breaks(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I1@ INDI\n"
            "1 NAME Person /Example/\n"
            "1 NOTE == Biography =='''First'''<br>second<br/>third<br />fourth<BR/>\n"
            "0 TRLR\n"
        )
        self.assertEqual(
            document.person("@I1@").display_biography,
            "Biography\nFirst\nsecond\nthird\nfourth\n",
        )

    def test_converts_biography_asterisks_to_line_breaks(self):
        document = GedcomDocument.parse(
            "0 HEAD\n"
            "0 @I1@ INDI\n"
            "1 NAME Person /Example/\n"
            "1 NOTE First paragraph * second paragraph\n"
            "2 CONT * bullet point\n"
            "2 CONT Literal *test remains\n"
            "0 TRLR\n"
        )
        self.assertEqual(
            document.person("@I1@").display_biography,
            "First paragraph\n* second paragraph\n* bullet point\nLiteral *test remains",
        )

    def test_finds_http_links_without_trailing_punctuation(self):
        text = "Profil: https://example.org/wiki/Person_(A). Mehr: http://example.net/x?y=1&z=2!"
        self.assertEqual(
            [link[2] for link in find_web_links(text)],
            ["https://example.org/wiki/Person_(A)", "http://example.net/x?y=1&z=2"],
        )

    def test_add_update_delete_and_round_trip(self):
        document = GedcomDocument.parse(SAMPLE)
        added = document.create_person("Eva", "Neu", "F", "1 FEB 1920", "Bonn", "", "")
        document.update_person(added, "Eva Marie", "Neu", "F", "2 FEB 1920", "Köln", "", "")
        restored = GedcomDocument.parse(document.to_text())
        self.assertEqual(restored.person(added.xref).name, "Neu Eva Marie")
        self.assertEqual(restored.person(added.xref).event_value("BIRT", "PLAC"), "Köln")
        restored.delete_person("@I1@")
        self.assertIsNone(restored.person("@I1@"))
        self.assertEqual(restored.family("@F1@").refs("WIFE"), [])

    def test_adds_partner_and_child_with_reciprocal_family_links(self):
        document = GedcomDocument.parse(SAMPLE)
        document.add_partner("@I1@", "@I2@")
        child = document.create_person("Eva", "Muster", "F")
        document.add_child("@I1@", child.xref, "@I2@")

        family = document.family("@F1@")
        self.assertEqual(len(document.families), 1)
        self.assertEqual(family.refs("CHIL"), [child.xref])
        self.assertEqual(document.person("@I1@").record.all("FAMS")[0].value, "@F1@")
        self.assertEqual(document.person("@I2@").record.all("FAMS")[0].value, "@F1@")
        self.assertEqual(child.record.all("FAMC")[0].value, "@F1@")

    def test_child_in_family_view_uses_its_actual_family_parents(self):
        source = (
            "0 HEAD\n"
            "0 @I1@ INDI\n"
            "1 NAME Kim /Falkner/\n"
            "1 FAMC @F2@\n"
            "0 @I2@ INDI\n"
            "1 NAME Nora /Talbach/\n"
            "1 FAMS @F1@\n"
            "1 FAMS @F2@\n"
            "0 @I3@ INDI\n"
            "1 NAME Otto /Lindgruen/\n"
            "1 FAMS @F1@\n"
            "0 @F1@ FAM\n"
            "1 WIFE @I2@\n"
            "1 HUSB @I3@\n"
            "0 @I4@ INDI\n"
            "1 NAME Hugo /Falkner/\n"
            "1 FAMS @F2@\n"
            "0 @F2@ FAM\n"
            "1 HUSB @I4@\n"
            "1 WIFE @I2@\n"
            "1 CHIL @I1@\n"
            "0 TRLR\n"
        )
        document = GedcomDocument.parse(source)

        self.assertEqual(document.partners_of("@I2@"), ["@I3@", "@I4@"])
        self.assertEqual(document.children_of("@I2@"), ["@I1@"])
        self.assertEqual(document.parents_of("@I1@"), ["@I4@", "@I2@"])

    def test_sets_and_clears_marriage_date_per_partner(self):
        source = SAMPLE.replace(
            "0 @F1@ FAM",
            "0 @I3@ INDI\n1 NAME Eva /Beispiel/\n0 @F1@ FAM",
        )
        document = GedcomDocument.parse(source)
        document.add_partner("@I1@", "@I3@")
        document.set_marriage_details("@I1@", "@I2@", "12 JUN 1900", "Berlin")
        document.set_marriage_details("@I1@", "@I3@", "4 OCT 1920", "Hamburg")

        self.assertEqual(document.marriage_date("@I1@", "@I2@"), "12 JUN 1900")
        self.assertEqual(document.marriage_place("@I1@", "@I2@"), "Berlin")
        self.assertEqual(document.marriage_date("@I1@", "@I3@"), "4 OCT 1920")
        self.assertEqual(document.marriage_place("@I1@", "@I3@"), "Hamburg")
        self.assertEqual(
            document.family("@F1@").record.first("MARR").first("DATE").value,
            "12 JUN 1900",
        )
        self.assertEqual(
            document.family("@F1@").record.first("MARR").first("PLAC").value,
            "Berlin",
        )

        document.set_marriage_details("@I1@", "@I2@", "", "")
        self.assertEqual(document.marriage_date("@I1@", "@I2@"), "")
        self.assertEqual(document.marriage_place("@I1@", "@I2@"), "")
        self.assertIsNone(document.family("@F1@").record.first("MARR"))
        self.assertIsNotNone(document.person("@I2@"))

    def test_creates_family_for_new_partner_and_child(self):
        document = GedcomDocument.parse("0 HEAD\n0 TRLR\n")
        parent = document.create_person("Alex", "Beispiel", "M")
        partner = document.create_person("Sam", "Muster", "F")
        child = document.create_person("Robin", "Beispiel", "")
        document.add_partner(parent.xref, partner.xref)
        document.add_child(parent.xref, child.xref, partner.xref)

        family = document.families[0]
        self.assertEqual(family.refs("HUSB"), [parent.xref])
        self.assertEqual(family.refs("WIFE"), [partner.xref])
        self.assertEqual(family.refs("CHIL"), [child.xref])
        self.assertEqual(child.record.all("FAMC")[0].value, family.xref)

    def test_removes_child_and_partner_links_without_deleting_people(self):
        document = GedcomDocument.parse(SAMPLE)
        child = document.create_person("Eva", "Muster", "F")
        document.add_child("@I1@", child.xref, "@I2@")
        family_xref = document.families[0].xref

        document.remove_child_link("@I1@", child.xref, family_xref)
        self.assertIsNotNone(document.person(child.xref))
        self.assertEqual(document.family(family_xref).refs("CHIL"), [])
        self.assertEqual(child.record.all("FAMC"), [])
        self.assertEqual(document.partners_of("@I1@"), ["@I2@"])

        document.remove_partner("@I1@", "@I2@")
        self.assertIsNone(document.family(family_xref))
        self.assertIsNotNone(document.person("@I2@"))
        self.assertEqual(document.person("@I1@").record.all("FAMS"), [])
        self.assertEqual(document.person("@I2@").record.all("FAMS"), [])

    def test_removing_partner_keeps_children_with_selected_parent(self):
        document = GedcomDocument.parse(SAMPLE)
        child = document.create_person("Eva", "Muster", "F")
        document.add_child("@I1@", child.xref, "@I2@")
        document.remove_partner("@I1@", "@I2@")

        self.assertIsNotNone(document.person("@I2@"))
        self.assertEqual(document.partners_of("@I1@"), [])
        self.assertEqual(document.children_of("@I1@"), [child.xref])
        self.assertCountEqual(document.parents_of(child.xref), ["@I1@", "@I2@"], "beide bleiben Eltern")
        self.assertEqual(document.partners_of("@I2@"), [])
        family = next(item for item in document.families if child.xref in item.refs("CHIL"))
        self.assertFalse(family.is_couple)
        self.assertIsNone(family.record.first("MARR"))
        # erneut als Partner hinzufügen hebt die Markierung auf
        document.add_partner("@I1@", "@I2@")
        self.assertEqual(document.partners_of("@I1@"), ["@I2@"])
        self.assertTrue(family.is_couple)

    def test_removing_partner_without_children_removes_family(self):
        document = GedcomDocument.parse(SAMPLE)
        other = document.create_person("Max", "Neu", "M")
        document.add_partner("@I1@", other.xref)
        before = len(document.families)
        document.remove_partner("@I1@", other.xref)
        self.assertEqual(len(document.families), before - 1)

    def test_rejects_malformed_level_sequence(self):
        with self.assertRaises(ValueError):
            GedcomDocument.parse("0 HEAD\n2 CHAR UTF-8\n")

    def test_preserves_unknown_fields_and_windows_encoding(self):
        source = SAMPLE.replace("1 SEX M", "1 SEX M\n1 _CUSTOM Eintrag\n1 NOTE Grüße")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "familie.ged")
            with open(path, "w", encoding="cp1252") as target:
                target.write(source)
            document = GedcomDocument.load(path)
            document.save(path)
            with open(path, "r", encoding="cp1252") as saved:
                content = saved.read()
        self.assertIn("1 _CUSTOM Eintrag", content)
        self.assertIn("1 NOTE Grüße", content)

    def test_loads_utf8_and_preserves_invalid_bytes(self):
        source = SAMPLE.replace("1 SEX M", "1 SEX M\n1 NOTE Grüße")
        data = source.encode("utf-8").replace(
            "1 NOTE Grüße".encode("utf-8"),
            b"1 NOTE Gr\xc3\xbc\xc3\x9fe \x8f\x85d",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "legacy.ged")
            with open(path, "wb") as target:
                target.write(data)
            document = GedcomDocument.load(path)
            note = document.person("@I2@").record.first("NOTE")
            document.save(path)
            with open(path, "rb") as saved:
                result = saved.read()
        self.assertEqual(note.value, "Grüße \udc8f\udc85d")
        self.assertEqual(document.encoding, "utf-8")
        self.assertEqual(document.encoding_errors, "surrogateescape")
        self.assertEqual(result, data)

    def test_save_switches_to_utf8_when_encoding_lacks_a_character(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "alt.ged")
            with open(path, "wb") as target:
                target.write("0 HEAD\n1 CHAR ANSI\n2 VERS 1\n0 @I1@ INDI\n1 NAME Jürgen /Müller/\n0 TRLR\n".encode("cp1252"))
            document = GedcomDocument.load(path)
            document.update_person(document.persons[0], "Jürgen", "Wałęsa", "M", "", "", "", "")
            self.assertTrue(document.save(path))
            self.assertFalse(document.save(path))
            loaded = GedcomDocument.load(path)
            self.assertEqual("utf-8", loaded.encoding)
            self.assertEqual("Wałęsa Jürgen", loaded.persons[0].name)
            self.assertIn("1 CHAR UTF-8\n0 @I1@", loaded.to_text())
            self.assertEqual(["alt.ged"], os.listdir(directory))

    def test_failed_save_keeps_existing_file_and_document(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "alt.ged")
            original = "0 HEAD\n1 CHAR ANSI\n0 @I1@ INDI\n1 NAME Jürgen /Müller/\n0 TRLR\n".encode("cp1252")
            with open(path, "wb") as target:
                target.write(original)
            document = GedcomDocument.load(path)
            document.update_person(document.persons[0], "Jürgen", "Wałęsa", "M", "", "", "", "")
            with mock.patch("gedcom.os.replace", side_effect=PermissionError("gesperrt")):
                with self.assertRaises(PermissionError):
                    document.save(path)
            with open(path, "rb") as source:
                self.assertEqual(original, source.read())
            self.assertEqual(["alt.ged"], os.listdir(directory))
            self.assertEqual("cp1252", document.encoding)
            self.assertIn("1 CHAR ANSI", document.to_text())

    def test_keeps_death_and_marriage_without_details(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @I1@ INDI\n1 NAME A /B/\n1 DEAT Y\n0 @I2@ INDI\n1 NAME C /D/\n"
            "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR Y\n0 TRLR\n"
        )
        document.update_person(document.persons[0], "A", "B", "", "", "", "", "")
        document.set_marriage_details("@I1@", "@I2@", "", "")
        self.assertIn("1 DEAT Y\n", document.to_text())
        self.assertIn("1 MARR Y\n", document.to_text())

    def test_saves_marriage_place_without_date(self):
        document = new_document()
        first = document.create_person("A", "B", "M")
        second = document.create_person("C", "D", "F")
        document.set_marriage_details(first.xref, second.xref, "", "Berlin")
        self.assertEqual("Berlin", document.marriage_place(first.xref, second.xref))
        self.assertEqual("", document.marriage_date(first.xref, second.xref))

    def test_keeps_leading_spaces_in_text_but_not_in_other_values(self):
        text = "0 HEAD\n0 @I1@ INDI\n1 SEX  M\n1 NOTE Er wohnte\n2 CONC  in Berlin\n0 TRLR\n"
        document = GedcomDocument.parse(text)
        self.assertEqual("Er wohnte in Berlin", document.persons[0].biography)
        self.assertEqual("M", document.persons[0].sex)
        self.assertIn("2 CONC  in Berlin\n", document.to_text())

    def test_reads_biography_from_shared_note_record(self):
        text = "0 HEAD\n0 @I1@ INDI\n1 NOTE @N1@\n1 NOTE @N9@\n0 @N1@ NOTE Erste Zeile\n1 CONT Zweite Zeile\n0 TRLR\n"
        document = GedcomDocument.parse(text)
        self.assertEqual("Erste Zeile\nZweite Zeile\n\n@N9@", document.persons[0].biography)
        self.assertEqual(text, document.to_text())


if __name__ == "__main__":
    unittest.main()
