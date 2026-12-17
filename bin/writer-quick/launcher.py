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
    return subprocess.Popen([str(find_writer()), "--writer", str(Path(path).absolute())])
