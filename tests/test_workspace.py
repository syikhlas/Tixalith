from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import httpx
from fastapi import HTTPException, UploadFile
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from app.imports import extract
from app.retrieval import generate_draft, rank


class WorkspaceTests(TestCase):
    def test_office_text(self):
        content = BytesIO()
        with ZipFile(content, "w") as archive:
            archive.writestr("word/document.xml", """
              <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                <w:body><w:p><w:r><w:t>Network guide</w:t></w:r></w:p></w:body>
              </w:document>""")
        content.seek(0)
        self.assertEqual(extract(UploadFile(content, filename="guide.docx")), "Network guide")

    def test_pdf(self):
        pdf = PdfWriter()
        page = pdf.add_blank_page(300, 300)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): pdf._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 20 Td (Network guide) Tj ET")
        page[NameObject("/Contents")] = pdf._add_object(stream)
        content = BytesIO()
        pdf.write(content)
        content.seek(0)
        self.assertEqual(extract(UploadFile(content, filename="guide.PDF")), "Network guide")

    def test_import_errors(self):
        for file, status in [("sample.zip", 415), ("invalid.docx", 422), ("invalid.pdf", 422)]:
            with self.assertRaises(HTTPException) as raised:
                extract(UploadFile(BytesIO(b"not a document"), filename=file))
            self.assertEqual(raised.exception.status_code, status)

    def test_semantic_match_requires_review(self):
        row = SimpleNamespace(id="a", document="expenses", topic="expenses", title="Expenses",
                              version=1, questions=[], body="Submit receipts to finance.")
        q = "How are purchases reimbursed?"
        self.assertEqual(rank(q, "policy", [row]).reason, "missing_source")
        result = rank(q, "policy", [row], {("a", 1): 0.93})
        self.assertEqual(result.citations[0].version_id, "a")
        self.assertEqual(result.reason, "low_confidence")

    @patch.dict("os.environ", TIXALITH_DRAFT_PROVIDER="openai", TIXALITH_OPENAI_MODEL="fixture",
                OPENAI_API_KEY="fixture")
    @patch("app.retrieval.httpx.Client")
    def test_model_source_bounds(self, mock):
        post = mock.return_value.__enter__.return_value.post
        cite = SimpleNamespace(quote="Ask IT.", version_id="abc")
        for n in (1, 2):
            post.return_value = httpx.Response(200, request=httpx.Request("POST","http://mock"),
                json={"output":[{"type":"message","content":[{"type":"output_text",
                      "text":'{"answer":"Ask IT.","source":%d}' % n}]}]})
            result = generate_draft("Where?", [cite])
            self.assertEqual(result, {"text":"Ask IT.", "version_id":"abc"} if n == 1 else None)
            self.assertFalse(post.call_args.kwargs["json"]["store"])
