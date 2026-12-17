# SPDX-License-Identifier: MPL-2.0
import tempfile
from pathlib import Path
import sys
import unittest
if sys.platform != "win32":
    raise unittest.SkipTest("Windows desktop tests")
from unittest import TestCase
from unittest.mock import patch
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from desktop import ClosePrompt, QTimer, QApplication, Window, QSettings, Qt, QTabBar


class DesktopTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.settings = QSettings(tmp.name+"/pref.ini", QSettings.IniFormat)
        self.w = Window(self.folder, self.settings)
        self.w.move(10000,10000)
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.finish)

    def finish(self):
        for i in range(self.w.pages.count()):
            page = self.w.pages.widget(i)
            page.preedit = False
            page.document().setModified(False)
        self.w.close()
        self.app.processEvents()

    def test_close_prompt(self):
        w = self.w
        page = w.page()
        page.insertPlainText("테스트")
        with patch.object(w, "save", return_value=False) as save:
            QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), Qt.Key_Escape))
            self.assertFalse(w.confirm(0))
            for attr in ("dismiss", "cancel"):
                QTimer.singleShot(0, lambda: getattr(self.app.activeModalWidget(), attr).click())
                self.assertFalse(w.confirm(0))
            save.assert_not_called()
            QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), Qt.Key_Return))
            w.close_tab(0)
            save.assert_called_once()
            self.assertIs(page, w.page())
            self.assertTrue(page.document().isModified())
            QTimer.singleShot(0, lambda: self.app.activeModalWidget().discard.click())
            self.assertTrue(w.confirm(0))
            save.assert_called_once()

    def test_close_save_path_cancel_then_write(self):
        w = self.w
        w.page().insertPlainText("한글 원문")
        w.add()
        current = w.page()
        path = self.folder / "새 메모.txt"
        for target in ("", str(path)):
            with patch("desktop.QFileDialog.getSaveFileName", return_value=(target, "")):
                QTimer.singleShot(0, lambda: self.app.activeModalWidget().save.click())
                w.close_tab(0)
            self.assertIs(w.page(), current)
            self.assertEqual(w.pages.count(), 1 if target else 2)
            self.assertEqual(path.exists(), bool(target))
        self.assertEqual(path.read_text(encoding="utf-8-sig"), "한글 원문")

    def test_close_multiple_cancel(self):
        w = self.w
        w.page().insertPlainText("첫째")
        w.add()
        w.page().insertPlainText("둘째")
        with patch.object(ClosePrompt, "exec", side_effect=[ClosePrompt.DISCARD, 0]):
            self.assertFalse(w.close())
        self.assertEqual(w.pages.count(), 2)
        self.assertTrue(w.timer.isActive())
        self.assertEqual(w.pages.widget(0).toPlainText(), "첫째")

    def test_composition(self):
        e = self.w.page()
        def ime(pre="", commit=""):
            event = QInputMethodEvent(pre, [])
            event.setCommitString(commit)
            self.app.sendEvent(e, event)
        for p in ("ㅎ","하","한"):
            ime(p)
            self.assertEqual(e.value(),"")
            self.assertTrue(e.preedit)
        ime("ㄱ","한")
        self.assertEqual(e.value(),"한")
        ime("그")
        ime("글")
        ime("", "글")
        self.assertEqual(e.value(),"한글")
        self.assertEqual(e.textCursor().position(),2)
        ime("ㅅ")
        ime()
        self.assertEqual(e.value(),"한글")
        self.w.toggle()
        self.assertEqual(e.value(),"한글")

    def test_theme_buttons_preserve_edit(self):
        w = self.w
        ed = w.page()
        ed.insertPlainText("한글 메모")
        ed.selectAll()
        for b, dark in [(w.theme_button, True), (w.light_button, False)]:
            b.click()
            self.assertTrue(b.isChecked())
            self.assertEqual(w.dark, dark)
            self.assertEqual(ed.textCursor().selectedText(), "한글 메모")
            self.assertTrue(ed.document().isUndoAvailable())
        w.set_theme(None)
        self.assertTrue(self.settings.value("systemTheme", type=bool))
        self.assertEqual(ed.toPlainText(), "한글 메모")

    def test_theme_and_caption(self):
        w = self.w
        self.assertFalse(w.page().document().isModified())
        w.theme_button.click()
        self.assertTrue(self.settings.value("dark",type=bool))
        self.assertFalse(w.page().document().isModified())
        self.assertEqual(w.tabs.parent(),w.max_button.parent())
        self.assertLess(w.tabs.geometry().right(),w.max_button.x())
        w.max_button.click()
        self.app.processEvents()
        self.assertTrue(w.isMaximized())
        w.max_button.click()
        self.app.processEvents()
        self.assertFalse(w.isMaximized())

    def test_symbol_alignment(self):
        from desktop import SymbolButton
        from PySide6.QtCore import QPoint
        w = self.w
        w.add()
        w.tabs.setCurrentIndex(0)
        for dark in (False, True):
            if w.dark != dark:
                w.toggle()
            self.app.processEvents()
            pix = w.grab()
            image = pix.toImage()
            scale = pix.devicePixelRatio()

            def center(x, y, width, height):
                pixels = []
                for j in range(round(y*scale), round((y+height)*scale)):
                    for i in range(round(x*scale), round((x+width)*scale)):
                        light = image.pixelColor(i, j).lightness()
                        if (light > 100 if dark else light < 174):
                            pixels.append((i, j))
                self.assertTrue(pixels)
                cols, rows = zip(*pixels)
                return ((min(cols)+max(cols)+1)/(2*scale),
                        (min(rows)+max(rows)+1)/(2*scale))

            title_y = w.header.y() + w.header.height()/2
            _, doc_y = center(18, 7, 24, 32)
            self.assertAlmostEqual(doc_y, title_y, delta=1)
            for button in w.findChildren(SymbolButton):
                if not button.isVisible():
                    continue
                pt = button.mapTo(w, QPoint())
                x, y = center(pt.x(), pt.y(), button.width(), button.height())
                self.assertAlmostEqual(x, pt.x()+button.width()/2, delta=1)
                self.assertAlmostEqual(y, pt.y()+button.height()/2, delta=1)
                if pt.y() < 44:
                    self.assertAlmostEqual(y, title_y, delta=1)
            close = w.tabs.tabButton(0, QTabBar.RightSide)
            r = w.tabs.tabRect(0)
            self.assertAlmostEqual(close.x()+close.width()/2, r.width()-20, delta=2)

    def test_tabs(self):
        w=self.w
        first=w.page()
        first.insertPlainText("첫 메모")
        second=w.add()
        second.insertPlainText("두 번째")
        self.assertNotEqual(first.journal.key,second.journal.key)
        close=w.tabs.tabButton(0,QTabBar.RightSide)
        with patch.object(w,"confirm",return_value=False):
            close.click()
        self.assertEqual(w.pages.count(),2)
        self.assertIs(w.page(),second)
        with patch.object(w,"confirm",return_value=True):
            close.click()
        self.assertIs(w.page(),second)
        self.assertEqual(w.page().value(),"두 번째")
        for _ in range(10):
            w.add()
        self.app.processEvents()
        self.assertLess(w.tabs.geometry().right(),w.switch.x())
        w.step(1)
        self.assertIs(w.page(),second)

    def test_file(self):
        w=self.w
        path=self.folder/"한글.txt"
        path.write_bytes("첫 줄\r\n마지막".encode("utf-8-sig"))
        w.open(path)
        self.assertEqual(w.page().value(),"첫 줄\n마지막")
        w.page().insertPlainText("🙂")
        self.assertTrue(w.save())
        self.assertEqual(path.read_bytes(),"🙂첫 줄\r\n마지막".encode("utf-8-sig"))
        w.page().insertPlainText("저장 안 함")
        path.write_bytes(b"outside")
        with patch.object(w,"error"):
            self.assertFalse(w.save())
        self.assertEqual(path.read_bytes(),b"outside")

    def test_encrypted_export(self):
        w=self.w
        page=w.page()
        page.insertPlainText("한국어 편집")
        page.password="test-passphrase"
        with patch("desktop.snapshot",return_value=self.folder/"a.docx") as create, \
                patch.object(w,"launch") as launch:
            w.promote()
            create.assert_called_once_with("한국어 편집",password=page.password)
            launch.assert_called_once_with(self.folder/"a.docx")
        self.assertTrue(page.document().isModified())

    def test_shortcuts(self):
        w=self.w
        w.activateWindow()
        self.app.processEvents()
        QTest.keyClick(w.page(),Qt.Key_T,Qt.ControlModifier)
        self.assertEqual(w.tabs.count(),2)
        QTest.keyClick(w.page(),Qt.Key_Tab,Qt.ControlModifier)
        self.assertEqual(w.tabs.currentIndex(),0)
        QTest.keyClick(w.page(),Qt.Key_W,Qt.ControlModifier)
        self.assertEqual(w.tabs.count(),1)
