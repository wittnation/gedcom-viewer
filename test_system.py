import os
import unittest
from types import SimpleNamespace
from unittest import mock

import system


class SystemTests(unittest.TestCase):
    def test_wheel_direction_on_windows_and_linux(self):
        self.assertTrue(system.wheel_up(SimpleNamespace(delta=120, num="??")))
        self.assertFalse(system.wheel_up(SimpleNamespace(delta=-120, num="??")))
        self.assertTrue(system.wheel_up(SimpleNamespace(delta=0, num=4)))
        self.assertFalse(system.wheel_up(SimpleNamespace(delta=0, num=5)))

    def test_binds_all_wheel_events(self):
        bound = []
        widget = SimpleNamespace(bind=lambda sequence, handler: bound.append(sequence))
        with mock.patch.object(system, "WINDOWS", False):
            system.bind_wheel(widget, print, "Shift-")
        self.assertEqual(["<Shift-MouseWheel>", "<Shift-Button-4>", "<Shift-Button-5>"], bound)
        bound.clear()
        with mock.patch.object(system, "WINDOWS", True):
            system.bind_wheel(widget, print)
        self.assertEqual(["<MouseWheel>"], bound, "Windows: Seitentasten der Maus nicht")

    def test_config_folder(self):
        with mock.patch.dict(os.environ, {"APPDATA": "C:\\Daten"}):
            self.assertEqual("C:\\Daten", system.config_folder())
        with mock.patch.dict(os.environ, {"APPDATA": "", "XDG_CONFIG_HOME": "/home/a/.cfg"}), \
                mock.patch.object(system, "WINDOWS", False):
            self.assertEqual("/home/a/.cfg", system.config_folder())
        with mock.patch.dict(os.environ, {"APPDATA": "", "XDG_CONFIG_HOME": ""}), \
                mock.patch.object(system, "WINDOWS", False), mock.patch("os.path.expanduser", return_value="/home/a"):
            self.assertEqual(os.path.join("/home/a", ".config"), system.config_folder())

    def test_open_path_on_linux(self):
        with mock.patch.object(system, "WINDOWS", False), mock.patch.object(system.sys, "platform", "linux"), \
                mock.patch.object(system.subprocess, "Popen") as popen:
            system.open_path("/home/a/buch.pdf")
        self.assertEqual(["xdg-open", "/home/a/buch.pdf"], popen.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
