# SPDX-License-Identifier: MPL-2.0
"""Lightweight UTF-8 notes with an explicit handoff to LibreOffice Writer."""
import os
from pathlib import Path
import sys

# Older Windows shortcuts still invoke quick.py with a Python lacking Qt.
if __name__ == "__main__" and sys.platform == "win32":
    if sys.argv[1:2] == ["--legacy-tk"]:
        del sys.argv[1]
    else:
        try:
            from importlib.util import find_spec
            if find_spec("PySide6") is None:
                import subprocess
                runtime = Path(os.environ["LOCALAPPDATA"]) / "WriterQuick/runtime/Scripts/pythonw.exe"
                subprocess.Popen([str(runtime), "-B", str(Path(__file__).with_name("desktop.py")),
                                  *sys.argv[1:]])
                sys.exit(0)
            from desktop import main
            sys.exit(main())
        except Exception as exc:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"경량판을 열 수 없습니다.\n{exc}",
                                             "Writer 실행 오류", 0x10)
            sys.exit(1)

import tkinter as tk
import appearance as ui
from tkinter import filedialog, messagebox, simpledialog, ttk

from text_io import fingerprint, read_text, save_text, write_bytes

from documents import RICH, PLAIN, snapshot


def ask_password(confirm=False):
    password = simpledialog.askstring("암호 문서", "비밀번호를 입력하세요.", show="*")
    if password is None:
        return None
    if not password:
        messagebox.showwarning("암호 문서", "빈 비밀번호는 사용할 수 없습니다.")
        return None
    if confirm:
        again = simpledialog.askstring("비밀번호 확인", "비밀번호를 다시 입력하세요.", show="*")
        if again != password:
            if again is not None:
                messagebox.showerror("비밀번호 확인", "두 비밀번호가 일치하지 않습니다.")
            return None
    return password


class Editor:
    def __init__(self, root, tabs=None):
        self.tabs = tabs
        self.timer = None
        self.root = root
        self.path = self.stamp = self.copy = None
        self.newline, self.bom = os.linesep, False
        self.password = None
        self.journal = None
        self.worker = self.pending = None
        self.last_snapshot = None
        if sys.platform == "win32":
            from protected import Journal
            from concurrent.futures import ThreadPoolExecutor
            try:
                self.journal = Journal()
            except OSError:
                messagebox.showwarning("복구", "복구 폴더를 열 수 없습니다. 직접 저장하세요.")
        if self.journal:
            self.worker = ThreadPoolExecutor(max_workers=1)
            root.bind("<Destroy>", self.shutdown, add="+")
            self.timer = root.after(5000, self.autosave)
        if not tabs:
            root.geometry("900x620")
            root.minsize(820, 310)
        shortcuts = {}
        for label, shortcut, action in (
                ("＋ 새 탭" if tabs else "새 글", "n", tabs.add if tabs else self.new),
                ("열기", "o", tabs.open if tabs else self.open),
                ("저장", "s", self.save), ("다른 이름으로 저장", "Shift-S", lambda: self.save(True)),
                ("비밀번호 저장", "Shift-P", lambda: self.save(True, True)),
                ("복구", "Shift-R", tabs.restore if tabs else self.restore), ("찾기", "f", self.find), ("Writer로 복사 ↗", "Return", self.promote)):
            shortcuts[shortcut] = action
        ui.toolbar(self, root, shortcuts)
        if tabs:
            shortcuts.update({"t": tabs.add, "w": tabs.close, "Tab": tabs.next,
                              "Shift-Tab": lambda: tabs.next(-1)})
        self.status = tk.StringVar(value="")
        self.text = tk.Text(root, wrap="word", undo=True, maxundo=500, relief="flat",
                            padx=26, pady=20, font=(ui.FACE, 13), spacing1=2, spacing2=6, spacing3=5,
                            bg=ui.PAPER, fg=ui.INK, insertbackground=ui.ACCENT,
                            selectbackground="#cce5ff", selectforeground="#142032",
                            highlightthickness=0, borderwidth=0, insertwidth=2)
        ui.statusbar(self, root)
        scroll = ttk.Scrollbar(root, command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(fill="both", expand=True)
        self.text.bind("<<Modified>>", self.title, add="+")
        self.point_size = 13
        if sys.platform == "win32":
            from input_win import attach
            attach(self, ui.FACE)
        for sequence, step in (("<Control-equal>", 1), ("<Control-plus>", 1),
                               ("<Control-minus>", -1), ("<Control-0>", 0)):
            self.text.bind(sequence, lambda event, n=step: self.zoom(n))
        self.text.bind("<Control-MouseWheel>",
                       lambda e: self.zoom(1 if e.delta > 0 else -1))
        for key, action in shortcuts.items():
            def dispatch(event, fn=action):
                fn()
                return "break"

            sequence = f"<Control-{key}>"
            self.text.bind(sequence, dispatch)
            if not tabs:
                root.bind(sequence, dispatch)
        self.shortcuts = shortcuts
        if not tabs:
            root.protocol("WM_DELETE_WINDOW", self.close)
        self.title()
        if not tabs:
            self.text.focus_set()

    def zoom(self, delta):
        self.point_size = min(36, max(9, self.point_size + delta)) if delta else 13
        self.text.configure(font=(ui.FACE, self.point_size))
        self.text.see("insert")
        self.text.event_generate("<<ZoomChanged>>")
        return "break"

    def shutdown(self, event):
        if event.widget is self.root and self.worker:
            if self.timer:
                self.root.after_cancel(self.timer)
            self.worker.shutdown(wait=True)
            self.journal.release()

    def clear_journal(self):
        if self.journal:
            try:
                if self.pending:
                    from concurrent.futures import wait
                    wait([self.pending])
                    self.pending = None
                self.journal.clear()
            except OSError:
                self.status.set("이전 복구본 정리에 실패했습니다.")
        self.last_snapshot = None

    def close(self):
        if self.confirm():
            self.clear_journal()
            self.root.destroy()

    def autosave(self):
        try:
            if self.pending:
                if not self.pending.done():
                    return
                done, self.pending = self.pending, None
                done.result()
                self.status.set("복구본 저장됨 · 원본은 변경되지 않았습니다.")
            if self.text.edit_modified():
                value = self.value()
                if value != self.last_snapshot:
                    self.pending = self.worker.submit(self.journal.checkpoint, value, self.password)
                    self.last_snapshot = value

        except Exception:
            self.last_snapshot = None
            self.status.set("자동 복구본 저장 실패 · 직접 저장하세요.")
        finally:
            self.timer = self.root.after(5000, self.autosave)

    def restore(self, startup=False):
        from datetime import datetime
        from protected import unseal
        if not self.journal:
            messagebox.showinfo("복구", "이 버전의 자동 복구는 Windows에서 지원합니다.")
            return
        groups = self.journal.available()
        if getattr(self, "tabs", None):
            claimed = [e.journal.claim for e in self.tabs.pages.values() if e.journal]
            groups = [g for g in groups if g not in claimed]
        if not groups and not startup:
            messagebox.showinfo("복구", "저장된 복구본이 없습니다.")
        for group in groups:
            when = datetime.fromtimestamp(group[0].stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            choice = messagebox.askyesnocancel("문서 복구", f"{when} 복구본을 새 글로 열까요?")
            if choice is None:
                return
            if not choice:
                continue
            if not self.confirm():
                return
            password = None
            for item in group:
                try:
                    raw = item.read_bytes()
                    if raw.startswith(b"A") and not password:
                        password = ask_password()
                        if not password:
                            return
                    text = unseal(raw, password).decode("utf-8")
                except Exception:
                    continue
                self.replace(None, text, os.linesep, False, None, password)
                self.journal.claim = group
                self.text.edit_modified(True)
                self.status.set("복구한 글입니다. 새 파일로 저장하세요.")
                return
            messagebox.showerror("복구 실패", "비밀번호 또는 복구 파일을 확인하세요.")
            return

    def title(self, event=None):
        name = self.path.name if self.path else (
            f"메모 {self.tabs.serials[self.root]}" if self.tabs else "새 글")
        if self.password:
            name = "[암호 문서] " + name
        title = ("* " if self.text.edit_modified() else "") + name
        if self.tabs:
            self.tabs.label(self.root, title)
        else:
            self.root.title(title + " — Writer 경량판 2.3")

    def confirm(self):
        if not self.text.edit_modified():
            return True
        choice = messagebox.askyesnocancel("Writer 경량판", "현재 메모의 변경 내용을 저장할까요?")
        return choice is False or (choice is True and self.save())

    def replace(self, path, value, newline, bom, stamp, password=None):
        self.clear_journal()
        self.password = password
        self.path, self.newline, self.bom, self.stamp = path, newline, bom, stamp
        self.text.delete("1.0", "end")
        self.text.insert("1.0", value)
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.text.mark_set("insert", "1.0")
        self.status.set(str(path or "새 글"))
        self.title()

    def new(self):
        if self.confirm():
            self.replace(None, "", os.linesep, False, None)

    def open(self, name=None):
        name = name or filedialog.askopenfilename(title="문서 열기")
        if not name:
            return
        path = Path(name).absolute()
        if path.suffix.lower() in RICH:
            self.launch(path)
            return
        if not self.confirm():
            return
        try:
            if path.suffix.lower() not in PLAIN | {".age"}:
                raise ValueError("TXT, MD, LOG, AGE 또는 Writer 문서를 선택하세요.")
            stamp = fingerprint(path)
            password = ask_password() if path.suffix.lower() == ".age" else None
            if path.suffix.lower() == ".age" and not password:
                return
            data = read_text(path, password)
            if stamp != fingerprint(path):
                raise ValueError("읽는 동안 파일이 변경되었습니다.")
            self.replace(path, *data, stamp, password)
        except (OSError, ValueError) as err:
            messagebox.showerror("열기 실패", str(err))

    def value(self):
        return self.text.get("1.0", "end-1c")

    def save(self, save_as=False, protect=False):
        path = self.path
        password = self.password
        if protect:
            password = ask_password(True)
            if not password:
                return False
        if save_as or not path:
            office_first = protect or (path and path.suffix.lower() == ".docx")
            age = ("경량판 암호 메모", "*.age")
            docx = ("Word·Writer 암호 문서", "*.docx")
            name = filedialog.asksaveasfilename(
                title="비밀번호로 저장" if password else "다른 이름으로 저장",
                defaultextension=(".docx" if office_first else ".age") if password else ".txt",
                filetypes=([docx, age] if office_first else [age, docx]) if password else
                [("텍스트 문서", "*.txt"), ("마크다운", "*.md"), docx, age],
                confirmoverwrite=False)
            if not name:
                return False
            path = Path(name)
        try:
            if path.suffix.lower() in (".age", ".docx") and not password:
                password = ask_password(True)
                if not password:
                    return False
            if password and path.suffix.lower() not in (".age", ".docx"):
                raise ValueError("암호 문서는 .docx 또는 .age 확장자로 저장하세요.")
            if path.suffix.lower() not in PLAIN | {".age", ".docx"} or path.is_symlink():
                raise ValueError("일반 텍스트 파일 경로를 선택하세요.")
            if self.tabs and self.tabs.owner(path) not in (None, self):
                raise ValueError("이 파일은 다른 탭에서 편집 중입니다.")
            expected = fingerprint(path) if path.exists() else None
            if path == self.path or (expected and self.path and self.path.exists()
                                     and path.samefile(self.path)):
                expected = self.stamp
            elif expected and not messagebox.askyesno("덮어쓰기", f"{path} 파일을 바꿀까요?"):
                return False
            if path.suffix.lower() == ".docx":
                if expected and path != self.path:
                    raise ValueError("기존 Word 문서의 서식 보호를 위해 새 이름을 선택하세요.")
                from office_doc import encrypted_docx
                self.stamp = write_bytes(path, encrypted_docx(self.value(), password), expected)
            else:
                self.stamp = save_text(path, self.value(), self.newline, self.bom, expected, password)
        except (OSError, ValueError) as err:
            messagebox.showerror("저장 실패", str(err))
            return False
        self.clear_journal()
        self.password = password
        self.path = path
        self.text.edit_modified(False)
        self.title()
        self.status.set(str(path))
        return True

    def find(self):
        query = simpledialog.askstring("찾기", "찾을 내용")
        if query:
            pos = (self.text.search(query, "insert", "end", exact=True)
                   or self.text.search(query, "1.0", "end", exact=True))
            if pos:
                end = self.text.index(f"{pos}+{len(query)}c")
                self.text.tag_remove("sel", "1.0", "end")
                self.text.tag_add("sel", pos, end)
                self.text.mark_set("insert", end)
                self.text.see(pos)
            else:
                self.status.set("검색 결과가 없습니다.")

    def promote(self):
        try:
            password = getattr(self, "password", None)
            self.copy = snapshot(self.value(), password=password) if password else snapshot(self.value())
        except (OSError, ValueError) as err:
            messagebox.showerror("사본 생성 실패", str(err))
            return
        notice = "암호 DOCX · 같은 비밀번호로 여세요." if password else "ODT 사본"
        self.status.set(f"{notice} · 원본과 동기화되지 않습니다.  {self.copy}")
        self.launch(self.copy)

    def launch(self, path):
        from launcher import launch_writer
        while True:
            try:
                launch_writer(path)
                return
            except OSError as err:
                if not messagebox.askretrycancel(
                        "Writer 실행 실패", f"{err}\n{path}\n같은 문서로 다시 시도할까요?"):
                    return


class Notes:
    def __init__(self, window):
        self.window = window
        window.geometry("980x650")
        window.minsize(630, 320)
        ui.setup(window)
        self.book = ttk.Notebook(window)
        self.pages, self.serials = {}, {}
        self.rail = ui.Rail(self)
        self.book.pack(fill="both", expand=True)
        self.counter = 0
        self.focused_page = None
        self.book.bind("<<NotebookTabChanged>>", self.changed)
        self.book.bind("<Button-2>", self.middle_close)
        window.protocol("WM_DELETE_WINDOW", self.quit)
        self.add()
        for key in self.current().shortcuts:
            def dispatch(event, k=key):
                self.current().shortcuts[k]()
                return "break"
            window.bind(f"<Control-{key}>", dispatch)

    def current(self):
        return self.pages[self.book.nametowidget(self.book.select())]

    def label(self, frame, title):
        self.book.tab(frame, text=title if len(title) <= 25 else title[:12] + "…" + title[-11:])
        if frame in self.pages:
            self.rail.draw()
        if self.book.select() == str(frame):
            self.window.title(title + " — Writer 경량판 2.3")

    def changed(self, event=None):
        if self.book.select() and self.book.nametowidget(self.book.select()) in self.pages:
            editor = self.current()
            editor.title()
            if self.focused_page is not editor.root:
                self.focused_page = editor.root
                if self.window.focus_get() != editor.text:
                    editor.text.focus_set()

    def next(self, direction=1):
        self.book.select((self.book.index("current") + direction) % len(self.pages))
        self.changed()

    def add(self):
        frame = ttk.Frame(self.book)
        self.counter += 1
        self.serials[frame] = self.counter
        self.book.add(frame, padding=0)
        editor = Editor(frame, self)
        self.pages[frame] = editor
        self.book.select(frame)
        self.changed()
        return editor

    def owner(self, path):
        for editor in self.pages.values():
            if editor.path and (editor.path == path or
                                (path.exists() and editor.path.exists() and path.samefile(editor.path))):
                return editor
        return None

    def open(self, name=None):
        name = name or filedialog.askopenfilename(title="새 탭에서 열기")
        if not name:
            return
        path = Path(name).absolute()
        if path.suffix.lower() in RICH:
            self.current().launch(path)
            return
        owner = self.owner(path)
        if owner:
            self.book.select(owner.root)
            self.changed()
            return
        previous = self.current()
        reuse = not previous.path and not previous.text.edit_modified() and not previous.value()
        editor = previous if reuse else self.add()
        editor.open(path)
        if not reuse and not editor.path:
            self.remove(editor)
            self.book.select(previous.root)

    def restore(self):
        previous = self.current()
        editor = self.add()
        editor.restore()
        if not editor.text.edit_modified():
            self.remove(editor)
            self.book.select(previous.root)

    def remove(self, editor):
        editor.clear_journal()
        self.book.forget(editor.root)
        self.pages.pop(editor.root)
        self.serials.pop(editor.root)
        editor.root.destroy()

    def middle_close(self, event):
        try:
            index = self.book.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return
        self.book.select(index)
        self.close()

    def close(self, frame=None):
        prior = self.current()
        editor = self.pages.get(frame) if frame else prior
        if not editor:
            return
        if editor.text.edit_modified():
            self.book.select(editor.root)
            self.changed()
            self.window.update_idletasks()
        if editor.confirm():
            self.remove(editor)
        if not self.pages:
            self.add()
        elif prior.root in self.pages:
            self.book.select(prior.root)
        self.changed()

    def quit(self):
        for editor in list(self.pages.values()):
            if editor.text.edit_modified():
                self.book.select(editor.root)
                self.changed()
                self.window.update_idletasks()
                if not editor.confirm():
                    return
        for editor in self.pages.values():
            editor.clear_journal()
        self.window.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    notes = Notes(window)
    for filename in sys.argv[1:]:
        notes.open(filename)
    if len(sys.argv) == 1 and notes.current().journal:
        window.after(200, lambda: notes.current().restore(True)
                     if not notes.current().text.edit_modified() and not notes.current().path else None)
    window.mainloop()
