import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from compiler import CompileError, extract_text, import_document, load_contract
from compiler.__main__ import main


def make_pdf(path, pages, encrypted=False):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=300)
        if text:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F"): font})
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F 12 Tf 20 200 Td ({text}) Tj ET".encode("ascii"))
            page[NameObject("/Contents")] = stream
    if encrypted:
        writer.encrypt("test")
    writer.write(path)


class DocumentTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / "sample.PDF"

    def test_pdf_text_and_page_references(self):
        make_pdf(self.pdf, ["First term", "Second term"])
        self.assertEqual(extract_text(self.pdf), "First term\nSecond term")
        draft = import_document(self.pdf)
        self.assertEqual(draft["clauses"][1]["source"], "page 2, line 1")
        self.assertEqual(draft["imported_from"], "sample.PDF")

    def test_blank_page_blocks_partial_import(self):
        make_pdf(self.pdf, ["First term", ""])
        with self.assertRaisesRegex(CompileError, "page 2"):
            import_document(self.pdf)

    def test_encrypted_pdf(self):
        make_pdf(self.pdf, ["First term"], encrypted=True)
        with self.assertRaisesRegex(CompileError, "encrypted"):
            import_document(self.pdf)

    def test_docx_table_in_reading_order(self):
        path = self.root / "sample.docx"
        doc = Document()
        doc.add_paragraph("Fees")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Per seat"
        table.cell(0, 1).text = "£5"
        doc.add_paragraph("End")
        doc.save(path)
        self.assertEqual(extract_text(path), "Fees\nPer seat | £5\nEnd")
        self.assertEqual(import_document(path)["clauses"][1]["source"], "block 2, row 1")

    def test_invalid_inputs(self):
        for name, content in [("bad.docx", b"broken"), ("blank.txt", b"  "),
                              ("bad.txt", bytes([255])), ("old.doc", b"word"), ("bad.pdf", b"broken")]:
            path = self.root / name
            path.write_bytes(content)
            with self.subTest(name=name), self.assertRaises(CompileError):
                extract_text(path)

    def cli(self, code, *args):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main(list(map(str, args))), code, output.getvalue())
        return output.getvalue()

    def test_import_review_approve_quote(self):
        text = self.root / "terms.txt"
        text.write_text("Seat fee £5\n\nDetails", encoding="utf-8-sig")
        draft = self.root / "draft.json"
        self.assertEqual(self.cli(0, "extract", text), "Seat fee £5\nDetails\n")
        self.cli(0, "import", text, draft)
        self.assertIn("pending review", self.cli(1, "review", draft))
        data = json.loads(draft.read_text(encoding="utf-8"))
        self.assertEqual(data["clauses"][1]["source"], "line 3")
        data["variables"] = {"seats": "count"}
        data["clauses"][0].update(when="seats > 0", charge_p="500 * seats", reviewed=True)
        data["clauses"][1].update(when="True")
        draft.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(CompileError, "pending review"):
            load_contract(draft)
        data["clauses"][1]["reviewed"] = True
        draft.write_text(json.dumps(data), encoding="utf-8")
        self.cli(2, "import", text, draft)  # refuse to overwrite edits
        self.assertIn("Ready to quote", self.cli(0, "review", draft))
        scenario = self.root / "scenario.json"
        scenario.write_text('{"seats": 2}', encoding="utf-8")
        result = json.loads(self.cli(0, "quote", draft, scenario, "--json"))
        self.assertEqual(result, {"total_p": 1000, "lines": [["1", 1000, "Seat fee £5"]]})
        scenario.write_text("{}", encoding="utf-8")
        self.assertIn("missing variables", self.cli(2, "quote", draft, scenario))
