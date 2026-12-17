# SPDX-License-Identifier: MPL-2.0
"""Match the Windows composition font to the active editor without handling keys."""
import ctypes as c
from ctypes import wintypes as w


class LogFont(c.Structure):
    _fields_ = [(name, w.LONG) for name in (
        "height", "width", "escapement", "orientation", "weight")] + [
        (name, c.c_ubyte) for name in ("italic", "underline", "strikeout", "charset",
                                     "precision", "clip", "quality", "pitch")
    ] + [("face", c.c_wchar * 32)]


imm = c.WinDLL("imm32")
user = c.WinDLL("user32")
user.GetFocus.restype = w.HWND
imm.ImmGetContext.argtypes = [w.HWND]
imm.ImmGetContext.restype = w.HANDLE
imm.ImmReleaseContext.argtypes = [w.HWND, w.HANDLE]
imm.ImmGetCompositionStringW.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.DWORD]
imm.ImmSetCompositionFontW.argtypes = [w.HANDLE, c.POINTER(LogFont)]
imm.ImmGetCompositionFontW.argtypes = [w.HANDLE, c.POINTER(LogFont)]


def sync_font(text, face, points):
    if not text.winfo_exists() or text.focus_get() != text:
        return False
    hwnd = user.GetFocus()
    if not hwnd:
        return False
    context = imm.ImmGetContext(hwnd)
    if not context:
        return False
    try:
        if imm.ImmGetCompositionStringW(context, 8, None, 0) > 0:
            return False
        spec = LogFont()
        spec.face = face
        spec.height = -round(text.winfo_fpixels(f"{points}p"))
        spec.weight = 400
        spec.charset = 129  # HANGEUL_CHARSET
        return bool(imm.ImmSetCompositionFontW(context, c.byref(spec)))
    finally:
        imm.ImmReleaseContext(hwnd, context)


def attach(editor, face):
    text = editor.text
    pending = None

    def apply():
        nonlocal pending
        pending = None
        sync_font(text, face, editor.point_size)

    def cancel(event):
        nonlocal pending
        if pending:
            text.after_cancel(pending)
            pending = None

    def schedule(event):
        nonlocal pending
        cancel(event)
        pending = text.after_idle(apply)

    text.bind("<Destroy>", cancel, add="+")
    text.bind("<FocusIn>", schedule, add="+")
    text.bind("<<ZoomChanged>>", schedule, add="+")
