# SPDX-License-Identifier: MPL-2.0
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import quick
import launcher
from odt_export import write_odt, MIME, NS
from text_io import read_text, save_text


class TestQuick(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "notes.txt"

    def test_text(self):
        for bom in (False, True):
            for newline in ("\n", "\r", "\r\n"):
                args = ("한글\n🙂\n", newline, bom)
                save_text(self.path, *args, quick.fingerprint(self.path) if self.path.exists() else None)
                self.assertEqual(read_text(self.path), args)

    def test_invalid(self):
        for data in (b"\xff", b"\0", b"x\r\ny\n"):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                read_text(self.path)
        with self.assertRaises(ValueError):
            write_odt(self.path.with_suffix(".odt"), "bad\x01")

    def test_partial_snapshot(self):
        def interrupted(stream, text):
            stream.write(b"PK")
            raise OSError("disk full")
        with patch("odt_export.write_odt", side_effect=interrupted):
            with self.assertRaises(OSError):
                quick.snapshot("draft", self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_retry(self):
        from unittest.mock import Mock, call
        editor = quick.Editor.__new__(quick.Editor)
        editor.status = Mock()
        editor.value = Mock(return_value="draft")
        with patch("quick.snapshot", return_value=self.path) as snapshot, \
                patch("launcher.launch_writer", side_effect=[OSError(), None]) as launch, \
                patch("quick.messagebox.askretrycancel", return_value=True):
            editor.promote()
        snapshot.assert_called_once_with("draft")
        self.assertEqual(launch.call_args_list, [call(self.path), call(self.path)])

    def test_snapshot(self):
        text = "  한글 🙂 <>&  A\tB\n\n끝\n"
        first = quick.snapshot(text, self.folder)
        self.assertNotEqual(first, quick.snapshot(text, self.folder))
        with self.assertRaises(FileExistsError):
            write_odt(first, "overwrite")
        with ZipFile(first) as z:
            self.assertEqual(z.infolist()[0].filename, "mimetype")
            self.assertEqual(z.infolist()[0].compress_type, 0)
            self.assertEqual(z.read("mimetype").decode(), MIME)
            ET.fromstring(z.read("META-INF/manifest.xml"))
            root = ET.fromstring(z.read("content.xml"))
        tag = "{" + NS + "text:1.0}"
        lines = []
        for p in root.iter(tag + "p"):
            line = p.text or ""
            for child in p:
                line += ("\t" if child.tag == tag + "tab" else
                         " " * int(child.attrib[tag + "c"]))
                line += child.tail or ""
            lines.append(line)
        self.assertEqual("\n".join(lines), text)

    def test_racing_create(self):
        self.path.write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            save_text(self.path, "new", "\n", False, None)
        self.assertEqual(self.path.read_bytes(), b"other")

    def test_external_change_during_save(self):
        self.path.write_bytes(b"original")
        expected = quick.fingerprint(self.path)
        with patch("text_io.os.fsync", side_effect=lambda fd: self.path.write_bytes(b"someone else")):
            with self.assertRaises(ValueError):
                save_text(self.path, "new", "\n", False, expected)
        self.assertEqual(self.path.read_bytes(), b"someone else")

    def test_shortcuts(self):
        try:
            root = quick.tk.Tk()
        except quick.tk.TclError as err:
            self.skipTest(str(err))
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        root.geometry("+10000+10000")
        with patch.object(quick.Editor, "promote") as promote, \
                patch.object(quick.Editor, "open") as open_file, \
                patch.object(quick.Editor, "save") as save, \
                patch.object(quick.Editor, "new") as new, \
                patch.object(quick.Editor, "find") as find:
            editor = quick.Editor(root)
            editor.text.insert("1.0", "one\ntwo")
            editor.text.mark_set("insert", "1.1")
            root.update()
            editor.text.focus_force()
            root.update()
            for key in ("Return", "o", "s", "Shift-S", "n", "f"):
                editor.text.event_generate("<Control-" + key + ">")
            for fn in (promote, open_file, new, find):
                fn.assert_called_once_with()
            self.assertEqual(save.call_count, 2)
            self.assertEqual(editor.value(), "one\ntwo")
            self.assertEqual(editor.text.index("insert"), "1.1")

    def test_launch(self):
        with patch.dict(os.environ, WRITER_QUICK_SOFFICE="missing"):
            with self.assertRaises(FileNotFoundError):
                launcher.launch_writer(self.path)
        with patch("launcher.find_writer", return_value="Office Path"), \
                patch("launcher.subprocess.Popen") as popen:
            launcher.launch_writer(self.path)
            popen.assert_called_once_with(["Office Path", "--writer", str(self.path)])

    def test_editor(self):
        try:
            root = quick.tk.Tk()
        except quick.tk.TclError as err:
            self.skipTest(str(err))
        root.withdraw()
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        with patch("launcher.launch_writer") as launch:
            editor = quick.Editor(root)
            self.path.write_bytes(b"hello")
            editor.open(self.path)
            editor.text.insert("end", "  한글 🙂\n")
            self.assertEqual(editor.value(), "hello  한글 🙂\n")
            self.assertTrue(editor.save())
            editor.text.insert("end", "unsaved")
            launch.assert_not_called()
            before = self.path.read_bytes()
            with patch("quick.Path.home", return_value=self.folder):
                editor.promote()
            launch.assert_called_once_with(editor.copy)
            self.assertTrue(editor.copy.exists())
            self.assertTrue(editor.text.edit_modified())
            self.assertEqual(self.path.read_bytes(), before)
            self.path.write_bytes(b"external changes")
            with patch("quick.messagebox.showerror"):
                self.assertFalse(editor.save())
            self.assertEqual(self.path.read_bytes(), b"external changes")
            editor.open(self.folder / "document.docx")
            launch.assert_called_with(self.folder / "document.docx")
            self.assertTrue(editor.value().endswith("unsaved"))
