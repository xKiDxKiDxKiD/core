# SPDX-License-Identifier: MPL-2.0
"""Document rail and keyboard-accessible editing controls."""
import sys
import tkinter as tk
from tkinter import font, ttk

BAR = "#e9edf3"
PAPER = "#ffffff"
LINE = "#dce1e7"
INK = "#1c2532"
MUTED = "#536071"
HOVER = "#edf2f7"
ACCENT = "#1268b3"
FACE = "맑은 고딕" if sys.platform == "win32" else "sans"


def setup(window):
    window.configure(bg=BAR)
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("TFrame", background=PAPER)
    style.configure("TNotebook", background=PAPER, borderwidth=0, tabmargins=0,
                    bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER, relief="flat")
    style.layout("TNotebook", [("Frame.border", {"sticky": "nswe"})])
    style.layout("TNotebook.Tab", [])
    style.configure("Vertical.TScrollbar", background="#c8d0da", troughcolor=PAPER,
                    bordercolor=PAPER, arrowcolor=MUTED, lightcolor=LINE, darkcolor=LINE,
                    gripcount=0, arrowsize=11)
    style.map("Vertical.TScrollbar", background=[("active", HOVER)])
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        def match_caption():
            hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
            for attr, color in ((20, 0), (35, 0xf3ede9)):
                val = wintypes.DWORD(color)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val))
        window.after_idle(match_caption)


def toolbar(editor, root, shortcuts):
    top = tk.Frame(root, bg=PAPER, padx=12, pady=5)
    top.pack(fill="x")
    def button(label, command, right=False):
        fg = ACCENT if right else INK
        bg = PAPER
        widget = tk.Button(top, text=label, command=command, font=(FACE, 10),
                           bg=bg, fg=fg, activebackground=HOVER, activeforeground=INK,
                           relief="flat", bd=0, highlightthickness=0,
                           padx=10, pady=4, cursor="hand2")
        widget.pack(side="right" if right else "left", padx=1)
        widget.bind("<Enter>", lambda _: widget.configure(bg=HOVER))
        widget.bind("<Leave>", lambda _: widget.configure(bg=bg))
        return widget

    def menu(title, actions):
        popup = tk.Menu(top, tearoff=False, font=(FACE, 10), bg=PAPER, fg=INK,
                        activebackground=HOVER, activeforeground=INK)
        for label, key, fn in actions:
            popup.add_command(label=label, accelerator=key, command=fn)
        def open_menu():
            try:
                popup.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty()+anchor.winfo_height())
            finally:
                popup.grab_release()
        anchor = button(title, open_menu)

    def edit(action):
        editor.text.focus_set()
        editor.text.event_generate("<<" + action + ">>")

    def icon(glyph, action, hint):
        item = button(glyph, action)
        item.configure(font=("Segoe Fluent Icons", 11), padx=10, pady=6)
        def enter(event):
            item.configure(bg=HOVER)
            editor.status.set(hint)
        def leave(event):
            item.configure(bg=PAPER)
            if editor.status.get() == hint:
                editor.status.set("")
        item.bind("<Enter>", enter)
        item.bind("<Leave>", leave)
        return item

    menu("파일", [("새 메모", "Ctrl+T", shortcuts["n"]),
                  ("열기", "Ctrl+O", shortcuts["o"]),
                  ("저장", "Ctrl+S", shortcuts["s"]),
                  ("다른 이름으로 저장", "Ctrl+Shift+S", shortcuts["Shift-S"]),
                  ("비밀번호 저장", "Ctrl+Shift+P", shortcuts["Shift-P"]),
                  ("메모 복구", "Ctrl+Shift+R", shortcuts["Shift-R"]),
                  ("탭 닫기", "Ctrl+W", editor.tabs.close if editor.tabs else editor.close)])
    menu("편집", [(label, key, lambda k=action: edit(k)) for label, key, action in (
        ("실행 취소","Ctrl+Z","Undo"), ("다시 실행","Ctrl+Y","Redo"),
        ("잘라내기","Ctrl+X","Cut"), ("복사","Ctrl+C","Copy"),
        ("붙여넣기","Ctrl+V","Paste"), ("모두 선택","Ctrl+A","SelectAll"))])
    menu("보기", [("확대", "Ctrl++", lambda: editor.zoom(1)),
                  ("축소", "Ctrl+−", lambda: editor.zoom(-1)),
                  ("기본 크기", "Ctrl+0", lambda: editor.zoom(0)),
                  ("자동 줄 바꿈", "", lambda: editor.text.configure(
                      wrap="none" if editor.text["wrap"] == "word" else "word"))])
    def divider():
        tk.Frame(top, bg=LINE, width=1, height=17).pack(side="left", padx=9)
    divider()
    if sys.platform == "win32":
        icon("\ue74e", shortcuts["s"], "저장   Ctrl+S")
        icon("\ue72e", shortcuts["Shift-P"], "비밀번호 저장   Ctrl+Shift+P")
        divider()
        icon("\ue7a7", lambda: edit("Undo"), "실행 취소   Ctrl+Z")
        icon("\ue7a6", lambda: edit("Redo"), "다시 실행   Ctrl+Y")
        icon("\ue721", shortcuts["f"], "찾기   Ctrl+F")
    else:
        for label, key in (("저장","s"), ("비밀번호 저장","Shift-P"), ("찾기","f")):
            button(label, shortcuts[key])
    button("Writer로 복사  ↗", shortcuts["Return"], True)
    tk.Frame(root, bg=LINE, height=1).pack(fill="x")


def statusbar(editor, root):
    bar = tk.Frame(root, bg="#f6f7f9", padx=14, pady=5)
    bar.pack(side="bottom", fill="x")
    tk.Frame(root, bg=LINE, height=1).pack(side="bottom", fill="x")

    def label(side, **kw):
        widget = tk.Label(bar, anchor="w", bg=bar["bg"], fg=MUTED, font=(FACE, 9), **kw)
        widget.pack(side=side, padx=8)
        return widget

    position = label("left")
    count = label("left")
    label("right", text="UTF-8")
    scale = label("right", text="100%")
    note = label("right")
    def update(event=None):
        line, column = editor.text.index("insert").split(".")
        position.configure(text=f"{line}행, {int(column)+1}열")
        chars = editor.text.count("1.0", "end-1c", "chars")
        count.configure(text=f"{chars[0] if chars else 0:,}자")
        scale.configure(text=f"{round(100 * getattr(editor, 'point_size', 13)/13)}%")

    def message(*args):
        text = editor.status.get()
        n = max(20, (root.winfo_width()-365)//13)
        note.configure(text=text if len(text) <= n else text[:n//2]+"…"+text[-n//2:])
    editor.status.trace_add("write", message)
    editor.text.bind("<Configure>", lambda e: message(), add="+")
    for event in ("<KeyRelease>", "<ButtonRelease-1>", "<Configure>", "<<ZoomChanged>>",
                  "<<Modified>>", "<FocusIn>"):
        editor.text.bind(event, update, add="+")


class Rail(tk.Canvas):
    def __init__(self, host):
        super().__init__(host.window, bg=BAR, height=43, bd=0, highlightthickness=0)
        self.host = host
        self.face = font.Font(family=FACE, size=10)
        self.first = 0
        self.hitboxes = []
        self.hover = self.pressed = None
        self.pack(fill="x")
        host.window.bind("<Alt-Down>", self.open_menu)
        self.bind("<Configure>", lambda e: self.draw(True))
        self.bind("<Motion>", self.motion)
        self.bind("<Leave>", self.leave)
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Button-2>", self.middle)
        self.bind("<MouseWheel>", lambda e: host.next(1 if e.delta < 0 else -1))

    def target(self, e):
        return next((target for x, end, target in self.hitboxes
                     if x <= e.x < end and 5 <= e.y < 43), None)

    def motion(self, e):
        hit = self.target(e)
        if hit != self.hover:
            self.hover = hit
            self.configure(cursor="hand2" if hit else "")
            self.draw()

    def leave(self, e):
        self.hover = None
        self.draw()

    def press(self, e):
        self.pressed = self.target(e)

    def middle(self, e):
        hit = self.target(e)
        if hit and hit[1] in self.host.pages:
            self.host.close(hit[1])

    def release(self, e):
        hit = self.target(e)
        pressed, self.pressed = self.pressed, None
        if not hit or hit != pressed:
            return
        action, frame = hit
        if action == "plus":
            self.host.add()
        elif action == "list":
            self.open_menu()
        elif frame in self.host.pages:
            if action == "close":
                self.host.close(frame)
            else:
                self.select(frame)

    def open_menu(self, event=None):
        menu = tk.Menu(self, tearoff=0, font=(FACE, 10))
        try:
            for page in self.host.pages:
                menu.add_command(label=self.host.book.tab(page, "text"),
                                 command=lambda p=page: self.select(p))
            menu.tk_popup(self.winfo_rootx()+self.winfo_width()-120,
                          self.winfo_rooty()+self.winfo_height())
        finally:
            menu.grab_release()
            if sys.platform == "win32":
                menu.destroy()
        return "break"

    def select(self, frame):
        self.host.book.select(frame)
        self.host.changed()

    def shape(self, x, y, end, bottom, fill):
        self.create_polygon(x, bottom, x, y+8, x+2, y+3, x+7, y,
                            end-7, y, end-2, y+3, end, y+8, end, bottom,
                            fill=fill, outline="")

    def draw(self, reveal=False):
        self.delete("all")
        self.hitboxes.clear()
        frames = list(self.host.pages)
        if not frames:
            return
        book = self.host.book
        idx = book.index("current")
        width = max(120, self.winfo_width()-100)
        labels = [book.tab(f, "text") for f in frames]
        widths = [max(145, min(230, self.face.measure(label)+92)) for label in labels]
        self.first = min(self.first, idx)
        while sum(widths[self.first:idx+1]) > width and self.first < idx:
            self.first += 1
        while self.first and sum(widths[self.first-1:idx+1]) <= width:
            self.first -= 1
        x = 8
        for i in range(self.first, len(frames)):
            frame, label, size = frames[i], labels[i], widths[i]
            if x + size > width+8 and i > self.first:
                break
            end = x+size-2
            active = i == idx
            close = ("close", frame)
            select = ("select", frame)
            fill = PAPER if active else HOVER if self.hover in (select, close) else BAR
            self.shape(x, 6, end, 43, fill)
            if not active:
                self.create_line(end, 16, end, 33, fill=LINE)
            while self.face.measure(label)>size-85 and len(label)>2:
                label = label.rstrip("…")[:-1]+"…"
            dirty = label.startswith("* ")
            if dirty:
                label = label[2:]
            color = INK if active else MUTED
            tint = ACCENT if active else MUTED
            self.create_line(x+15,31,x+15,17,x+23,17,x+27,21,x+27,31,x+15,31,
                             fill=tint,width=1.3)
            self.create_line(x+23,17,x+23,21,x+27,21,fill=tint)
            for y in (24,27):
                self.create_line(x+18,y,x+24,y,fill=tint)
            self.create_text(x+37, 24, text=label, font=self.face, fill=color, anchor="w")
            if dirty:
                dot = x+46+self.face.measure(label)
                self.create_oval(dot-3,21,dot+3,27,fill=ACCENT,outline="")
            cx = end-19
            if self.hover == close:
                self.create_oval(cx-11, 13, cx+11, 35, fill="#d7dfe9", outline="")
            for sign in (1, -1):
                self.create_line(cx-4, 24-4*sign, cx+4, 24+4*sign,
                                 fill=INK if active or self.hover == close else MUTED, width=1.25)
            self.hitboxes.extend([(x, end-34, select), (end-34, end, close)])
            x += size
        for key, symbol, cx in (("plus","＋",x+19), ("list","⌄",self.winfo_width()-24)):
            target=(key,None)
            if self.hover == target:
                self.create_oval(cx-15,9,cx+15,39,fill=HOVER,outline="")
            if key == "list":
                self.create_line(cx-5,22,cx,27,cx+5,22,fill=MUTED,width=1.5)
            else:
                self.create_text(cx,23,text=symbol,font=("Segoe UI",14),fill=INK)
            self.hitboxes.append((cx-17,cx+17,target))
