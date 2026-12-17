# SPDX-License-Identifier: MPL-2.0
"""Lightweight UTF-8 notes with an explicit handoff to LibreOffice Writer."""
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from text_io import fingerprint, read_text, save_text

RICH = {".odt", ".docx", ".doc", ".rtf", ".ott", ".fodt"}
PLAIN = {".txt", ".md", ".log", ".text", ""}


def snapshot(text, directory=None):
    from odt_export import write_odt
    from datetime import datetime
    from uuid import uuid4
    directory = directory or Path.home() / "Writer Quick"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / (datetime.now().strftime("Note-%Y%m%d-%H%M%S-")
                        + uuid4().hex[:10] + ".odt")
    import tempfile
    temp = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    try:
        with temp:
            write_odt(temp, text)
            temp.flush()
            os.fsync(temp.fileno())
        if os.name == "nt":
            os.rename(temp.name, path)
        else:
            os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return path


class Editor:
    def __init__(self, root):
        self.root = root
        self.path = self.stamp = self.copy = None
        self.newline, self.bom = os.linesep, False
        root.geometry("840x620")
        root.minsize(580, 310)
        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        shortcuts = {}
        for label, shortcut, action in (
                ("새 글", "n", self.new), ("열기", "o", self.open),
                ("저장", "s", self.save), ("다른 이름", "Shift-S", lambda: self.save(True)),
                ("찾기", "f", self.find), ("Writer로 복사 ↗", "Return", self.promote)):
            ttk.Button(top, text=label, command=action).pack(
                side="right" if shortcut == "Return" else "left", padx=2)
            shortcuts[shortcut] = action
        self.status = tk.StringVar(value="UTF-8   ·   Ctrl+Enter로 새 Writer 문서 만들기")
        ttk.Label(root, textvariable=self.status, padding=8, wraplength=560).pack(
            side="bottom", fill="x")
        self.text = tk.Text(root, wrap="word", undo=True, maxundo=500, relief="flat",
                            padx=24, pady=20, font=("TkDefaultFont", 13), spacing2=4)
        scroll = ttk.Scrollbar(root, command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(fill="both", expand=True)
        self.text.bind("<<Modified>>", self.title)
        for key, action in shortcuts.items():
            def dispatch(event, fn=action):
                fn()
                return "break"

            sequence = f"<Control-{key}>"
            self.text.bind(sequence, dispatch)
            root.bind(sequence, dispatch)
        root.protocol("WM_DELETE_WINDOW", lambda: self.confirm() and root.destroy())
        self.title()
        self.text.focus_set()

    def title(self, event=None):
        name = self.path.name if self.path else "새 글"
        self.root.title(("* " if self.text.edit_modified() else "") + name + " — Writer Quick")

    def confirm(self):
        if not self.text.edit_modified():
            return True
        choice = messagebox.askyesnocancel("Writer Quick", "변경한 텍스트를 저장할까요?")
        return choice is False or (choice is True and self.save())

    def replace(self, path, value, newline, bom, stamp):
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
        name = name or filedialog.askopenfilename()
        if not name:
            return
        path = Path(name).absolute()
        if path.suffix.lower() in RICH:
            self.launch(path)
            return
        if not self.confirm():
            return
        try:
            if path.suffix.lower() not in PLAIN:
                raise ValueError("TXT, MD, LOG 또는 Writer 문서를 선택하세요.")
            stamp = fingerprint(path)
            data = read_text(path)
            if stamp != fingerprint(path):
                raise ValueError("읽는 동안 파일이 변경되었습니다.")
            self.replace(path, *data, stamp)
        except (OSError, ValueError) as err:
            messagebox.showerror("열기 실패", str(err))

    def value(self):
        return self.text.get("1.0", "end-1c")

    def save(self, save_as=False):
        path = self.path
        if save_as or not path:
            name = filedialog.asksaveasfilename(defaultextension=".txt", confirmoverwrite=False)
            if not name:
                return False
            path = Path(name)
        try:
            if path.suffix.lower() not in PLAIN or path.is_symlink():
                raise ValueError("일반 텍스트 파일 경로를 선택하세요.")
            expected = fingerprint(path) if path.exists() else None
            if path == self.path or (expected and self.path and self.path.exists()
                                     and path.samefile(self.path)):
                expected = self.stamp
            elif expected and not messagebox.askyesno("덮어쓰기", f"{path} 파일을 바꿀까요?"):
                return False
            self.stamp = save_text(path, self.value(), self.newline, self.bom, expected)
        except (OSError, ValueError) as err:
            messagebox.showerror("저장 실패", str(err))
            return False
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
            self.copy = snapshot(self.value())
        except (OSError, ValueError) as err:
            messagebox.showerror("ODT 생성 실패", str(err))
            return
        self.status.set(f"독립 사본 · 이후 변경은 동기화되지 않습니다.  {self.copy}")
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


if __name__ == "__main__":
    window = tk.Tk()
    editor = Editor(window)
    if len(sys.argv) > 1:
        editor.open(sys.argv[1])
    window.mainloop()
