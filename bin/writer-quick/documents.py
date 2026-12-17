# SPDX-License-Identifier: MPL-2.0
import os
from pathlib import Path
from text_io import write_bytes

RICH = {".odt", ".docx", ".doc", ".rtf", ".ott", ".fodt"}
PLAIN = {".txt", ".md", ".log", ".text", ""}


def snapshot(text, directory=None, password=None):
    from odt_export import write_odt
    from datetime import datetime
    from uuid import uuid4
    directory = directory or Path.home() / "Writer Quick"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / (datetime.now().strftime("Note-%Y%m%d-%H%M%S-")
                        + uuid4().hex[:10] + ".odt")
    if password:
        from office_doc import encrypted_docx
        path = path.with_suffix(".docx")
        write_bytes(path, encrypted_docx(text, password), None)
        return path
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
