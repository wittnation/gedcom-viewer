import re
import unittest
from datetime import date

from export import Exporter
from familybook import (ANCESTORS, DESCENDANTS, EVERYONE, TABLES, TEXT, BookOptions, FamilyBook, default_title,
                        german_date)
from gedcom import GedcomDocument

# Erfundene Familie: Kind @K@, Eltern @V@ und @M@, Großeltern @GV@ und @GM@ (Eltern von @V@).
# @V@ und @M@ sind Cousins über @GV@: @GV@ ist auch der Vater von @M@s Mutter @MM@ (Ahnenschwund).
GED = """0 HEAD
0 @K@ INDI
1 NAME Karl /Lebt/
1 BIRT
2 DATE 2001
2 PLAC Neustadt
1 FAMC @F1@
0 @V@ INDI
1 NAME Viktor /Lebt/
1 SEX M
1 BIRT
2 DATE 1950
2 PLAC Altdorf
1 DEAT
2 DATE 2020
1 FAMS @F1@
1 FAMC @F2@
0 @M@ INDI
1 NAME Maria /Rand/
1 SEX F
1 BIRT
2 DATE 1952
1 DEAT
2 DATE 2019
1 FAMS @F1@
1 FAMC @F3@
0 @GV@ INDI
1 NAME Gustav /Lebt/
1 SEX M
1 BIRT
2 DATE 1900
2 PLAC Altdorf
1 DEAT
2 DATE 1970
1 NOTE Gustav war Schmied.
1 FAMS @F2@
1 FAMS @F4@
0 @GM@ INDI
1 NAME Grete /Berg/
1 SEX F
1 DEAT
2 DATE 1960
1 FAMS @F2@
0 @MM@ INDI
1 NAME Martha /Lebt/
1 SEX F
1 DEAT
2 DATE 1990
1 FAMS @F3@
1 FAMC @F4@
0 @F1@ FAM
1 HUSB @V@
1 WIFE @M@
1 CHIL @K@
1 MARR
2 DATE 1975
2 PLAC Altdorf
0 @F2@ FAM
1 HUSB @GV@
1 WIFE @GM@
1 CHIL @V@
0 @F3@ FAM
1 WIFE @MM@
1 CHIL @M@
0 @F4@ FAM
1 HUSB @GV@
1 CHIL @MM@
0 TRLR
"""


def book(scope=ANCESTORS, hide=False, **options):
    options.setdefault("style", TABLES)
    document = GedcomDocument.parse(GED)
    return FamilyBook(Exporter(document, date(2026, 1, 1), hide), "@K@", BookOptions(scope=scope, **options))


class FamilyBookTests(unittest.TestCase):
    def test_kekule_numbers_and_pedigree_collapse(self):
        found = book(generations=4)
        self.assertEqual([(entry.number, entry.ref) for entry in found.entries],
                         [(1, "@K@"), (2, "@V@"), (3, "@M@"), (4, "@GV@"), (5, "@GM@"), (7, "@MM@")])
        gustav = found.entries[3]
        self.assertEqual(gustav.also, [14], "Gustav ist auch Vater von Martha (Nr. 7)")
        html = found.html()
        self.assertEqual(html.count('id="p4"'), 1, "die Person steht nur einmal im Buch")
        self.assertIn("Nr. 4, 14", html)
        self.assertIn('Vater von <a href="#p2">Nr. 2</a>; Vater von <a href="#p7">Nr. 7</a>', html)

    def test_order_can_be_reversed(self):
        self.assertEqual([g for g, _ in book(generations=4).generations()], [1, 2, 3])
        self.assertEqual([g for g, _ in book(generations=4, oldest_first=True).generations()], [3, 2, 1])
        html = book(generations=4, oldest_first=True).html()
        people = html[html.index('id="people"'):]
        self.assertLess(people.index('id="p4"'), people.index('id="p1"'))
        self.assertLess(people.index("3. Generation · Großeltern"), people.index("1. Generation · Hauptperson"))

    def test_descendants(self):
        document = GedcomDocument.parse(GED)
        found = FamilyBook(Exporter(document, date(2026, 1, 1)), "@GV@",
                           BookOptions(scope=DESCENDANTS, generations=4, style=TABLES))
        self.assertEqual([(entry.number, entry.ref, entry.generation) for entry in found.entries],
                         [(1, "@GV@", 1), (2, "@V@", 2), (3, "@MM@", 2), (4, "@K@", 3), (5, "@M@", 3)])
        self.assertIn("Nachfahrenliste", found.html())

    def test_everyone_has_no_list_or_chart(self):
        found = book(EVERYONE)
        self.assertEqual(len(found.entries), 6)
        self.assertNotIn("list", found.chapters())
        self.assertNotIn("chart", found.chapters())
        self.assertIsNone(found.root)

    def test_chapters_can_be_left_out(self):
        html = book(chapters={"people"}).html()
        self.assertIn('id="people"', html)
        for key in ("contents", "list", "names", "places", "statistics"):
            self.assertNotIn(f'id="{key}"', html)

    def test_indexes(self):
        html = book(generations=4).html()
        names = html[html.index('id="names"'):html.index('id="places"')]
        self.assertLess(names.index("<h3>Berg</h3>"), names.index("<h3>Lebt</h3>"))
        places = html[html.index('id="places"'):html.index('id="statistics"')]
        self.assertIn("<h3>Altdorf</h3>", places)
        self.assertIn('<p>Lebt, Viktor <a href="#p2">2</a>: * 1950, ∞ 1975</p>', places)
        self.assertIn('<p>Rand, Maria <a href="#p3">3</a>: ∞ 1975</p>', places, "die Heirat bei beiden Partnern")
        self.assertLess(places.index("Lebt, Gustav"), places.index("Lebt, Viktor"), "alphabetisch")
        self.assertIn("Gustav war Schmied.", html)

    def test_hidden_living_person(self):
        html = book(hide=True, generations=3).html()
        self.assertIn("Lebende Person", html)
        self.assertNotIn("Karl", html)
        self.assertNotIn("Neustadt", html)
        self.assertNotIn("2001", re.sub(r"<style>.*?</style>", "", html, flags=re.S))

    def test_title(self):
        document = GedcomDocument.parse(GED)
        self.assertEqual(default_title(Exporter(document, date(2026, 1, 1)), "@M@"), "Familie Rand")
        self.assertEqual(default_title(Exporter(document, date(2026, 1, 1)), None), "Familienbuch")
        html = book(title="Unsere <Familie>", author="A. B.").html()
        self.assertIn("<h1>Unsere &lt;Familie&gt;</h1>", html)
        self.assertIn("Zusammengestellt von A. B.", html)



class TextStyleTests(unittest.TestCase):
    def test_german_dates(self):
        for gedcom, german in (("9 AUG 1839", "9.8.1839"), ("OCT 1890", "Oktober 1890"), ("1839", "1839"),
                               ("ABT 1565", "(1565)"), ("EST 1700", "(1700)"), ("BEF 1645", "vor 1645"),
                               ("AFT 1700", "nach 1700"), ("BET 1600 AND 1610", "1600–1610"),
                               ("FROM 1 JAN 1900 TO 1910", "1.1.1900–1910"), ("INT 1850 (laut KB)", "1850"),
                               ("(im Krieg)", "im Krieg"), ("@#DJULIAN@ 3 MAR 1600", "3.3.1600"), ("9.8.1839", "9.8.1839")):
            self.assertEqual(german_date(gedcom), german)

    def test_descendant_entries_and_groups(self):
        document = GedcomDocument.parse(GED)
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@GV@",
                          BookOptions(scope=DESCENDANTS, generations=4, oldest_first=True)).html()
        text = html[html.index('id="people"'):html.index('id="names"')]
        self.assertIn('<span class="nr" id="p1">1.</span><b>Lebt,</b> Gustav, * 1900 Altdorf, † 1970, '
                      '∞ … Grete <b>Berg</b>, * …, † 1960; Kinder: 2–3', text)
        self.assertIn('<p class="more first">Gustav war Schmied.</p>', text)
        self.assertIn("Einziger Sohn von Gustav 1 und Grete Berg:", text)
        self.assertIn("Einzige Tochter von Gustav 1:", text)
        # gleicher Nachname wie der Elternteil: nur Vornamen; Ehepartner im Buch: Verweis statt Lebensdaten
        self.assertIn('id="p2">2.</span>Viktor, * 1950 Altdorf, † 2020, ∞ 1975 Altdorf Maria <b>Rand</b> '
                      '(<a href="#p5">5</a>); Kind: 4', text)
        self.assertIn('id="p5">5.</span><b>Rand,</b> Maria', text)
        self.assertIn('id="p4">4.</span>Karl, * 2001 Neustadt</p>', text, "Lebende: kein † …")
        self.assertLess(text.index('id="p1"'), text.index('id="p2"'))
        reverse = FamilyBook(Exporter(document, date(2026, 1, 1)), "@GV@",
                             BookOptions(scope=DESCENDANTS, generations=4, oldest_first=False)).html()
        reverse = reverse[reverse.index('id="people"'):]
        self.assertLess(reverse.index('id="p4"'), reverse.index('id="p1"'))

    def test_ancestor_entries(self):
        html = book(style=TEXT, generations=4).html()
        text = html[html.index('id="people"'):html.index('id="names"')]
        self.assertIn("I. Generation · Hauptperson", text)
        self.assertIn("III. Generation · Großeltern", text)
        self.assertIn('id="p4">4.<br>14.</span><b>Lebt,</b> Gustav', text)
        self.assertIn('Vater von <a href="#p2">2</a> und Vater von <a href="#p7">7</a>', text)
        self.assertIn('Mutter von <a href="#p1">1</a>', text)

    def test_call_name_occupation_and_several_marriages(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @A@ INDI\n1 NAME Wilhelm* Andreas /Kranich/\n1 SEX M\n1 OCCU Müller\n1 RESI\n2 PLAC Mühlheim\n"
            "1 DEAT\n1 FAMS @F1@\n1 FAMS @F2@\n0 @B@ INDI\n1 NAME Anna /Erst/\n1 FAMS @F1@\n"
            "0 @C@ INDI\n1 NAME Berta /Zweit/\n1 NAME\n1 FAMS @F2@\n0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @B@\n"
            "0 @F2@ FAM\n1 HUSB @A@\n1 WIFE @C@\n1 MARR\n2 DATE 1 MAY 1900\n2 PLAC Mühlheim\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@A@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn('<b>Kranich,</b> <span class="ruf">Wilhelm</span> Andreas, * …, Müller Mühlheim, † …, '
                      '∞ I. 1.5.1900 Mühlheim Berta <b>Zweit</b>', html)
        self.assertIn("∞ II. … Anna <b>Erst</b>", html)
        self.assertNotIn("kinderlos", html, "unbekannte Kinder sind nicht keine Kinder")

    def test_hidden_living_in_text(self):
        html = book(style=TEXT, hide=True, generations=3).html()
        self.assertNotIn("Karl", html)
        self.assertNotIn("Neustadt", html)

    def test_running_title_is_escaped(self):
        html = book(style=TEXT, title='Die "Familie" </style>').html()
        self.assertIn('content: "Die \\"Familie\\" \\3C /style>"', html)
        self.assertEqual(html.count("</style>"), 1)

    def test_biography_without_categories_and_with_gap(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @A@ INDI\n1 NAME Hans /Muster/\n1 DEAT\n1 NOTE Er war Bäcker.\n2 CONT [[Category: Muster Familie]]\n"
            "2 CONT\n2 CONT Er zog 1900 fort. [[Kategorie:Auswanderer]]\n2 CONT [[Bild:x.jpg]]\n0 TRLR\n")
        for style in (TEXT, TABLES):
            html = FamilyBook(Exporter(document, date(2026, 1, 1)), None,
                              BookOptions(scope=EVERYONE, style=style)).html()
            self.assertNotIn("ategor", html.split("<body>")[1])
            self.assertIn("Er zog 1900 fort.", html)
            self.assertIn("[[Bild:x.jpg]]", html, "nur Kategorien fallen weg")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), None, BookOptions(scope=EVERYONE)).html()
        self.assertIn('<p class="more first">Er war Bäcker.', html)
        self.assertEqual(html.count('class="more first"'), 1)

    def test_all_generations(self):
        # erfundene Linie über 30 Generationen: @P0@ ist das jüngste Kind, @P29@ der älteste Vorfahr
        lines = ["0 HEAD"]
        for index in range(30):
            lines += [f"0 @P{index}@ INDI", f"1 NAME Person{index} /Linie/", "1 SEX M", "1 DEAT"]
            if index:
                lines.append(f"1 FAMS @F{index}@")
            if index < 29:
                lines.append(f"1 FAMC @F{index + 1}@")
        for index in range(1, 30):
            lines += [f"0 @F{index}@ FAM", f"1 HUSB @P{index}@", f"1 CHIL @P{index - 1}@"]
        document = GedcomDocument.parse("\n".join(lines + ["0 TRLR", ""]))
        exporter = Exporter(document, date(2026, 1, 1))
        ahnen = FamilyBook(exporter, "@P0@", BookOptions(generations=None))
        self.assertEqual(len(ahnen.entries), 30)
        self.assertEqual(ahnen.entries[-1].number, 2 ** 29)
        self.assertIn("XXX. Generation", ahnen.html())
        self.assertEqual(len(FamilyBook(exporter, "@P0@", BookOptions(generations=12)).entries), 12)
        nachfahren = FamilyBook(exporter, "@P29@", BookOptions(scope=DESCENDANTS, generations=None))
        self.assertEqual(len(nachfahren.entries), 30)

    def test_without_biographies(self):
        for style in (TEXT, TABLES):
            html = book(style=style, generations=4, biographies=False).html()
            self.assertNotIn("Gustav war Schmied.", html)
            self.assertIn("Gustav", html)

    def test_married_name_of_daughter(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @V@ INDI\n1 NAME Otto /Alt/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMC @F1@\n1 FAMS @F2@\n"
            "0 @M@ INDI\n1 NAME Paul /Neu/\n1 SEX M\n1 DEAT\n1 FAMS @F2@\n"
            "0 @K@ INDI\n1 NAME Hans /Neu/\n1 SEX M\n1 DEAT\n1 FAMC @F2@\n"
            "0 @F1@ FAM\n1 HUSB @V@\n1 CHIL @T@\n0 @F2@ FAM\n1 HUSB @M@\n1 WIFE @T@\n1 CHIL @K@\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@V@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn('id="p2">2.</span>Erna, verh. Neu, * …', html)
        self.assertIn("Einziger Sohn von Erna 2 und Paul Neu:", html)
        names = html[html.index('id="names"'):html.index('id="places"')]
        self.assertIn('<h3>Neu</h3><p>Erna, geb. Alt <a href="#p2">Nr. 2</a></p><p>Hans', names)
        tables = FamilyBook(Exporter(document, date(2026, 1, 1)), "@V@", BookOptions(scope=DESCENDANTS, style=TABLES)).html()
        self.assertIn("<th style=\"width:110px\">Ehename</th><td>Neu</td>", tables)

    def test_name_of_stepfather_is_not_a_marriage(self):
        # Die Mutter heiratet zweimal; ihr Kind aus erster Ehe trägt später den Namen des zweiten Mannes.
        document = GedcomDocument.parse(
            "0 HEAD\n0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMS @F1@\n1 FAMS @F2@\n"
            "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @B@ INDI\n1 NAME Karl /Zweit/\n1 SEX M\n1 DEAT\n1 FAMS @F2@\n"
            "0 @K@ INDI\n1 NAME Lisa /Erst/\n2 _MARN Zweit\n1 SEX F\n1 DEAT\n1 FAMC @F1@\n"
            "0 @S@ INDI\n1 NAME Tom /Erst/\n2 _MARN Zweit\n1 SEX M\n1 DEAT\n1 FAMC @F1@\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 CHIL @K@\n1 CHIL @S@\n0 @F2@ FAM\n1 HUSB @B@\n1 WIFE @T@\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn("Erna, verh. Erst, Zweit, * …", html)
        self.assertIn('<b>Erst,</b> Lisa, später Zweit, * …', html, "unverheiratet: Name des Stiefvaters")
        self.assertIn('<b>Erst,</b> Tom, später Zweit, * …', html, "bei Männern später")
        self.assertIn("∞ I. … Paul <b>Erst</b>", html)
        self.assertIn("∞ II. … Karl <b>Zweit</b>", html)
        self.assertNotIn(" oo ", html)

    def test_marriages_in_order_of_time(self):
        # In der Datei steht die spätere Ehe zuerst; gezählt wird nach dem Datum.
        document = GedcomDocument.parse(
            "0 HEAD\n0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMS @F2@\n1 FAMS @F1@\n1 FAMS @F3@\n"
            "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 FAMS @F1@\n0 @B@ INDI\n1 NAME Karl /Zweit/\n1 SEX M\n1 FAMS @F2@\n"
            "0 @C@ INDI\n1 NAME Max /Dritt/\n1 SEX M\n1 FAMS @F3@\n0 @K@ INDI\n1 NAME Ida /Dritt/\n1 BIRT\n2 DATE 1925\n1 FAMC @F3@\n"
            "0 @F2@ FAM\n1 HUSB @B@\n1 WIFE @T@\n1 MARR\n2 DATE 3 MAY 1920\n"
            "0 @F3@ FAM\n1 HUSB @C@\n1 WIFE @T@\n1 CHIL @K@\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 MARR\n2 DATE ABT 1910\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        first, second, third = html.index("∞ I. (1910) Paul"), html.index("∞ II. 3.5.1920 Karl"), html.index("∞ III. … Max")
        self.assertLess(first, second)
        self.assertLess(second, third, "ohne Heiratsdatum zählt die Geburt des ersten Kindes")
        self.assertIn("verh. Erst, Zweit, Dritt", html)

    def test_daughter_with_stepfathers_name_who_married_later(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @K@ INDI\n1 NAME Lisa /Erst/\n2 _MARN Zweit\n1 SEX F\n1 DEAT\n1 FAMS @F1@\n1 FAMC @F0@\n"
            "0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 FAMS @F0@\n1 FAMS @F9@\n0 @B@ INDI\n1 NAME Karl /Zweit/\n1 SEX M\n1 FAMS @F9@\n"
            "0 @F0@ FAM\n1 WIFE @T@\n1 CHIL @K@\n0 @F9@ FAM\n1 HUSB @B@\n1 WIFE @T@\n"
            "0 @M@ INDI\n1 NAME Jan /Neu/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @F1@ FAM\n1 HUSB @M@\n1 WIFE @K@\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), None, BookOptions(scope=EVERYONE)).html()
        self.assertIn("Lisa, später Zweit, verh. Neu, * …", html)
        names = html[html.index('id="names"'):html.index('id="places"')]
        self.assertIn("<h3>Erst</h3><p>Lisa <a", names)
        self.assertIn("<p>Lisa, geb. Erst", names[names.index("<h3>Zweit</h3>"):])
        self.assertIn("</p><p>Lisa, geb. Erst", names[names.index("<h3>Neu</h3>"):names.index("<h3>Zweit</h3>")])

    def test_recorded_name_without_husband(self):
        # Mutter Erna: 1. Ehe Paul Erst (Vater), 2. Ehe Karl Zweit (Stiefvater)
        document = GedcomDocument.parse(
            "0 HEAD\n0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMS @F1@\n1 FAMS @F2@\n"
            "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @B@ INDI\n1 NAME Karl /Zweit/\n1 SEX M\n1 DEAT\n1 FAMS @F2@\n"
            "0 @K1@ INDI\n1 NAME Lisa /Erst/\n2 _MARN Zweit\n1 SEX F\n1 DEAT\n1 FAMC @F1@\n"
            "0 @K2@ INDI\n1 NAME Anna /Erst/\n2 _MARN Wald\n1 SEX F\n1 DEAT\n1 FAMC @F1@\n"
            "0 @K3@ INDI\n1 NAME Rosa /Alt/\n2 _MARN Erst\n1 SEX F\n1 DEAT\n1 FAMC @F1@\n"
            "0 @K4@ INDI\n1 NAME Tom /Erst/\n2 _MARN Wald\n1 SEX M\n1 DEAT\n1 FAMC @F1@\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 CHIL @K1@\n1 CHIL @K2@\n1 CHIL @K3@\n1 CHIL @K4@\n"
            "0 @F2@ FAM\n1 HUSB @B@\n1 WIFE @T@\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn("Lisa, später Zweit, * …", html, "Name des Stiefvaters")
        self.assertIn("Anna, verh. Wald, * …", html, "anderer Name, Ehemann fehlt in der Datei")
        self.assertIn("Rosa, später Erst, * …", html, "Name des Vaters")
        self.assertIn("Tom, später Wald, * …", html, "Männer nie verh.")

    def test_child_with_mothers_name_although_father_known(self):
        # Tochter Erna Alt hat mit Paul Erst (nicht verheiratet) zwei Söhne: Max trägt ihren Namen, Ben den des Vaters.
        document = GedcomDocument.parse(
            "0 HEAD\n0 @V@ INDI\n1 NAME Otto /Alt/\n1 SEX M\n1 DEAT\n1 FAMS @F0@\n"
            "0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMC @F0@\n1 FAMS @F1@\n"
            "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @K1@ INDI\n1 NAME Max /Alt/\n1 SEX M\n1 DEAT\n1 FAMC @F1@\n"
            "0 @K2@ INDI\n1 NAME Ben /Erst/\n1 SEX M\n1 DEAT\n1 FAMC @F1@\n"
            "0 @W@ INDI\n1 NAME Ida /Alt/\n1 SEX F\n1 DEAT\n1 FAMC @F0@\n1 FAMS @F2@\n"
            "0 @K3@ INDI\n1 NAME Tim /Alt/\n1 SEX M\n1 DEAT\n1 FAMC @F2@\n"
            "0 @F0@ FAM\n1 HUSB @V@\n1 CHIL @T@\n1 CHIL @W@\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 CHIL @K1@\n1 CHIL @K2@\n"
            "0 @F2@ FAM\n1 WIFE @W@\n1 CHIL @K3@\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@V@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn('</span><b>Alt,</b> Max, * …', html, "Name der Mutter, obwohl der Vater bekannt ist")
        self.assertIn('</span><b>Erst,</b> Ben, * …', html)
        self.assertIn('</span>Tim, * …', html, "kein Vater bekannt: wie bisher nur der Vorname")
        self.assertIn('</span>Erna, verh. Erst, * …', html, "Tochter des Stammvaters: Name wie der Vater")

    def test_parents_without_relationship(self):
        document = GedcomDocument.parse(
            "0 HEAD\n0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMS @F1@\n"
            "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
            "0 @K@ INDI\n1 NAME Max /Alt/\n1 SEX M\n1 DEAT\n1 FAMC @F1@\n"
            "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 CHIL @K@\n1 _NOPARTNER Y\n0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn("Erna, * …, † …, Partner: Paul <b>Erst</b>, * …, † …; Sohn: 2", html, "kein ∞ und kein verh.")
        tables = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@",
                            BookOptions(scope=DESCENDANTS, style=TABLES)).html()
        self.assertIn("Paul Erst · ohne Ehe", tables)
        self.assertIn("Einziger Sohn von Erna 1 und Paul Erst:", html, "der Vater bleibt beim Kind")
        self.assertIn("<b>Alt,</b> Max", html)

    def test_marriage_needs_record_where_file_records_marriages(self):
        # Erna war mit Hans verheiratet (MARR ohne Datum) und hat einen Sohn mit Paul, ohne Heiratseintrag.
        # Die anderen Paare der Datei haben MARR: also gilt ein Paar ohne MARR nicht als Ehe.
        people = ("0 @T@ INDI\n1 NAME Erna /Alt/\n1 SEX F\n1 DEAT\n1 FAMS @F1@\n1 FAMS @F2@\n"
                  "0 @H@ INDI\n1 NAME Hans /Wald/\n1 SEX M\n1 DEAT\n1 FAMS @F1@\n"
                  "0 @A@ INDI\n1 NAME Paul /Erst/\n1 SEX M\n1 DEAT\n1 FAMS @F2@\n"
                  "0 @K@ INDI\n1 NAME Max /Alt/\n1 SEX M\n1 DEAT\n1 FAMC @F2@\n")
        others = "".join(f"0 @M{i}@ INDI\n1 NAME M /X{i}/\n0 @W{i}@ INDI\n1 NAME W /Y{i}/\n"
                         f"0 @G{i}@ FAM\n1 HUSB @M{i}@\n1 WIFE @W{i}@\n1 MARR\n" for i in range(3))
        families = ("0 @F1@ FAM\n1 HUSB @H@\n1 WIFE @T@\n1 MARR\n"
                    "0 @F2@ FAM\n1 HUSB @A@\n1 WIFE @T@\n1 CHIL @K@\n")
        document = GedcomDocument.parse("0 HEAD\n" + people + others + families + "0 TRLR\n")
        html = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn("Erna, verh. Wald, * …, † …, ∞ … Hans <b>Wald</b>, * …, † …, Partner: Paul <b>Erst</b>", html)
        self.assertNotIn("∞ Paul", html)
        self.assertNotIn("II.", html)
        self.assertIn("Einziger Sohn von Erna 1 und Paul Erst:", html)
        tables = FamilyBook(Exporter(document, date(2026, 1, 1)), "@T@",
                            BookOptions(scope=DESCENDANTS, style=TABLES)).html()
        self.assertIn("Paul Erst · ohne Ehe", tables)

        # Trägt die Datei Heiraten kaum ein, zählt jedes Paar wie bisher als Ehe.
        lenient = GedcomDocument.parse("0 HEAD\n" + people + others.replace("1 MARR\n", "") + families + "0 TRLR\n")
        html = FamilyBook(Exporter(lenient, date(2026, 1, 1)), "@T@", BookOptions(scope=DESCENDANTS)).html()
        self.assertIn("∞ II. … Paul <b>Erst</b>", html)
        self.assertNotIn("Partner:", html)


if __name__ == "__main__":
    unittest.main()
