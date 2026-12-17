# SPDX-License-Identifier: MPL-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import quick


class TabTests(unittest.TestCase):
    def setUp(self):
        try:
            self.w = quick.tk.Tk()
        except quick.tk.TclError as err:
            self.skipTest(str(err))
        self.addCleanup(self.w.destroy)
        self.w.withdraw()
        self.notes = quick.Notes(self.w)
        self.first = self.notes.current()
        self.first.text.insert("1.0", "첫 메모")
        self.second = self.notes.add()
        self.second.text.insert("1.0", "두 번째")
        self.w.update()

    def test_isolation(self):
        self.first.password = "test-only"
        self.assertIsNone(self.second.password)
        if self.first.journal:
            self.assertNotEqual(self.first.journal.key, self.second.journal.key)
        self.second.text.edit_undo()
        self.assertEqual(self.first.value(), "첫 메모")
        self.assertEqual(self.second.value(), "")
        self.notes.next()
        self.assertIs(self.first, self.notes.current())

    def test_cancel_close(self):
        with patch("quick.messagebox.askyesnocancel", return_value=None):
            self.notes.close()
        self.assertEqual(len(self.notes.pages), 2)
        with patch("quick.messagebox.askyesnocancel", side_effect=[False, None]):
            self.notes.quit()
        self.assertEqual(len(self.notes.pages), 2)
        self.assertEqual(self.first.value(), "첫 메모")
        self.assertTrue(self.second.text.edit_modified())

    def test_last_tab(self):
        with patch("quick.messagebox.askyesnocancel", return_value=False):
            self.notes.close()
            self.notes.close()
        self.assertEqual(len(self.notes.pages), 1)
        self.assertEqual(self.notes.current().value(), "")

    def test_open_and_duplicate(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "파일.txt"
            path.write_text("저장본", encoding="utf-8")
            self.notes.open(path)
            self.assertEqual(self.notes.current().value(), "저장본")
            self.notes.next()
            self.notes.open(path)
            self.assertEqual(len(self.notes.pages), 3)
            with patch("quick.filedialog.asksaveasfilename", return_value=str(path)), \
                    patch("quick.messagebox.showerror"):
                self.assertFalse(self.first.save(True))
            self.assertEqual(path.read_text(encoding="utf-8"), "저장본")
            self.assertEqual(self.second.value(), "두 번째")

    def hit(self, action, editor=None):
        rail = self.notes.rail
        rail.draw()
        left, right, _ = next(box for box in rail.hitboxes
                              if box[2] == (action, editor.root if editor else None))
        return type("Point", (), {"x": (left+right)//2, "y": 22})()

    def test_rail_click(self):
        self.w.geometry("960x510+10000+10000")
        self.w.deiconify()
        self.w.update()
        rail = self.notes.rail
        x = self.hit("close", self.first)
        with patch("quick.messagebox.askyesnocancel", return_value=None):
            rail.press(x)
            rail.release(x)
        self.assertEqual(len(self.notes.pages), 2)
        self.assertIs(self.notes.current(), self.second)
        rail.press(x)
        rail.release(self.hit("close", self.second))
        self.assertEqual(len(self.notes.pages), 2)
        with patch("quick.messagebox.askyesnocancel", return_value=False):
            rail.press(x)
            rail.release(x)
        self.assertEqual(len(self.notes.pages), 1)
        self.assertIs(self.notes.current(), self.second)
        plus = self.hit("plus")
        rail.press(plus)
        rail.release(plus)
        self.assertEqual(len(self.notes.pages), 2)
        self.assertEqual(self.notes.current().value(), "")
        self.assertEqual(self.second.value(), "두 번째")

    def test_overflow(self):
        self.w.geometry("910x480+10000+10000")
        self.w.deiconify()
        self.w.update()
        for _ in range(10):
            self.notes.add()
        self.w.update()
        self.assertGreater(self.notes.rail.first, 0)
        self.hit("close", self.notes.current())
        self.notes.next()
        self.w.update()
        self.assertEqual(self.notes.rail.first, 0)
        self.hit("close", self.first)

    def test_korean_zoom_and_switch(self):
        self.w.geometry("960x510+10000+10000")
        self.w.deiconify()
        self.w.update()
        page = self.second
        page.text.focus_force()
        self.w.update()
        page.text.insert("insert", " 한글 ㅁㄴㅇ ㄱㅏ 123 🙂")
        expected = page.value()
        pos = page.text.index("insert")
        page.zoom(1)
        self.w.update()
        self.assertEqual(page.point_size, 14)
        self.assertEqual(page.text.index("insert"), pos)
        self.notes.next()
        self.notes.next()
        self.w.update()
        self.assertEqual(page.value(), expected)
        self.assertEqual(page.text.index("insert"), pos)
        page.zoom(0)
        self.assertEqual(page.point_size, 13)

    def test_keybindings(self):
        self.w.geometry("+10000+10000")
        self.w.deiconify()
        self.w.update()
        self.second.text.focus_force()
        self.w.update()
        for key, total in [("t", 3), ("n", 4), ("w", 3)]:
            self.notes.current().text.event_generate("<Control-" + key + ">")
            self.w.update()
            self.assertEqual(len(self.notes.pages), total)
        self.notes.current().text.event_generate("<Control-Tab>")
        self.w.update()
        self.assertIs(self.first, self.notes.current())
        self.assertEqual(self.second.value(), "두 번째")
