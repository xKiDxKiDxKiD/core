# SPDX-License-Identifier: MPL-2.0
"""Windows desktop editor. Uses Qt's input method and native system window moves."""
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
import os
from pathlib import Path
import sys

from PySide6.QtCore import Qt, QSettings, QTimer, QEvent, QSize, QPointF
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap, QTextCursor
from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QFrame, QHBoxLayout, QVBoxLayout,
    QTabBar, QStackedWidget, QPlainTextEdit, QLabel, QPushButton, QMenu, QInputDialog,
    QLineEdit, QFileDialog, QMessageBox, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter)

from documents import PLAIN, RICH, snapshot
from launcher import launch_writer
from protected import Journal, unseal
from text_io import read_text, save_text, fingerprint, write_bytes


class Draft(QPlainTextEdit):
    def __init__(self, number, folder=None):
        super().__init__()
        self.number = number
        self.path = self.stamp = self.password = self.pending = None
        self.newline, self.bom = os.linesep, False
        self.preedit = False
        self.last_revision = -1
        self.setTabStopDistance(64)
        self.setFont(QFont("맑은 고딕", 13))
        self.document().setDocumentMargin(23)
        self.document().setModified(False)
        self.setAttribute(Qt.WA_InputMethodEnabled)
        self.setCursorWidth(2)
        self.journal = Journal(folder)
        self.points = 13
        self.message = ""

    def inputMethodEvent(self, event):
        self.preedit = bool(event.preeditString())
        super().inputMethodEvent(event)

    def value(self):
        return self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")

    def commit_input(self):
        if self.preedit and self.hasFocus():
            QApplication.inputMethod().commit()
        return not self.preedit

    def zoom(self, step):
        if self.preedit:
            return
        self.points = max(9, min(36, self.points + step)) if step else 13
        self.setFont(QFont("맑은 고딕", self.points))
        self.ensureCursorVisible()
        self.window().status()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
        else:
            super().wheelEvent(event)

    def checkpoint(self, pool):
        if self.pending:
            if not self.pending.done():
                return
            result, self.pending = self.pending, None
            try:
                result.result()
            except Exception:
                self.last_revision = -1
                self.message = "복구본 저장 실패 · 직접 저장하세요"
        rev = self.document().revision()
        if self.document().isModified() and not self.preedit and rev != self.last_revision:
            self.pending = pool.submit(self.journal.checkpoint, self.value(), self.password)
            self.last_revision = rev

    def clear_recovery(self, release=False):
        if self.pending:
            wait([self.pending])
            self.pending = None
        self.last_revision = -1
        try:
            self.journal.clear()
        except OSError:
            self.message = "이전 복구본 정리 실패"
        if release:
            self.journal.release()


class TitleRow(QFrame):
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().maximize()


def row(parent, name, height, margin=0):
    frame = QFrame()
    frame.setObjectName(name)
    frame.setFixedHeight(height)
    layout = QHBoxLayout(frame)
    layout.setSpacing(0)
    layout.setContentsMargins(margin, 0, margin, 0)
    parent.addWidget(frame)
    return layout


HEADER_HEIGHT = 44
ICON_WIDTH = 36


def centered_symbol(painter, rect, symbol, font, color):
    # Center the outline, independent of Fluent's advance width and baseline.
    path = QPainterPath()
    path.addText(QPointF(0, 0), font, symbol)
    center = path.boundingRect().center()
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.width()/2 - center.x(), rect.height()/2 - center.y())
    painter.fillPath(path, color)
    painter.restore()


class SymbolButton(QPushButton):
    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        painter.drawControl(QStyle.CE_PushButton, option)
        color = option.palette.buttonText().color()
        if self.objectName() == "exit" and self.underMouse():
            color = QColor("white")
        centered_symbol(painter, self.rect(), self.text(), self.font(), color)
        painter.end()


def button(layout, label, tip, handler, kind="tool", width=ICON_WIDTH):
    btn = QPushButton(label) if kind in ("menu", "writer", "theme") else SymbolButton(label)
    btn.setObjectName(kind)
    btn.setToolTip(tip)
    btn.setAccessibleName(tip)
    btn.setFocusPolicy(Qt.NoFocus)
    btn.setFixedSize(width, HEADER_HEIGHT if kind in ("window", "exit") else 30)
    btn.clicked.connect(lambda checked=False: handler())
    layout.addWidget(btn)
    return btn


def glyph(symbol, color, *, tab=False):
    pix = QPixmap(36, 36)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    if tab:
        # Fusion places the 18px icon box one pixel above the tab center.
        painter.translate(0, 2)
    centered_symbol(painter, pix.rect(), symbol, QFont("Segoe Fluent Icons", 18), QColor(color))
    painter.end()
    return QIcon(pix)


class ClosePrompt(QDialog):
    DISCARD = 2

    def __init__(self, parent, name):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("메모 닫기")
        self.setFixedWidth(432)
        bg, fg, sub, line, soft, accent = (
            ("#24262b", "#f6f7fa", "#b6bcc7", "#444852", "#31343c", "#94c5ff")
            if parent.dark else
            ("#ffffff", "#191e29", "#576171", "#dce1e9", "#eef2f8", "#155fd0"))
        self.setStyleSheet(f"""
            QFrame#card {{background:{bg}; border:1px solid {line}; border-radius:14px;}}
            QLabel, QPushButton {{background:transparent; color:{fg}; border:none;
                font:14px "Malgun Gothic"; padding:0;}}
            QLabel#heading {{font-size:18px; font-weight:600;}}
            QLabel#hint {{font-size:13px; color:{sub};}}
            QPushButton {{border-radius:7px; border:1px solid transparent;}}
            QPushButton#cancel {{border-color:{line};}}
            QPushButton:hover {{background:{soft};}}
            QPushButton#save {{background:{accent}; color:{bg}; font-weight:600;}}
            QPushButton#save:hover {{background:{"#b9d9ff" if parent.dark else "#104ca9"};}}
            QPushButton:focus {{border:2px solid {accent};}}
            QPushButton#save:focus {{border:2px solid {accent};}}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        body = QVBoxLayout(card)
        body.setContentsMargins(24, 19, 24, 22)
        body.setSpacing(6)
        top = QHBoxLayout()
        heading = QLabel("변경 내용을 저장할까요?")
        heading.setObjectName("heading")
        top.addWidget(heading, 1)
        body.addLayout(top)

        def button(row, key, text, width, action):
            b = QPushButton(text)
            b.setObjectName(key)
            b.setFixedSize(width, 36)
            b.setAutoDefault(False)
            b.clicked.connect(action)
            row.addWidget(b)
            return b

        self.dismiss = button(top, "dismiss", "✕", 36, self.reject)
        self.dismiss.setAccessibleName("닫기")
        filename = QLabel()
        filename.setTextFormat(Qt.PlainText)
        body.addWidget(filename)
        filename.ensurePolished()
        filename.setText(filename.fontMetrics().elidedText(name, Qt.ElideMiddle, 376))
        filename.setToolTip(name)
        hint = QLabel("저장하지 않으면 변경 내용이 사라집니다.")
        hint.setObjectName("hint")
        body.addWidget(hint)
        body.addSpacing(18)
        row = QHBoxLayout()
        row.setSpacing(8)
        body.addLayout(row)
        self.discard = button(row, "discard", "저장 안 함", 94, lambda: self.done(self.DISCARD))
        row.addStretch()
        self.cancel = button(row, "cancel", "취소", 84, self.reject)
        self.save = button(row, "save", "저장", 92, self.accept)
        self.save.setDefault(True)
        self.save.setFocus()


class Window(QWidget):
    def __init__(self, folder=None, settings=None):
        super().__init__()
        self.folder = folder
        self.settings = settings or QSettings("WriterQuick", "Desktop")
        self.dark = self.settings.value("dark", False, type=bool)
        self.counter = 0
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint |
                            Qt.WindowMinMaxButtonsHint | Qt.WindowSystemMenuHint)
        self.setMinimumSize(650, 330)
        self.resize(990, 660)
        self.setObjectName("shell")
        self.main = QVBoxLayout(self)
        self.main.setContentsMargins(1, 1, 1, 1)
        self.main.setSpacing(0)
        self.header = TitleRow()
        self.header.setObjectName("title")
        self.header.setFixedHeight(HEADER_HEIGHT)
        self.main.addWidget(self.header)
        bar = QHBoxLayout(self.header)
        bar.setContentsMargins(9, 0, 0, 0)
        bar.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.ElideMiddle)
        self.tabs.setMinimumWidth(140)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setDrawBase(False)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.tabs.setFixedHeight(HEADER_HEIGHT)
        self.tabs.setIconSize(QSize(18,18))
        bar.addWidget(self.tabs)
        self.tabs.currentChanged.connect(self.changed)
        self.tabs.tabBarDoubleClicked.connect(lambda i: self.maximize() if i < 0 else None)
        self.tabs.installEventFilter(self)
        bar.addSpacing(4)
        button(bar, "\ue710", "새 탭  Ctrl+T", self.add)
        button(bar, "\ue70d", "전체 메모 목록  Alt+↓", self.list_tabs)
        bar.addStretch(1)
        self.switch = QFrame()
        self.switch.setObjectName("appearance")
        self.switch.setFixedHeight(32)
        switch = QHBoxLayout(self.switch)
        switch.setContentsMargins(3, 3, 3, 3)
        switch.setSpacing(2)
        bar.addWidget(self.switch)
        self.light_button = button(switch, "밝게", "라이트 모드", lambda: self.set_theme(False), "theme", 74)
        self.theme_button = button(switch, "어둡게", "다크 모드", lambda: self.set_theme(True), "theme", 82)
        for option in (self.light_button, self.theme_button):
            option.setFixedHeight(26)
            option.setCheckable(True)
            option.setAutoExclusive(True)
            option.setFocusPolicy(Qt.TabFocus)
        bar.addSpacing(12)
        button(bar, "\ue921", "최소화", self.showMinimized, "window", 46)
        self.max_button = button(bar, "\ue922", "최대화", self.maximize, "window", 46)
        button(bar, "\ue8bb", "닫기", self.close, "exit", 46)
        self.pages = QStackedWidget()
        self.tools = row(self.main, "tools", 44, 10)
        self.build_tools()
        self.main.addWidget(self.pages, 1)
        status = row(self.main, "status", 29, 16)
        self.pos = QLabel()
        self.message = QLabel()
        self.message.setMinimumWidth(0)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.message.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.mode = QLabel()
        status.addWidget(self.pos)
        status.addWidget(self.message,1)
        status.addSpacing(22)
        status.addWidget(self.mode)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_changed)
        if self.settings.value("systemTheme", False, type=bool):
            self.dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        self.apply_theme()
        self.add()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.checkpoint)
        self.timer.start(5000)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.MiddleButton:
            index = self.tabs.tabAt(event.position().toPoint())
            if index >= 0:
                self.close_tab(index)
                return True
        return super().eventFilter(obj, event)

    def nativeEvent(self, kind, message):
        if sys.platform == "win32" and not self.isMaximized():
            from ctypes.wintypes import MSG
            msg = MSG.from_address(int(message))
            if msg.message == 0x84:  # WM_NCHITTEST
                from ctypes import c_short
                x = c_short(msg.lParam & 65535).value
                y = c_short((msg.lParam >> 16) & 65535).value
                import ctypes
                from ctypes.wintypes import RECT, HWND
                r = RECT()
                ctypes.windll.user32.GetWindowRect(HWND(msg.hWnd), ctypes.byref(r))
                edge = round(5*self.devicePixelRatioF())
                col = 0 if x < r.left+edge else 2 if x >= r.right-edge else 1
                line = 0 if y < r.top+edge else 2 if y >= r.bottom-edge else 1
                code = ((13,12,14),(10,0,11),(16,15,17))[line][col]
                if code:
                    return True, code
        return super().nativeEvent(kind, message)

    def maximize(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange and hasattr(self, "max_button"):
            self.max_button.setText("\ue923" if self.isMaximized() else "\ue922")
            self.max_button.setToolTip("이전 크기로" if self.isMaximized() else "최대화")
        super().changeEvent(event)

    def build_tools(self):
        def action(title, key, fn, menu=None):
            act = QAction(title, self)
            if key:
                act.setShortcut(key)
            act.triggered.connect(lambda checked=False: fn())
            self.addAction(act)
            if menu:
                menu.addAction(act)

        def menu(name):
            popup = QMenu(self)
            trigger = button(self.tools, name, name, lambda: popup.exec(
                trigger.mapToGlobal(trigger.rect().bottomLeft())), "menu", 53)
            return popup

        files = menu("파일")
        edits = menu("편집")
        view = menu("보기")
        for label, key, fn in [
                ("새 탭", "Ctrl+T", self.add), ("열기", "Ctrl+O", self.open),
                ("저장", "Ctrl+S", self.save), ("다른 이름으로 저장", "Ctrl+Shift+S", lambda: self.save(True)),
                ("비밀번호 저장", "Ctrl+Shift+P", lambda: self.save(True, True)),
                ("메모 복구", "Ctrl+Shift+R", self.restore),
                ("Writer로 복사", "Ctrl+Return", self.promote),
                ("탭 닫기", "Ctrl+W", self.close_tab)]:
            action(label, key, fn, files)
        for label, seq, name in [("실행 취소","Ctrl+Z","undo"),("다시 실행","Ctrl+Y","redo"),
                                ("잘라내기","Ctrl+X","cut"),("복사","Ctrl+C","copy"),
                                ("붙여넣기","Ctrl+V","paste"),("모두 선택","Ctrl+A","selectAll")]:
            action(label, seq, lambda k=name: getattr(self.page(),k)(), edits)
        action("찾기","Ctrl+F",self.find,edits)
        for label, seq, delta in [("확대","Ctrl++",1), ("축소","Ctrl+-",-1), ("기본 크기","Ctrl+0",0)]:
            action(label, seq, lambda d=delta: self.page().zoom(d), view)
        action("자동 줄 바꿈","",self.wrap,view)
        action("다크 모드 전환","Ctrl+Shift+D",self.toggle,view)
        action("시스템 테마 따르기",None,lambda: self.set_theme(None),view)
        action("새 탭","Ctrl+N",self.add)
        action("다음 탭","Ctrl+Tab",lambda: self.step(1))
        action("이전 탭","Ctrl+Shift+Tab",lambda: self.step(-1))
        action("탭 목록","Alt+Down",self.list_tabs)
        action("확대","Ctrl+=",lambda: self.page().zoom(1))
        self.tools.addSpacing(18)
        for symbol, hint, fn in [
                ("\ue74e","저장  Ctrl+S",self.save),
                ("\ue72e","비밀번호 저장  Ctrl+Shift+P",lambda: self.save(True,True)),
                ("\ue7a7","실행 취소  Ctrl+Z",lambda: self.page().undo()),
                ("\ue7a6","다시 실행  Ctrl+Y",lambda: self.page().redo()),
                ("\ue721","찾기  Ctrl+F",self.find)]:
            button(self.tools,symbol,hint,fn)
        self.tools.addStretch(1)
        button(self.tools,"Writer로 복사  ↗","Writer로 복사  Ctrl+Enter",self.promote,"writer",122)


    def toggle(self):
        self.set_theme(not self.dark)

    def system_changed(self, scheme):
        if self.settings.value("systemTheme", False, type=bool):
            self.dark = scheme == Qt.ColorScheme.Dark
            self.apply_theme()

    def set_theme(self, dark):
        if not self.page().commit_input():
            self.apply_theme()
            return
        self.settings.setValue("systemTheme",dark is None)
        self.dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark if dark is None else dark
        self.settings.setValue("dark",self.dark)
        self.settings.sync()
        self.apply_theme()

    def apply_theme(self):
        bar, paper, ink, muted, hover, line, blue, select = (
            ("#191b20","#23252a","#f0f1f4","#b5b9c4","#393d46","#40434b","#90c6ff","#30557d")
            if self.dark else
            ("#eff1f5","#ffffff","#1a2331","#586475","#dae3ef","#e1e5ec","#136cb7","#cce6ff"))
        for b, enabled, symbol in [(self.light_button, not self.dark, "\ue706"),
                                   (self.theme_button, self.dark, "\ue708")]:
            b.setChecked(enabled)
            b.setIcon(glyph(symbol, blue if enabled else muted))
            b.setIconSize(QSize(16,16))
        self.theme_button.setToolTip("다크 모드 전환  Ctrl+Shift+D")
        self.setWindowIcon(glyph("\ue70b",blue))
        self.setStyleSheet(f"""
            QWidget#shell {{background:{bar}; border:1px solid {line};}}
            QFrame#title, QFrame#status {{background:{bar};}}
            QFrame#status {{border-top:1px solid {line};}}
            QFrame#tools {{background:{paper};border-bottom:1px solid {line};}}
            QLabel {{color:{muted};font:9pt '맑은 고딕';background:transparent;}}
            QPlainTextEdit {{border:none;background:{paper};color:{ink};
                            selection-color:{ink};selection-background-color:{select};}}
            QTabBar {{background:transparent;border:0;}}
            QTabBar::tab {{color:{muted}; background:transparent; padding:0px 6px 4px 10px;
                           min-width:110px;max-width:200px;height:36px;margin-top:4px;
                           margin-right:2px;border-top-left-radius:9px;border-top-right-radius:9px;}}
            QTabBar::tab:hover {{background:{hover};}}
            QTabBar::tab:selected {{background:{paper};color:{ink};}}
            QPushButton {{font:11pt 'Segoe Fluent Icons';color:{ink};
                          background:transparent;border:none;border-radius:5px;}}
            QPushButton#menu, QPushButton#writer {{font:10pt '맑은 고딕';}}
            QPushButton#writer {{color:{blue};background:{bar};border-radius:8px;}}
            QFrame#appearance {{background:{line};border-radius:10px;}}
            QPushButton#theme {{font:9pt '맑은 고딕';color:{muted};border-radius:7px;}}
            QPushButton#theme:checked {{background:{paper};color:{blue};font-weight:600;}}
            QPushButton#theme:focus {{border:1px solid {blue};}}
            QPushButton#theme:!checked:hover, QPushButton#writer:hover {{background:{hover};}}
            QPushButton#window, QPushButton#exit {{font:9pt 'Segoe Fluent Icons';border-radius:0;}}
            QPushButton#tabClose {{margin:0 6px;font:8pt 'Segoe Fluent Icons';color:{muted};}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:pressed {{background:{select};}}
            QPushButton#exit:hover {{background:#c42b1c;color:white;}}
            QMenu {{background:{paper};color:{ink};border:1px solid {line};padding:4px;}}
            QMenu::item {{padding:7px 22px;}}
            QMenu::item:selected {{background:{hover};border-radius:4px;}}
            QScrollBar:vertical {{background:{paper};width:10px;}}
            QScrollBar::handle:vertical {{background:{muted};min-height:28px;margin:2px;border-radius:3px;}}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{background:transparent;}}
        """)
        self.doc_icon = glyph("\ue8a5", blue, tab=True)
        self.lock_icon = glyph("\ue72e", blue, tab=True)
        for i in range(self.pages.count()):
            self.label(self.pages.widget(i))

    def page(self):
        return self.pages.currentWidget()

    def changed(self, i):
        if 0 <= i < self.pages.count():
            self.pages.setCurrentIndex(i)
            editor = self.page()
            self.label(editor)
            editor.setFocus()
            self.status()

    def label(self, editor):
        index = self.pages.indexOf(editor)
        if index < 0 or index >= self.tabs.count():
            return
        name = editor.path.name if editor.path else f"메모 {editor.number}"
        if editor.document().isModified():
            name += "  •"
        self.tabs.setTabText(index, name.replace("&","&&"))
        self.tabs.setTabToolTip(index, str(editor.path or name))
        self.tabs.setTabIcon(index, self.lock_icon if editor.password else self.doc_icon)
        if self.page() is editor:
            self.setWindowTitle(name + " — Writer 경량판 3.3")

    def status(self):
        ed = self.page()
        if ed is None:
            return
        c = ed.textCursor()
        self.pos.setText(f"{c.blockNumber()+1}행, {c.positionInBlock()+1}열      "
                         f"{ed.document().characterCount()-1:,}자")
        self.mode.setText(f"{round(100*ed.points/13)}%     " + ("암호 문서" if ed.password else "UTF-8"))
        self.message.setText(ed.message)
        self.message.setToolTip(ed.message)

    def add(self):
        self.counter += 1
        editor = Draft(self.counter, self.folder)
        i = self.pages.addWidget(editor)
        self.tabs.addTab(self.doc_icon, f"메모 {editor.number}")
        close = SymbolButton("\ue8bb")
        close.setObjectName("tabClose")
        close.setFixedSize(38,26)
        close.setToolTip("탭 닫기  Ctrl+W")
        close.setAccessibleName("탭 닫기")
        close.setFocusPolicy(Qt.NoFocus)
        close.clicked.connect(lambda: self.close_tab(self.pages.indexOf(editor)))
        self.tabs.setTabButton(i,QTabBar.RightSide,close)
        editor.document().modificationChanged.connect(lambda: self.label(editor))
        editor.cursorPositionChanged.connect(self.status)
        editor.textChanged.connect(self.status)
        self.tabs.setCurrentIndex(i)
        self.changed(i)
        return editor

    def list_tabs(self):
        menu = QMenu(self)
        for i in range(self.tabs.count()):
            menu.addAction(self.tabs.tabText(i),lambda idx=i:self.tabs.setCurrentIndex(idx))
        menu.exec(self.header.mapToGlobal(self.header.rect().bottomLeft()))
        menu.deleteLater()

    def step(self, delta):
        if not self.page().commit_input():
            return
        self.tabs.setCurrentIndex((self.tabs.currentIndex()+delta)%self.tabs.count())

    def wrap(self):
        ed = self.page()
        ed.setLineWrapMode(ed.NoWrap if ed.lineWrapMode()==ed.WidgetWidth else ed.WidgetWidth)

    def find(self):
        ed = self.page()
        if not ed.commit_input():
            return
        query, ok = QInputDialog.getText(self, "찾기", "찾을 내용")
        if ok and query and not ed.find(query):
            old = ed.textCursor()
            ed.moveCursor(QTextCursor.Start)
            if not ed.find(query):
                ed.setTextCursor(old)
                ed.message = "일치하는 내용이 없습니다."
                self.status()

    def ask(self, confirm=False):
        def prompt(msg):
            box = QInputDialog(self)
            box.setWindowTitle("암호 문서")
            box.setLabelText(msg)
            box.setTextEchoMode(QLineEdit.Password)
            box.setOkButtonText("확인")
            box.setCancelButtonText("취소")
            return box.textValue() if box.exec() else None
        value = prompt("비밀번호를 입력하세요.")
        if value == "":
            self.error("빈 비밀번호는 사용할 수 없습니다.")
        if value and confirm:
            again = prompt("비밀번호를 다시 입력하세요.")
            if again != value:
                if again is not None:
                    self.error("두 비밀번호가 다릅니다.")
                return None
        return value

    def error(self, text):
        QMessageBox.warning(self, "Writer 경량판", str(text))

    def owner(self, path):
        for i in range(self.pages.count()):
            ed = self.pages.widget(i)
            if ed.path and (ed.path==path or (ed.path.exists() and path.exists() and ed.path.samefile(path))):
                return ed
        return None

    def open(self, filename=None):
        if not self.page().commit_input():
            return
        name = filename or QFileDialog.getOpenFileName(self, "문서 열기")[0]
        if not name:
            return
        path = Path(name).absolute()
        if path.suffix.lower() in RICH:
            self.launch(path)
            return
        try:
            ed = self.owner(path)
            if ed:
                self.tabs.setCurrentIndex(self.pages.indexOf(ed))
                return
            if path.suffix.lower() not in PLAIN | {".age"}:
                raise ValueError("텍스트 파일, 암호 메모 또는 Writer 문서를 선택하세요.")
            stamp = fingerprint(path)
            password = None
            if path.suffix.lower() == ".age":
                password = self.ask()
                if not password:
                    return
            text, newline, bom = read_text(path, password)
            if stamp != fingerprint(path):
                raise ValueError("읽는 동안 문서가 바뀌었습니다.")
            ed = self.page()
            if ed.path or ed.document().isModified() or not ed.document().isEmpty():
                ed = self.add()
            ed.path, ed.stamp, ed.password = path, stamp, password
            ed.newline, ed.bom = newline, bom
            ed.setPlainText(text)
            ed.document().setModified(False)
            self.label(ed)
            self.status()
        except (OSError, ValueError) as exc:
            self.error(exc)

    def save(self, save_as=False, protect=False):
        ed = self.page()
        if not ed.commit_input():
            return False
        pwd = self.ask(True) if protect else ed.password
        if protect and not pwd:
            return False
        path = ed.path
        if save_as or not path:
            docx, age = "Word·Writer 암호 문서 (*.docx)", "경량판 암호 메모 (*.age)"
            filters = [docx,age] if protect or (path and path.suffix.lower()==".docx") else [age,docx]
            if not pwd:
                filters = ["텍스트 문서 (*.txt)", "마크다운 (*.md)"] + filters
            name, selected = QFileDialog.getSaveFileName(self, "비밀번호 저장" if pwd else "다른 이름으로 저장",
                "", ";;".join(filters),options=QFileDialog.DontConfirmOverwrite)
            if not name:
                return False
            path = Path(name)
            if not path.suffix:
                path = path.with_suffix(selected.split("*")[-1].rstrip(")"))
        try:
            ext = path.suffix.lower()
            if ext in (".age",".docx") and not pwd:
                pwd = self.ask(True)
                if not pwd:
                    return False
            if pwd and ext not in (".age",".docx"):
                raise ValueError("암호 문서는 .age 또는 .docx로 저장하세요.")
            if path.is_symlink() or ext not in PLAIN | {".age",".docx"}:
                raise ValueError("다른 저장 경로를 선택하세요.")
            if self.owner(path) not in (None,ed):
                raise ValueError("다른 탭에서 이미 편집 중입니다.")
            expected = ed.stamp if path == ed.path else None
            if path != ed.path and path.exists():
                if ext == ".docx":
                    raise ValueError("기존 Word 문서의 서식 보호를 위해 새 이름을 선택하세요.")
                expected = fingerprint(path)
                if QMessageBox.question(self,"덮어쓰기",f"{path.name} 파일을 바꿀까요?",
                        QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                    return False
            if ext==".docx":
                from office_doc import encrypted_docx
                stamp = write_bytes(path,encrypted_docx(ed.value(),pwd),expected)
            else:
                stamp = save_text(path,ed.value(),ed.newline,ed.bom,expected,pwd)
        except (ValueError,OSError) as exc:
            self.error(exc)
            return False
        ed.path, ed.password, ed.stamp = path, pwd, stamp
        ed.message = "저장됨"
        ed.clear_recovery()
        ed.document().setModified(False)
        self.label(ed)
        self.status()
        return True

    def promote(self):
        ed = self.page()
        if not ed.commit_input():
            return
        try:
            path = snapshot(ed.value(), password=ed.password)
        except (ValueError, OSError) as exc:
            self.error(exc)
            return
        ed.message = ("같은 암호 사용 · " if ed.password else "") + "독립 사본 " + path.name
        self.status()
        self.launch(path)

    def launch(self, path):
        while True:
            try:
                launch_writer(path)
                return
            except OSError as exc:
                if QMessageBox.warning(self,"Writer 실행 실패",f"{exc}\n{path}",
                        QMessageBox.Retry|QMessageBox.Cancel)!=QMessageBox.Retry:
                    return

    def checkpoint(self):
        for i in range(self.pages.count()):
            self.pages.widget(i).checkpoint(self.pool)
        self.status()

    def restore(self, startup=False):
        try:
            groups = self.page().journal.available()
        except OSError as exc:
            self.error(exc)
            return
        claims = [self.pages.widget(i).journal.claim for i in range(self.pages.count())]
        groups = [g for g in groups if g not in claims]
        if not groups and not startup:
            QMessageBox.information(self, "메모 복구", "사용 가능한 복구본이 없습니다.")
        for group in groups:
            try:
                when = datetime.fromtimestamp(group[0].stat().st_mtime).strftime("%m월 %d일 %H:%M")
            except OSError:
                continue
            answer = QMessageBox.question(self,"메모 복구",f"{when} 복구본을 새 탭에서 열까요?",
                                          QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel)
            if answer == QMessageBox.Cancel:
                return
            if answer != QMessageBox.Yes:
                continue
            password = None
            for item in group:
                try:
                    raw = item.read_bytes()
                    if raw.startswith(b"A") and not password:
                        password = self.ask()
                        if not password:
                            return
                    text = unseal(raw,password).decode("utf-8")
                except Exception:
                    continue
                page = self.add()
                page.password = password
                page.journal.claim = group
                page.setPlainText(text)
                page.document().setModified(True)
                page.message = "복구한 메모 · 새 파일로 저장하세요"
                self.label(page)
                self.status()
                break
            else:
                self.error("비밀번호 또는 복구 파일을 확인하세요.")

    def confirm(self, i):
        page = self.pages.widget(i)
        if not page.commit_input():
            return False
        if not page.document().isModified():
            return True
        self.tabs.setCurrentIndex(i)
        prompt = ClosePrompt(self, page.path.name if page.path else f"메모 {page.number}")
        result = prompt.exec()
        prompt.deleteLater()
        return result == ClosePrompt.DISCARD or (result == QDialog.Accepted and self.save())

    def close_tab(self, i=None):
        prior = self.page()
        if i is None:
            i = self.tabs.currentIndex()
        if i < 0:
            return
        if not self.confirm(i):
            self.tabs.setCurrentIndex(self.pages.indexOf(prior))
            return
        page = self.pages.widget(i)
        self.tabs.blockSignals(True)
        self.pages.removeWidget(page)
        self.tabs.removeTab(i)
        self.tabs.blockSignals(False)
        page.clear_recovery(True)
        page.deleteLater()
        if not self.tabs.count():
            self.add()
        else:
            if page is not prior:
                self.tabs.setCurrentIndex(self.pages.indexOf(prior))
            self.changed(self.tabs.currentIndex())

    def closeEvent(self, event):
        if any(not self.confirm(i) for i in range(self.tabs.count())):
            event.ignore()
            return
        self.timer.stop()
        for i in range(self.pages.count()):
            self.pages.widget(i).clear_recovery(True)
        self.pool.shutdown(wait=True)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("맑은 고딕",10))
    from PySide6.QtCore import QTranslator, QLibraryInfo
    language = QTranslator(app)
    if language.load("qtbase_ko", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(language)
    window = Window()
    window.show()
    for name in sys.argv[1:]:
        window.open(name)
    if len(sys.argv)==1:
        QTimer.singleShot(0,lambda:window.restore(True))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
