# SPDX-License-Identifier: MPL-2.0
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
from protected import Journal, unseal
from quick import Editor
from text_io import read_text, save_text


class Protection(unittest.TestCase):
    def test_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "비공개.age"
            pwd = "한글-" + secrets.token_hex(12)
            text = "비공개 문서\n시험 🙂"
            stamp = save_text(path, text, "\r\n", True, None, pwd)
            self.assertNotIn("비공개".encode(), path.read_bytes())
            self.assertEqual(read_text(path, pwd), (text, "\r\n", True))
            with self.assertRaises(ValueError):
                read_text(path, "잘못된 비밀번호")
            save_text(path, "변경", "\n", False, stamp, pwd)
            self.assertEqual(read_text(path, pwd)[0], "변경")
            data = path.read_bytes()
            path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            with self.assertRaises(ValueError):
                read_text(path, pwd)

    def test_password_dialog_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "안전한 문서.age"
            pwd = "한글" + secrets.token_hex(10)
            editor = Editor.__new__(Editor)
            editor.text, editor.status, editor.title = Mock(), Mock(), Mock()
            editor.bom, editor.newline = False, "\n"
            editor.tabs = editor.path = editor.password = editor.journal = None
            editor.value = Mock(return_value="가나다 🙂")
            with patch("quick.simpledialog.askstring", side_effect=[pwd, pwd]), \
                    patch("quick.filedialog.asksaveasfilename", return_value=str(path)):
                self.assertTrue(editor.save(True, True))
            editor.confirm = Mock(return_value=True)
            editor.replace = Mock()
            with patch("quick.simpledialog.askstring", return_value=pwd):
                editor.open(path)
            self.assertEqual(editor.replace.call_args.args[1], "가나다 🙂")
            self.assertEqual(editor.path, path)

    def test_office(self):
        from quick import snapshot
        from msoffcrypto.format.ooxml import OOXMLFile
        from msoffcrypto.exceptions import InvalidKeyError
        from docx import Document
        from io import BytesIO
        with tempfile.TemporaryDirectory() as folder:
            pwd = secrets.token_hex(12)
            text = "한글  🙂\t&\n\n끝"
            path = snapshot(text, Path(folder), pwd)
            self.assertEqual(path.suffix, ".docx")
            self.assertEqual(list(Path(folder).iterdir()), [path])
            with path.open("rb") as stream:
                doc = OOXMLFile(stream)
                with self.assertRaises(InvalidKeyError):
                    doc.load_key(password="wrong", verify_password=True)
                doc.load_key(password=pwd, verify_password=True)
                out = BytesIO()
                doc.decrypt(out, verify_integrity=True)
                self.assertEqual("\n".join(p.text for p in Document(out).paragraphs), text)

    def test_password_cancel_preserves_buffer(self):
        editor = Editor.__new__(Editor)
        editor.confirm = Mock(return_value=True)
        editor.replace = Mock()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "암호.age"
            path.write_bytes(b"sample")
            with patch("quick.ask_password", return_value=None):
                editor.open(path)
        editor.replace.assert_not_called()

    def test_no_clear_export(self):
        editor = Editor.__new__(Editor)
        editor.password = "test-only"
        editor.path = None
        editor.value, editor.status, editor.launch = Mock(return_value="테스트"), Mock(), Mock()
        with patch("quick.snapshot") as snapshot:
            editor.promote()
            snapshot.assert_called_once_with("테스트", password=editor.password)
        with patch("quick.ask_password", return_value=None), patch("quick.save_text") as save:
            self.assertFalse(editor.save(True, True))
            save.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows 복구 기능")
    def test_abrupt_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            script = """
import os,sys
from pathlib import Path
from protected import Journal
j=Journal(Path(sys.argv[1]))
j.checkpoint('첫 초안',None)
j.checkpoint('복구 한글 🙂',None)
os._exit(29)
"""
            child = subprocess.run([sys.executable, "-B", "-c", script, folder],
                                   cwd=Path(__file__).parent, timeout=15)
            self.assertEqual(child.returncode, 29)
            reader = Journal(Path(folder))
            try:
                group, = reader.available()
                self.assertEqual(len(group), 2)
                raw = group[0].read_bytes()
                self.assertNotIn("복구".encode(), raw)
                self.assertEqual(unseal(raw, None).decode(), "복구 한글 🙂")
                group[0].write_bytes(b"corrupt")
                editor = Editor.__new__(Editor)
                editor.journal, editor.confirm = reader, Mock(return_value=True)
                editor.text, editor.status, editor.replace = Mock(), Mock(), Mock()
                with patch("quick.messagebox.askyesnocancel", return_value=True):
                    editor.restore()
                self.assertEqual(editor.replace.call_args.args[1], "첫 초안")
            finally:
                reader.release()
