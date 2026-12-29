import re
import tempfile
import unittest
from pathlib import Path

from wordexport import PAGE_BREAK, word_html

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 300"><rect width="10" height="10"/></svg>'


def prepared(body):
    with tempfile.TemporaryDirectory() as folder:
        page = word_html(f"<html><head><style></style></head><body>{body}</body></html>", Path(folder))
        files = {path.name: path.read_text(encoding="utf-8") for path in Path(folder).iterdir()}
    return page, files


class WordExportTests(unittest.TestCase):
    def test_graphics_become_picture_files(self):
        page, files = prepared(f"<p>Fächer</p>{SVG}<div>{SVG.replace('1200 300', '200 100')}</div>")
        self.assertNotIn("<svg", page)
        self.assertEqual({"grafik-1.svg": SVG, "grafik-2.svg": SVG.replace("1200 300", "200 100")}, files)
        self.assertIn('<img src="grafik-1.svg" width="600" height="150">', page, "auf die Seitenbreite verkleinert")
        self.assertIn('<img src="grafik-2.svg" width="200" height="100">', page)

    def test_numbers_biography_lines_and_style(self):
        page, _files = prepared('<p class="entry"><span class="nr" id="p1">1.</span>Alt, Erna</p>'
                                '<p class="more first">Beruf\n* Bäckerin ab 1900\n  * Meisterin</p>')
        self.assertIn("1.</span><span style='mso-tab-count:1'>\t</span>Alt, Erna", page)
        self.assertIn('<p class="more first">Beruf</p><p class="more">* Bäckerin ab 1900</p>'
                      '<p class="more">* Meisterin</p>', page)
        self.assertIn("text-indent: -3.4em", page)

    def test_page_breaks(self):
        page, _files = prepared('<div class="cover">Titel</div><section class="chapter" id="a"><h2>A</h2></section>'
                                '<section class="chapter" id="people"><div class="separate"><h2>Blätter</h2>'
                                '<div class="gen">1. Generation</div><div class="person">Nr. 1</div>'
                                '<div class="person">Nr. 2</div><div class="gen">2. Generation</div>'
                                '<div class="person">Nr. 3</div></div></section>')
        self.assertEqual(2, page.count(PAGE_BREAK + '<section class="chapter"'))
        parts = re.split(re.escape(PAGE_BREAK), page.split('id="people"')[1])
        self.assertEqual(['<h2>Blätter</h2><div class="gen">1. Generation</div><div class="person">Nr. 1</div>',
                          '<div class="person">Nr. 2</div>', '<div class="gen">2. Generation</div><div class="person">Nr. 3</div>'],
                         [re.sub(r"^.*?<div class=\"separate\">|</div></section>.*$", "", part, flags=re.DOTALL)
                          for part in parts])

    def test_ordinary_person_sheets_stay_together(self):
        page, _files = prepared('<section class="chapter" id="people"><div class=""><div class="person">1</div>'
                                '<div class="person">2</div></div></section>')
        self.assertEqual(1, page.count(PAGE_BREAK))


if __name__ == "__main__":
    unittest.main()
