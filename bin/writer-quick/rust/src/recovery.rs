// Cargo.toml [dependencies]
// windows-sys = { version = "0.59", features = ["Win32_Foundation", "Win32_Security_Cryptography", "Win32_Storage_FileSystem"] }

use std::{
    env,
    fs::{self, OpenOptions},
    io::{self, ErrorKind, Write},
    os::windows::{ffi::OsStrExt, fs::OpenOptionsExt},
    path::{Path, PathBuf},
    ptr::{null, null_mut},
};
use windows_sys::Win32::{
    Foundation::LocalFree,
    Security::Cryptography::{
        CryptProtectData, CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN,
        CRYPT_INTEGER_BLOB,
    },
    Storage::FileSystem::{
        MoveFileExW, MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH,
    },
};

const TAG: &[u8; 8] = b"WQRJ\x01\0\0\0";
const SLOTS: [&str; 2] = ["recovery-a.dpapi", "recovery-b.dpapi"];

fn invalid() -> io::Error {
    io::Error::new(ErrorKind::InvalidData, "복구 파일이 손상되었습니다.")
}

fn directory() -> io::Result<PathBuf> {
    env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .map(|p| p.join("WriterQuickRust"))
        .ok_or_else(|| io::Error::new(ErrorKind::NotFound, "사용자 데이터 폴더를 찾을 수 없습니다."))
}

fn crypt(data: &mut [u8], protect: bool) -> io::Result<Vec<u8>> {
    let mut input = CRYPT_INTEGER_BLOB {
        cbData: data.len().try_into().map_err(|_| invalid())?,
        pbData: data.as_mut_ptr(),
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: null_mut(),
    };
    let flags = CRYPTPROTECT_UI_FORBIDDEN;
    let ok = unsafe {
        if protect {
            CryptProtectData(
                &mut input, null(), null_mut(), null_mut(),
                null_mut(), flags, &mut output,
            )
        } else {
            CryptUnprotectData(
                &mut input, null_mut(), null_mut(), null_mut(),
                null_mut(), flags, &mut output,
            )
        }
    };
    if ok == 0 {
        return Err(io::Error::last_os_error());
    }
    if output.pbData.is_null() {
        return Err(invalid());
    }
    let n = output.cbData as usize;
    let result = if n == 0 || n > isize::MAX as usize {
        Err(invalid())
    } else {
        let bytes = unsafe { std::slice::from_raw_parts_mut(output.pbData, n) };
        let copy = bytes.to_vec();
        if !protect {
            for b in bytes {
                unsafe { std::ptr::write_volatile(b, 0) };
            }
        }
        Ok(copy)
    };
    unsafe { LocalFree(output.pbData as _) };
    result
}

fn decode(mut encrypted: Vec<u8>) -> io::Result<(u64, String)> {
    if encrypted.is_empty() {
        return Err(invalid());
    }
    let mut clear = crypt(&mut encrypted, false)?;
    if clear.len() < 16 || !clear.starts_with(TAG) {
        return Err(invalid());
    }
    let seq = u64::from_le_bytes(clear[8..16].try_into().map_err(|_| invalid())?);
    if seq == 0 {
        return Err(invalid());
    }
    clear.drain(..16);
    Ok((seq, String::from_utf8(clear).map_err(|_| invalid())?))
}

fn newest(dir: &Path, writing: bool) -> io::Result<Option<(u64, usize, String)>> {
    let mut best: Option<(u64, usize, String)> = None;
    let mut error = None;
    for (i, name) in SLOTS.iter().enumerate() {
        let bytes = match fs::read(dir.join(name)) {
            Err(e) if e.kind() == ErrorKind::NotFound => continue,
            Err(e) if writing => return Err(e),
            other => other,
        };
        match bytes.and_then(decode) {
            Ok((seq, text)) if best.as_ref().map_or(true, |b| seq > b.0) => {
                best = Some((seq, i, text));
            }
            Ok(_) => {}
            Err(e) => error = Some(e),
        }
    }
    match (best, error) {
        (None, Some(e)) => Err(e),
        (value, _) => Ok(value),
    }
}

fn wide(path: &Path) -> Vec<u16> {
    path.as_os_str().encode_wide().chain([0]).collect()
}

pub fn store(text: &str) -> io::Result<()> {
    let dir = directory()?;
    fs::create_dir_all(&dir)?;
    let dir = fs::canonicalize(dir)?;
    let _writer = OpenOptions::new()
        .write(true).create(true).truncate(false).share_mode(0)
        .open(dir.join("recovery.lock"))?;

    let (seq, slot) = match newest(&dir, true)? {
        Some((n, i, _)) => (n.checked_add(1).ok_or_else(invalid)?, 1 - i),
        None => (1, 0),
    };
    if text.len() > (u32::MAX as usize).min(isize::MAX as usize) - 16 {
        return Err(io::Error::new(ErrorKind::InvalidInput, "문서가 너무 큽니다."));
    }
    let mut clear = Vec::with_capacity(16 + text.len());
    clear.extend_from_slice(TAG);
    clear.extend_from_slice(&seq.to_le_bytes());
    clear.extend_from_slice(text.as_bytes());
    let encrypted = crypt(&mut clear, true);
    for b in &mut clear {
        unsafe { std::ptr::write_volatile(b, 0) };
    }
    let encrypted = encrypted?;

    let tmp = dir.join("recovery.tmp");
    let dst = dir.join(SLOTS[slot]);
    match fs::remove_file(&tmp) {
        Err(e) if e.kind() != ErrorKind::NotFound => return Err(e),
        _ => {}
    }
    let mut file = OpenOptions::new()
        .write(true).create_new(true).share_mode(0).open(&tmp)?;
    let result = (|| -> io::Result<()> {
        file.write_all(&encrypted)?;
        file.sync_all()?;
        drop(file);
        let src = wide(&tmp);
        let dest = wide(&dst);
        let ok = unsafe {
            MoveFileExW(
                src.as_ptr(), dest.as_ptr(),
                MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
            )
        };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    result
}

pub fn load() -> io::Result<Option<String>> {
    Ok(newest(&directory()?, false)?.map(|(_, _, text)| text))
}
