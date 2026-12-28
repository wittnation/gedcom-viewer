import os
import tempfile
import unittest
from unittest import mock

import theme


class ColorTests(unittest.TestCase):
    def tearDown(self):
        theme._dark = False

    def test_light_keeps_everything(self):
        theme._dark = False
        self.assertEqual(theme.color("#FFFFFF"), "#FFFFFF")
        self.assertEqual(theme._themed({"fill": "#ffffff", "width": 2}), {"fill": "#ffffff", "width": 2})

    def test_dark_translates_known_colors_only(self):
        theme._dark = True
        self.assertEqual(theme.color("#E8E8E8"), theme.DARK["#e8e8e8"])
        self.assertEqual(theme.color("#123456"), "#123456")
        self.assertEqual(theme.color(None), None)
        self.assertEqual(theme._themed({"fill": "#1f2937", "outline": "#94a3b8", "text": "#ffffff"}),
                         {"fill": "#e5e7eb", "outline": "#5b6575", "text": "#ffffff"})

    def test_every_dark_color_is_a_colour(self):
        for light, dark in theme.DARK.items():
            self.assertRegex(dark, r"^#[0-9a-f]{6}$", light)


class SettingsTests(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"APPDATA": folder}):
                self.assertEqual(theme.load_mode(), theme.LIGHT)
                theme.save_mode(theme.DARK_MODE)
                self.assertEqual(theme.load_mode(), theme.DARK_MODE)
                with open(theme.settings_path(), "w", encoding="utf-8") as file:
                    file.write("kaputt")
                self.assertEqual(theme.load_mode(), theme.LIGHT)

    def test_system_mode_follows_windows(self):
        with mock.patch.object(theme, "windows_dark", return_value=True):
            self.assertTrue(theme.wants_dark(theme.SYSTEM))
            self.assertFalse(theme.wants_dark(theme.LIGHT))
        self.assertTrue(theme.wants_dark(theme.DARK_MODE))


if __name__ == "__main__":
    unittest.main()
