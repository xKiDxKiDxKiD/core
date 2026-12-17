# SPDX-License-Identifier: MPL-2.0
import codecs
import os
import stat
import tempfile
from pathlib import Path


def read_text(path, password=None):
    raw = Path(path).read_bytes()
    if password:
        from protected import crypt
        raw = crypt(raw, password, True)
    text = raw.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError("바이너리 파일은 편집할 수 없습니다.")
    rest = text.replace("\r\n", "")
    endings = [s for s in ("\r\n", "\r", "\n") if s in (text if s == "\r\n" else rest)]
    if len(endings) > 1:
        raise ValueError("여러 종류의 줄바꿈이 섞인 파일입니다.")
    newline = endings[0] if endings else os.linesep
    return text.replace(newline, "\n"), newline, raw.startswith(codecs.BOM_UTF8)


def fingerprint(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def save_text(path, text, newline, bom, expected, password=None):
    raw = text.replace("\n", newline).encode("utf-8-sig" if bom else "utf-8")
    if password:
        from protected import crypt
        raw = crypt(raw, password)
    return write_bytes(path, raw, expected)


def write_bytes(path, raw, expected):
    path = Path(path)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
    if mode is not None and not mode & 0o222:
        raise PermissionError(str(path))
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        if mode is not None:
            os.chmod(tmp.name, mode)
        stamp = fingerprint(Path(tmp.name))
        if expected is None:
            if os.name == "nt":
                os.rename(tmp.name, path)
            else:
                os.link(tmp.name, path)
        else:
            if path.is_symlink() or fingerprint(path) != expected:
                raise ValueError("외부에서 파일이 바뀌었습니다. 다른 이름으로 저장하세요.")
            os.replace(tmp.name, path)
        return stamp
    finally:
        Path(tmp.name).unlink(missing_ok=True)
