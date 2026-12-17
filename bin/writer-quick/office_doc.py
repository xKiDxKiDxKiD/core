# SPDX-License-Identifier: MPL-2.0
"""Password-protected Word documents. Build and verify the package in memory."""
from io import BytesIO


def encrypted_docx(text, password):
    if not password:
        raise ValueError("비밀번호를 입력하세요.")
    if len(password.encode("utf-16-le")) > 510:
        raise ValueError("Word 호환 비밀번호는 255자 이내로 지정하세요.")
    try:
        from docx import Document
        from msoffcrypto.format.ooxml import OOXMLFile
        doc = Document()
        for line in text.split("\n"):
            doc.add_paragraph(line)
        clear = BytesIO()
        doc.save(clear)
        clear.seek(0)
        output = BytesIO()
        OOXMLFile(clear).encrypt(password, output)
        output.seek(0)
        check = OOXMLFile(output)
        if not check.is_encrypted():
            raise ValueError()
        check.load_key(password=password, verify_password=True)
        verify = BytesIO()
        check.decrypt(verify, verify_integrity=True)
        if verify.getvalue() != clear.getvalue():
            raise ValueError()
        return output.getvalue()
    except Exception as exc:
        raise ValueError("암호화된 Word 문서를 만들지 못했습니다. 원본은 유지됩니다.") from exc
