// src/files.rs
use std::{
    cell::RefCell,
    ffi::{OsStr, OsString},
    fs::{self, File, OpenOptions},
    io::{self, Error, ErrorKind, Read, Write},
    mem::{size_of, zeroed},
    os::windows::{
        ffi::{OsStrExt, OsStringExt},
        fs::{MetadataExt, OpenOptionsExt},
        io::AsRawHandle,
    },
    path::{Component, Path, PathBuf, Prefix},
    ptr::{null, null_mut},
    rc::Rc,
};
use windows_sys::Win32::{
    Storage::FileSystem::{
        GetFileInformationByHandle, MoveFileExW, ReplaceFileW,
        BY_HANDLE_FILE_INFORMATION, FILE_ATTRIBUTE_REPARSE_POINT,
        FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_DELETE, FILE_SHARE_READ,
        MOVEFILE_WRITE_THROUGH,
    },
    UI::{
        Controls::Dialogs::{
            CommDlgExtendedError, GetOpenFileNameW, GetSaveFileNameW,
            OPENFILENAMEW, OFN_DONTADDTORECENT, OFN_EXPLORER,
            OFN_FILEMUSTEXIST, OFN_HIDEREADONLY, OFN_NOCHANGEDIR,
            OFN_NODEREFERENCELINKS, OFN_NOTESTFILECREATE, OFN_PATHMUSTEXIST,
        },
        Input::KeyboardAndMouse::GetActiveWindow,
        WindowsAndMessaging::{
            MessageBoxW, IDYES, MB_DEFBUTTON2, MB_ICONWARNING, MB_YESNO,
        },
    },
};

const BOM: &[u8] = b"\xEF\xBB\xBF";
const MAX_BYTES: u64 = 64 * 1024 * 1024;

#[derive(PartialEq)]
struct Snapshot {
    id: [u32; 3],
    bytes: Vec<u8>,
}

thread_local! {
    static LAST: RefCell<Option<(PathBuf, Rc<Snapshot>)>> =
        const { RefCell::new(None) };
}

fn wide(s: impl AsRef<OsStr>) -> Vec<u16> {
    s.as_ref().encode_wide().chain(Some(0)).collect()
}

fn invalid(msg: &'static str) -> Error {
    Error::new(ErrorKind::InvalidData, msg)
}

fn conflict() -> Error {
    Error::new(
        ErrorKind::AlreadyExists,
        "원본이 변경·교체·삭제되었거나 확인할 수 없습니다. 다른 이름으로 저장하세요.",
    )
}

fn validate_path(p: &Path) -> io::Result<()> {
    let mut parts = p.components();
    let disk = matches!(
        parts.next(),
        Some(Component::Prefix(prefix)) if matches!(
            prefix.kind(),
            Prefix::Disk(_) | Prefix::UNC(..)
                | Prefix::VerbatimDisk(_) | Prefix::VerbatimUNC(..)
        )
    );
    if !disk
        || !p.is_absolute()
        || p.as_os_str().encode_wide().any(|c| c == 0)
        || parts.any(|c| c.as_os_str().encode_wide().any(|v| v == 58))
        || !p.extension().and_then(OsStr::to_str)
            .is_some_and(|x| x.eq_ignore_ascii_case("txt"))
    {
        return Err(Error::new(ErrorKind::InvalidInput, "일반 TXT 파일 경로만 허용됩니다."));
    }
    Ok(())
}

fn picker(save: bool) -> io::Result<Option<PathBuf>> {
    let filter = wide("텍스트 파일 (*.txt)\0*.txt\0");
    let ext = wide("txt");
    let mut buf = vec![0u16; 32768];
    let mut dlg: OPENFILENAMEW = unsafe { zeroed() };
    dlg.lStructSize = size_of::<OPENFILENAMEW>() as u32;
    dlg.hwndOwner = unsafe { GetActiveWindow() };
    dlg.lpstrFilter = filter.as_ptr();
    dlg.nFilterIndex = 1;
    dlg.lpstrFile = buf.as_mut_ptr();
    dlg.nMaxFile = buf.len() as u32;
    dlg.lpstrDefExt = ext.as_ptr();
    dlg.Flags = OFN_EXPLORER | OFN_HIDEREADONLY | OFN_NOCHANGEDIR
        | OFN_PATHMUSTEXIST | OFN_DONTADDTORECENT | OFN_NODEREFERENCELINKS
        | if save { OFN_NOTESTFILECREATE } else { OFN_FILEMUSTEXIST };

    let ok = unsafe {
        if save { GetSaveFileNameW(&mut dlg) }
        else { GetOpenFileNameW(&mut dlg) }
    };
    if ok == 0 {
        let code = unsafe { CommDlgExtendedError() };
        return if code == 0 {
            Ok(None)
        } else {
            Err(Error::new(ErrorKind::Other, format!("파일 대화상자 오류: 0x{code:04X}")))
        };
    }
    let n = buf.iter().position(|&v| v == 0)
        .ok_or_else(|| invalid("파일 경로가 너무 깁니다."))?;
    let p = PathBuf::from(OsString::from_wide(&buf[..n]));
    validate_path(&p)?;
    Ok(Some(p))
}

fn decode(bytes: &[u8]) -> io::Result<&str> {
    if bytes.len() as u64 > MAX_BYTES {
        return Err(invalid("64 MiB 이하의 TXT 파일만 지원합니다."));
    }
    let s = std::str::from_utf8(bytes.strip_prefix(BOM).unwrap_or(bytes))
        .map_err(|_| invalid("올바른 UTF-8 텍스트가 아닙니다."))?;
    if s.chars().any(|c| c.is_control() && !matches!(c, '\r' | '\n' | '\t')) {
        return Err(invalid("바이너리 데이터 또는 지원하지 않는 제어 문자가 있습니다."));
    }
    Ok(s)
}

fn inspect(p: &Path) -> io::Result<(File, Snapshot)> {
    let mut f = OpenOptions::new()
        .read(true)
        .share_mode(FILE_SHARE_READ | FILE_SHARE_DELETE)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .open(p)?;
    let meta = f.metadata()?;
    if !meta.is_file() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err(invalid("일반 파일만 사용할 수 있습니다."));
    }
    if meta.len() > MAX_BYTES {
        return Err(invalid("64 MiB 이하의 TXT 파일만 지원합니다."));
    }
    let mut info: BY_HANDLE_FILE_INFORMATION = unsafe { zeroed() };
    if unsafe { GetFileInformationByHandle(f.as_raw_handle() as _, &mut info) } == 0 {
        return Err(Error::last_os_error());
    }
    let mut bytes = Vec::new();
    (&mut f).take(MAX_BYTES + 1).read_to_end(&mut bytes)?;
    decode(&bytes)?;
    Ok((f, Snapshot {
        id: [info.dwVolumeSerialNumber, info.nFileIndexHigh, info.nFileIndexLow],
        bytes,
    }))
}

fn remember(p: &Path, snap: Snapshot) {
    LAST.with(|s| *s.borrow_mut() = Some((p.to_owned(), Rc::new(snap))));
}

pub fn open() -> io::Result<Option<(PathBuf, String)>> {
    let Some(p) = picker(false)? else { return Ok(None) };
    let (_, snap) = inspect(&p)?;
    let text = decode(&snap.bytes)?.to_owned();
    remember(&p, snap);
    Ok(Some((p, text)))
}

fn confirm_overwrite(p: &Path) -> io::Result<bool> {
    let mut msg = p.as_os_str().to_owned();
    msg.push("\r\n\r\n기존 내용과 외부에서 수정한 내용을 덮어쓸까요?");
    let msg = wide(msg);
    let title = wide("다른 이름으로 저장");
    let ret = unsafe {
        MessageBoxW(
            GetActiveWindow(), msg.as_ptr(), title.as_ptr(),
            MB_YESNO | MB_DEFBUTTON2 | MB_ICONWARNING,
        )
    };
    if ret == 0 { Err(Error::last_os_error()) } else { Ok(ret == IDYES) }
}

fn commit(p: &Path, data: &[u8], expected: Option<&Snapshot>) -> io::Result<()> {
    for i in 0..128 {
        let tmp = p.with_file_name(format!(".wq87-{}-{i}.tmp", std::process::id()));
        let mut out = match OpenOptions::new().write(true).create_new(true).open(&tmp) {
            Err(e) if e.kind() == ErrorKind::AlreadyExists => continue,
            result => result?,
        };
        let result = (|| -> io::Result<()> {
            out.write_all(data)?;
            out.sync_all()?;
            drop(out);

            let dst = wide(p);
            let src = wide(&tmp);
            if let Some(old) = expected {
                let (_guard, now) = match inspect(p) {
                    Err(e) if e.kind() == ErrorKind::NotFound => return Err(conflict()),
                    result => result?,
                };
                if &now != old {
                    return Err(conflict());
                }
                if unsafe {
                    ReplaceFileW(dst.as_ptr(), src.as_ptr(), null(), 0, null_mut(), null_mut())
                } == 0 {
                    return Err(Error::last_os_error());
                }
            } else if unsafe {
                MoveFileExW(src.as_ptr(), dst.as_ptr(), MOVEFILE_WRITE_THROUGH)
            } == 0 {
                return Err(Error::last_os_error());
            }
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&tmp);
        }
        return result;
    }
    Err(Error::new(ErrorKind::AlreadyExists, "저장용 임시 파일을 만들 수 없습니다."))
}

pub fn save(current: Option<&Path>, text: &str) -> io::Result<Option<PathBuf>> {
    decode(text.as_bytes())?;
    let (p, old) = match current {
        Some(p) => {
            validate_path(p)?;
            let known = LAST.with(|s| {
                s.borrow().as_ref()
                    .filter(|(path, _)| path.as_path() == p)
                    .map(|(_, snap)| Rc::clone(snap))
            }).ok_or_else(conflict)?;
            (p.to_owned(), Some(known))
        }
        None => {
            let Some(p) = picker(true)? else { return Ok(None) };
            let old = match inspect(&p) {
                Ok((_, snap)) => {
                    if !confirm_overwrite(&p)? { return Ok(None) }
                    Some(Rc::new(snap))
                }
                Err(e) if e.kind() == ErrorKind::NotFound => None,
                Err(e) => return Err(e),
            };
            (p, old)
        }
    };

    let mut data = Vec::new();
    if text.starts_with('\u{feff}')
        || old.as_ref().is_some_and(|s| s.bytes.starts_with(BOM))
    {
        data.extend_from_slice(BOM);
    }
    data.extend_from_slice(text.as_bytes());
    decode(&data)?;
    commit(&p, &data, old.as_deref())?;

    let (_, saved) = inspect(&p).map_err(|e| {
        Error::new(e.kind(), format!("저장 후 파일 확인 실패: {e}"))
    })?;
    if saved.bytes != data {
        return Err(invalid("저장 직후 파일 내용이 다시 변경되었습니다."));
    }
    remember(&p, saved);
    Ok(Some(p))
}
