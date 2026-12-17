#![windows_subsystem = "windows"]
mod files;
mod recovery;

use std::{
    cell::{Cell, RefCell},
    io, mem::zeroed, path::PathBuf, ptr::{null, null_mut},
};
use windows_sys::Win32::{
    Foundation::*,
    Graphics::Gdi::{GetStockObject, COLOR_WINDOW, DEFAULT_GUI_FONT, HBRUSH},
    System::LibraryLoader::GetModuleHandleW,
    UI::{
        Input::KeyboardAndMouse::{EnableWindow, GetKeyState, SetFocus},
        WindowsAndMessaging::*,
    },
};

const OPEN: usize = 101;
const SAVE: usize = 102;
const RESTORE: usize = 103;
const EDIT: usize = 104;
const CLOSE: usize = 105;
const TICK: usize = 106;
const LIMIT: usize = 16 * 1024 * 1024;
const EDIT_LIMIT: u32 = 0x00c5; // EM_SETLIMITTEXT

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}

fn invalid(s: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, s.to_owned())
}

unsafe fn alert(h: HWND, s: &str) {
    MessageBoxW(h, wide(s).as_ptr(), wide("Writer 경량판").as_ptr(), MB_OK | MB_ICONERROR);
}

#[derive(Default)]
struct Doc {
    path: RefCell<Option<PathBuf>>,
    dirty: Cell<bool>,
    pending: Cell<bool>,
    busy: Cell<bool>,
    warned: Cell<bool>,
    eol: Cell<Option<&'static str>>,
}

thread_local! { static DOC: Doc = Doc::default(); }

impl Doc {
    unsafe fn caption(&self, h: HWND) {
        let name = self.path.borrow().as_ref()
            .map(|p| p.display().to_string()).unwrap_or_else(|| "새 문서".into());
        let star = if self.dirty.get() { "* " } else { "" };
        let warn = if self.warned.get() { " [복구본 저장 실패]" } else { "" };
        SetWindowTextW(h, wide(&format!("{star}{name}{warn} | Writer 경량판")).as_ptr());
    }

    unsafe fn text(&self, edit: HWND) -> io::Result<String> {
        SetLastError(0);
        let n = GetWindowTextLengthW(edit);
        if n == 0 && GetLastError() != 0 { return Err(io::Error::last_os_error()); }
        if n < 0 || n as usize > LIMIT { return Err(invalid("문서 크기 제한 초과")); }
        let mut buf = vec![0u16; n as usize + 1];
        SetLastError(0);
        let got = GetWindowTextW(edit, buf.as_mut_ptr(), n + 1);
        if got != n || (got == 0 && GetLastError() != 0) {
            return Err(invalid("편집 내용을 정확히 읽지 못했습니다."));
        }
        let s = String::from_utf16(&buf[..n as usize])
            .map_err(|_| invalid("잘못된 UTF-16 문자가 있습니다."))?;
        Ok(s.replace("\r\n", self.eol.get().unwrap_or("\r\n")))
    }

    unsafe fn save(&self, h: HWND, edit: HWND) -> io::Result<bool> {
        let text = self.text(edit)?;
        let current = self.path.borrow().clone();
        let Some(path) = files::save(current.as_deref(), &text)? else {
            return Ok(false);
        };
        self.path.replace(Some(path));
        self.dirty.set(false);
        self.pending.set(false);
        self.warned.set(false);
        self.caption(h);
        Ok(true)
    }

    unsafe fn command(&self, h: HWND, edit: HWND, id: usize) -> io::Result<bool> {
        if id == SAVE {
            self.save(h, edit)?;
            return Ok(false);
        }
        if self.dirty.get() {
            let answer = MessageBoxW(h,
                wide("변경 내용을 먼저 저장해야 합니다.\n저장하고 계속할까요?").as_ptr(),
                wide("Writer 경량판").as_ptr(), MB_OKCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2);
            if answer != IDOK || !self.save(h, edit)? { return Ok(false); }
        }
        if id == CLOSE { return Ok(true); }
        let (path, text) = if id == OPEN {
            let Some((p, s)) = files::open()? else { return Ok(false); };
            (Some(p), s)
        } else {
            let Some(s) = recovery::load()? else {
                MessageBoxW(h, wide("저장된 복구본이 없습니다.").as_ptr(),
                    wide("Writer 경량판").as_ptr(), MB_OK | MB_ICONINFORMATION);
                return Ok(false);
            };
            (None, s)
        };
        if text.contains('\0') { return Err(invalid("NUL 문자가 포함된 파일입니다.")); }
        let eol = if text.contains("\r\n") { "\r\n" }
            else if text.contains('\r') { "\r" } else { "\n" };
        let normalized = text.replace("\r\n", "\n").replace('\r', "\n").replace('\n', "\r\n");
        let buf = wide(&normalized);
        if buf.len() - 1 > LIMIT { return Err(invalid("문서 크기 제한 초과")); }
        if SetWindowTextW(edit, buf.as_ptr()) == 0 {
            return Err(invalid("편집기에 문서를 표시하지 못했습니다."));
        }
        self.path.replace(path);
        self.eol.set(Some(eol));
        self.dirty.set(id == RESTORE);
        self.pending.set(false);
        self.warned.set(false);
        self.caption(h);
        Ok(false)
    }

    unsafe fn autosave(&self, h: HWND, edit: HWND) {
        match self.text(edit).and_then(|s| recovery::store(&s)) {
            Ok(()) => {
                self.pending.set(false);
                if self.warned.replace(false) { self.caption(h); }
            }
            Err(e) => {
                if !self.warned.replace(true) {
                    self.caption(h);
                    alert(h, &format!("복구본 저장 실패: {e}\n5초마다 다시 시도합니다."));
                }
            }
        }
    }
}

unsafe fn controls(h: HWND) -> bool {
    for (id, title, x) in [(OPEN, "열기(&O)", 8), (SAVE, "저장(&S)", 104),
        (RESTORE, "복구(&R)", 200), (EDIT, "", 8)] {
        let is_edit = id == EDIT;
        let class = if is_edit { "EDIT" } else { "BUTTON" };
        let style = WS_CHILD | WS_VISIBLE | WS_TABSTOP | if is_edit {
            WS_VSCROLL | (ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN) as u32
        } else { 0 };
        let child = CreateWindowExW(if is_edit { WS_EX_CLIENTEDGE } else { 0 },
            wide(class).as_ptr(), wide(title).as_ptr(), style,
            x, if is_edit { 44 } else { 8 }, 88, 28, h, id as _,
            GetModuleHandleW(null()), null());
        if child.is_null() { return false; }
        SendMessageW(child, WM_SETFONT, GetStockObject(DEFAULT_GUI_FONT) as usize, 1);
        if is_edit { SendMessageW(child, EDIT_LIMIT, LIMIT, 0); }
    }
    SetTimer(h, TICK, 5000, None) != 0
}

unsafe extern "system" fn wnd(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    DOC.with(|d| {
        let id = w & 0xffff;
        let code = (w >> 16) & 0xffff;
        let action = match m {
            WM_CREATE => return if controls(h) { 0 } else { -1 },
            WM_SIZE => {
                let width = (l & 0xffff) as i32;
                let height = ((l >> 16) & 0xffff) as i32;
                MoveWindow(GetDlgItem(h, EDIT as i32), 8, 44,
                    (width - 16).max(1), (height - 52).max(1), 1);
                return 0;
            }
            WM_COMMAND if id == EDIT => {
                if code == EN_CHANGE as usize && !d.busy.get() {
                    d.pending.set(true);
                    if !d.dirty.replace(true) { d.caption(h); }
                }
                return 0;
            }
            WM_COMMAND if code == 0 && matches!(id, OPEN | SAVE | RESTORE) => id,
            WM_CLOSE => CLOSE,
            WM_TIMER if w == TICK && d.pending.get() => TICK,
            WM_DESTROY => {
                KillTimer(h, TICK);
                PostQuitMessage(0);
                return 0;
            }
            _ => return DefWindowProcW(h, m, w, l),
        };
        if d.busy.replace(true) { return 0; }
        let edit = GetDlgItem(h, EDIT as i32);
        if action == TICK {
            d.autosave(h, edit);
            d.busy.set(false);
            return 0;
        }
        EnableWindow(edit, 0);
        let close = match d.command(h, edit, action) {
            Ok(close) => close,
            Err(e) => { alert(h, &format!("작업 실패: {e}")); false }
        };
        d.busy.set(false);
        if close { DestroyWindow(h); }
        else { EnableWindow(edit, 1); SetFocus(edit); }
        0
    })
}

unsafe fn run() -> io::Result<()> {
    let instance = GetModuleHandleW(null());
    if instance.is_null() { return Err(io::Error::last_os_error()); }
    let class = wide("WQ87Editor");
    let wc = WNDCLASSW {
        lpfnWndProc: Some(wnd), hInstance: instance,
        hCursor: LoadCursorW(null_mut(), IDC_ARROW),
        hbrBackground: (COLOR_WINDOW + 1) as HBRUSH,
        lpszClassName: class.as_ptr(), ..zeroed()
    };
    if RegisterClassW(&wc) == 0 { return Err(io::Error::last_os_error()); }
    let h = CreateWindowExW(0, class.as_ptr(), wide("새 문서 | Writer 경량판").as_ptr(),
        WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT, CW_USEDEFAULT,
        850, 620, null_mut(), null_mut(), instance, null());
    if h.is_null() { return Err(io::Error::last_os_error()); }
    SetFocus(GetDlgItem(h, EDIT as i32));
    let mut msg: MSG = zeroed();
    loop {
        match GetMessageW(&mut msg, null_mut(), 0, 0) {
            -1 => return Err(io::Error::last_os_error()),
            0 => return Ok(()),
            _ => {}
        }
        if msg.message == WM_KEYDOWN && GetKeyState(0x11) < 0 {
            let cmd = match msg.wParam { 0x4f => OPEN, 0x53 => SAVE, _ => 0 };
            if cmd != 0 { SendMessageW(h, WM_COMMAND, cmd, 0); continue; }
        }
        if IsDialogMessageW(h, &msg) == 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}

fn main() {
    unsafe {
        if let Err(e) = run() { alert(null_mut(), &format!("실행 실패: {e}")); }
    }
}
