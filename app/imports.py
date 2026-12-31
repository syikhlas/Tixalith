"""Extract text without retaining uploaded files or loading external resources."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from fastapi import HTTPException, UploadFile
from pypdf import PdfReader

MAX_BYTES = 5 * 1024 * 1024
NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract(upload: UploadFile) -> str:
    data = upload.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File exceeds 5 MiB")
    suffix = Path(upload.filename or "").suffix.lower()
    try:
        if suffix == ".pdf":
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 60:
                raise HTTPException(422, "Use an unencrypted PDF with at most 60 pages")
            parts = []
            for page in reader.pages:
                parts.append(page.extract_text().strip())
                if sum(map(len, parts)) > 32000:
                    raise HTTPException(413, "Split this document into smaller guides")
        elif suffix == ".docx":
            with ZipFile(BytesIO(data)) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > MAX_BYTES:
                    raise HTTPException(413, "Expanded document XML exceeds 5 MiB")
                root = fromstring(archive.read(info), forbid_dtd=True)
            parts = ["".join(t.text or "" for t in p.iter(NS + "t")).strip()
                     for p in root.iter(NS + "p")]
        else:
            raise HTTPException(415, "Choose a PDF or DOCX file")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Could not extract this file") from None
    body = "\n\n".join(filter(None, parts)).replace("\x00", "")
    if not 5 <= len(body) <= 32000:
        raise HTTPException(422, "Provide 5–32,000 selectable characters. Scans require OCR first.")
    return body
