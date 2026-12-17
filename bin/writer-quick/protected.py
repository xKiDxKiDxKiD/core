# SPDX-License-Identifier: MPL-2.0
"""Authenticated file encryption and per-window Windows crash journal."""
import os
from pathlib import Path
import uuid
from text_io import write_bytes, fingerprint


def crypt(data, password, decrypt=False):
    try:
        from pyrage import passphrase, DecryptError, EncryptError
    except ImportError:
        raise ValueError("암호화 구성 요소가 없습니다. pyrage를 설치하세요.") from None
    if not password:
        raise ValueError("비밀번호가 필요합니다.")
    try:
        return (passphrase.decrypt if decrypt else passphrase.encrypt)(data, password)
    except (DecryptError, EncryptError, ValueError, OverflowError):
        raise ValueError("비밀번호가 다르거나 파일이 손상되었습니다." if decrypt
                         else "암호화에 실패했습니다. 원본을 유지합니다.") from None


def seal(data, password):
    if password:
        return b"A" + crypt(data, password)
    import win32crypt
    return b"W" + win32crypt.CryptProtectData(data, None, None, None, None, 1)


def unseal(data, password):
    if data[:1] == b"A":
        return crypt(data[1:], password, True)
    if data[:1] == b"W":
        import win32crypt
        return win32crypt.CryptUnprotectData(data[1:], None, None, None, 1)[1]
    raise ValueError("복구 파일이 손상되었습니다.")


class Journal:
    def __init__(self, folder=None):
        self.folder = folder or Path(os.environ["LOCALAPPDATA"]) / "WriterQuick" / "Recovery"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.key = uuid.uuid4().hex
        self.generation = 0
        self.owner = None
        if os.name == "nt":
            import msvcrt
            self.owner = (self.folder / (self.key + ".lock")).open("a+b")
            msvcrt.locking(self.owner.fileno(), msvcrt.LK_NBLCK, 1)
        self.claim = None

    def slot(self, index):
        return self.folder / f"{self.key}.{index}.wqr"

    def checkpoint(self, text, password):
        data = seal(text.encode("utf-8"), password)
        path = self.slot(self.generation % 2)
        write_bytes(path, data, fingerprint(path) if path.exists() else None)
        self.generation += 1

    def clear(self):
        for i in range(2):
            self.slot(i).unlink(missing_ok=True)
        if self.claim:
            for path in self.claim:
                path.unlink(missing_ok=True)
            self.claim = None

    def release(self):
        if self.owner:
            self.owner.close()
            Path(self.owner.name).unlink(missing_ok=True)
            self.owner = None

    def active(self, key):
        lock = self.folder / (key + ".lock")
        if os.name != "nt" or not lock.exists():
            return False
        import msvcrt
        try:
            with lock.open("r+b") as f:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return False
        except OSError:
            return True

    def available(self):
        groups = {}
        for path in self.folder.glob("*.wqr"):
            key = path.name.split(".")[0]
            if key != self.key and not self.active(key):
                groups.setdefault(key, []).append(path)
        recent = lambda path: path.stat().st_mtime_ns
        return sorted((sorted(items, key=recent, reverse=True) for items in groups.values()),
                      key=lambda items: recent(items[0]), reverse=True)
