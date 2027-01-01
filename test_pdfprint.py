import os
import tempfile
import unittest

from pdfprint import find_browser, html_to_pdf


class FindBrowserTests(unittest.TestCase):
    def test_finds_edge_before_chrome(self):
        with tempfile.TemporaryDirectory() as root:
            for relative in (os.path.join("Google", "Chrome", "Application", "chrome.exe"),
                             os.path.join("Microsoft", "Edge", "Application", "msedge.exe")):
                path = os.path.join(root, relative)
                os.makedirs(os.path.dirname(path))
                open(path, "wb").close()
            self.assertTrue(find_browser([root]).endswith("msedge.exe"))

    def test_missing_browser(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as folder:
            page = os.path.join(folder, "a.html")
            with open(page, "w", encoding="utf-8") as file:
                file.write("<p>x</p>")
            with self.assertRaises(OSError):
                html_to_pdf(page, os.path.join(folder, "a.pdf"), browser=os.path.join(root, "fehlt.exe"))


@unittest.skipUnless(find_browser(), "kein Edge oder Chrome")
class ConvertTests(unittest.TestCase):
    def test_html_to_pdf(self):
        with tempfile.TemporaryDirectory() as folder:
            page = os.path.join(folder, "seite.html")
            with open(page, "w", encoding="utf-8") as file:
                file.write('<!DOCTYPE html><html lang="de"><meta charset="utf-8"><title>Probe</title><p>Größe ∞ †</p>')
            target = os.path.join(folder, "Ausgabe mit Leerzeichen.pdf")
            html_to_pdf(page, target)
            with open(target, "rb") as file:
                self.assertEqual(file.read(5), b"%PDF-")


if __name__ == "__main__":
    unittest.main()
