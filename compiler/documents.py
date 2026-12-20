"""Local text extraction. A document yields a draft, never executable rules."""
from pathlib import Path

from .rules import CompileError


def _pdf(path):
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.is_encrypted:
        raise CompileError("encrypted PDFs are unsupported")
    for number, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if not text.strip():
            raise CompileError(f"PDF page {number} has no readable text; check for scans or blank pages")
        for line, value in enumerate(text.splitlines(), 1):
            yield f"page {number}, line {line}", value


def _docx(path):
    from docx import Document
    from docx.table import Table

    for index, block in enumerate(Document(path).iter_inner_content(), 1):
        if isinstance(block, Table):
            for row, cells in enumerate(block.rows, 1):
                yield f"block {index}, row {row}", " | ".join(
                    cell.text.strip() for cell in cells.cells if cell.text.strip()
                )
        else:
            yield f"block {index}", block.text


def _blocks(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in (".pdf", ".docx", ".txt"):
        raise CompileError("expected a .pdf, .docx or .txt file")
    try:
        if ext == ".pdf":
            blocks = _pdf(path)
        elif ext == ".docx":
            blocks = _docx(path)
        else:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
            blocks = ((f"line {i}", line) for i, line in enumerate(lines, 1))
        result = [(loc, text.strip()) for loc, text in blocks if text.strip()]
    except CompileError:
        raise
    except ImportError as exc:
        raise CompileError("install the document dependencies from requirements.txt") from exc
    except Exception as exc:
        # Parsers use many exception types for malformed archives and streams.
        raise CompileError(f"cannot read {ext} document: {exc}") from exc
    if not result:
        raise CompileError("document has no readable text")
    return result


def extract_text(path: str | Path) -> str:
    """Return non-empty text blocks in extraction order."""
    return "\n".join(text for _, text in _blocks(path))


def import_document(path: str | Path) -> dict:
    """Keep every extracted block for human review, including headings."""
    path = Path(path)
    return {
        "title": path.stem,
        "imported_from": path.name,
        "variables": {},
        "clauses": [
            {"id": str(i), "source": loc, "text": text, "reviewed": False,
             "when": "", "charge_p": None}
            for i, (loc, text) in enumerate(_blocks(path), 1)
        ],
    }
