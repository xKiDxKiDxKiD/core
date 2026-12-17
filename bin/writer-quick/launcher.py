# SPDX-License-Identifier: MPL-2.0
import os
from pathlib import Path
import shutil
import subprocess
import sys


def find_writer():
    override = os.environ.get("WRITER_QUICK_SOFFICE")
    if override:
        path = Path(override)
        if path.is_absolute() and path.is_file():
            return path
        raise FileNotFoundError("WRITER_QUICK_SOFFICE 경로를 확인하세요.")
    if sys.platform == "win32":
        if os.environ.get("LOCALAPPDATA"):
            local = Path(os.environ["LOCALAPPDATA"]) / "WriterQuick/LibreOffice/program/soffice.exe"
            if local.is_file():
                return local
        for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            if os.environ.get(key):
                path = Path(os.environ[key]) / "LibreOffice/program/soffice.exe"
                if path.is_file():
                    return path
    else:
        path = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        if path.is_file():
            return path
        for cmd in ("soffice", "libreoffice"):
            found = shutil.which(cmd)
            if found:
                return Path(found).absolute()
    raise FileNotFoundError("LibreOffice를 설치하거나 WRITER_QUICK_SOFFICE를 지정하세요.")


def launch_writer(path):
    writer = find_writer()
    args = [str(writer)]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "WriterQuick"
        if writer == base / "LibreOffice/program/soffice.exe":
            args.append("-env:UserInstallation=" + (base / "FullProfile").as_uri())
    return subprocess.Popen([*args, "--writer", str(Path(path).absolute())])
