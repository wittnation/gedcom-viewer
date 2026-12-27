import csv
import io
import unittest
import xml.etree.ElementTree as ElementTree
from datetime import date

from checks import CONFLICT
from export import HIDDEN_NAME, Exporter, csv_text, html_page, list_body
from gedcom import GedcomDocument

TODAY = date(2026, 12, 27)
SOURCE = """0 HEAD
0 @I1@ INDI
1 NAME Lena <b> /Probe & Co/
1 SEX F
1 BIRT
2 DATE 5 MAY 1990
2 PLAC Geheimort
0 @I2@ INDI
1 NAME Karl /Probe/
1 SEX M
1 BIRT
2 DATE 12 DEC 1900
2 PLAC Berlin
1 DEAT
2 DATE 1 JAN 1980
1 NOTE Siehe https://example.org/a?b=1&c=2 <script>alert(1)</script>
0 @I3@ INDI
1 NAME Uralt /Probe/
0 @I4@ INDI
1 NAME Unklar /Person/
0 @F1@ FAM
1 HUSB @I2@
1 WIFE @I4@
1 CHIL @I1@
1 MARR
2 DATE 1 JUN 1925
0 @F2@ FAM
1 HUSB @I3@
1 CHIL @I2@
0 TRLR
"""


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.document = GedcomDocument.parse(SOURCE)
        self.open = Exporter(self.document, TODAY)
        self.safe = Exporter(self.document, TODAY, hide_living=True)

    def test_estimates_who_is_living(self):
        self.assertEqual([True, False, False, True], [self.safe.is_living(f"@I{number}@") for number in (1, 2, 3, 4)])

    def test_person_page_escapes_content_and_links(self):
        _title, body = self.open.person_page("@I2@")
        page = html_page(*self.open.person_page("@I1@"), TODAY)
        self.assertIn("Lena &lt;b&gt; Probe &amp; Co", page)
        self.assertNotIn("<script>", page + body)
        self.assertIn('<a href="https://example.org/a?b=1&amp;c=2">', body)
        self.assertIn("1 JUN 1925", body)

    def test_hides_living_people_everywhere(self):
        pages = [self.safe.person_page("@I1@"), self.safe.person_page("@I2@"), self.safe.ancestor_page("@I1@", 6),
                 self.safe.relationship_page("@I1@", "@I3@"), self.safe.relationship_page("@I3@", "@I4@")]
        pages += [self.safe.descendant_page("@I1@", 5), self.safe.descendant_page("@I3@", 5), self.safe.statistics_page()]
        for columns_and_rows in (self.safe.birthday_list(0, True), self.safe.people_list(), self.safe.statistics_list()):
            title, columns, rows, note = columns_and_rows
            pages.append((title, list_body(columns, rows, note)))
        for title, body in pages:
            with self.subTest(title=title):
                for secret in ("Lena", "Geheimort", "1990", "Unklar", "1925"):
                    self.assertNotIn(secret, title + body)
        self.assertIn(HIDDEN_NAME, pages[2][1])
        self.assertEqual("2 lebende Personen weggelassen", self.safe.people_list()[3])

    def test_ancestor_tree_is_valid_svg_with_all_generations(self):
        _title, svg = self.open.ancestor_page("@I1@", 6)
        root = ElementTree.fromstring(svg)
        self.assertEqual(4, len(root.findall("{http://www.w3.org/2000/svg}rect")))
        self.assertEqual(3, len(root.findall("{http://www.w3.org/2000/svg}path")))
        self.assertNotIn("Uralt", self.open.ancestor_page("@I1@", 2)[1])

    def test_descendants_as_drawing_or_numbered_list(self):
        title, body = self.open.descendant_page("@I3@", 5)
        self.assertEqual("Nachfahren von Uralt Probe", title)
        root = ElementTree.fromstring(body[body.index("<svg"):])
        self.assertEqual(3, len(root.findall("{http://www.w3.org/2000/svg}rect")))
        self.assertIn("⚭ Unklar Person", body)
        lines = ["0 HEAD", "0 @P@ INDI", "1 NAME Stamm /X/", "0 @F@ FAM", "1 HUSB @P@"]
        lines += [f"1 CHIL @C{number}@" for number in range(40)]
        lines += [text for number in range(40) for text in (f"0 @C{number}@ INDI", f"1 NAME Kind{number} <b> /X/")]
        body = Exporter(GedcomDocument.parse("\n".join(lines)), TODAY).descendant_page("@P@", 5)[1]
        self.assertNotIn("<svg", body)
        self.assertIn(">40. <b>Kind39 &lt;b&gt; X</b>", body)

    def test_lists_and_csv(self):
        title, columns, rows, _note = self.open.birthday_list(5, True)
        self.assertEqual(("Geburtstage im Mai", [["5. Mai", "Lena <b> Probe & Co", 1990, "wurde 36"]]), (title, rows))
        table = list(csv.reader(io.StringIO(csv_text(("A", "B"), [["=1+1", 'x;"y"'], [3, "ä"]])), delimiter=";"))
        self.assertEqual([["A", "B"], ["'=1+1", 'x;"y"'], ["3", "ä"]], table)
        self.assertEqual([], [row for row in self.open.issue_list(CONFLICT)[2] if "Karl" in row[0] and "Tod" in row[1]])

    def test_print_page_opens_print_dialog_only_on_request(self):
        self.assertIn("print()", html_page("T", "", TODAY, print_now=True))
        self.assertNotIn("print()", html_page("T", "", TODAY))


if __name__ == "__main__":
    unittest.main()
