# SPDX-License-Identifier: MPL-2.0
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

MIME = "application/vnd.oasis.opendocument.text"
NS = "urn:oasis:names:tc:opendocument:xmlns:"
MANIFEST = f"""<manifest:manifest xmlns:manifest="{NS}manifest:1.0" manifest:version="1.3">
<manifest:file-entry manifest:full-path="/" manifest:media-type="{MIME}"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""


def paragraph(line):
    def whitespace(match):
        token = match.group()
        if token == "\t":
            return "<text:tab/>"
        return f'<text:s text:c="{len(token)}"/>'
    return "<text:p>" + re.sub(r" +|\t", whitespace, escape(line)) + "</text:p>"


def write_odt(path, text):
    invalid = re.search(r"[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", text)
    if invalid:
        raise ValueError(f"XML에 사용할 수 없는 문자 위치 {invalid.start() + 1}")
    body = "".join(map(paragraph, text.split("\n")))
    content = f"""<office:document-content xmlns:office="{NS}office:1.0"
xmlns:text="{NS}text:1.0" office:version="1.3">
<office:body><office:text>{body}</office:text></office:body>
</office:document-content>"""
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as package:
        package.writestr("mimetype", MIME, compress_type=ZIP_STORED)
        package.writestr("content.xml", content)
        package.writestr("META-INF/manifest.xml", MANIFEST)
