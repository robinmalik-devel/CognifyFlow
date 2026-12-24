"""Store uploaded documents and read their text."""

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

UPLOADS = Path(__file__).parent.parent / "uploads"
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 50


class DocumentError(Exception):
    """The document cannot be used. The message is safe to show to the user."""


def save(run_id: str, content: bytes) -> str:
    """Check that the document is readable, then store it. Returns its path."""
    text = _extract_text(content)
    if not text.strip():
        raise DocumentError(
            "No text found. Scanned documents are not supported yet; "
            "please upload a digital PDF or a text file."
        )
    UPLOADS.mkdir(exist_ok=True)
    # Named by us. A user-supplied name such as "../../app/api.py" could
    # otherwise overwrite our own files.
    path = UPLOADS / f"{run_id}{'.pdf' if _is_pdf(content) else '.txt'}"
    path.write_bytes(content)
    return str(path)


def read_text(path: str) -> str:
    return _extract_text(Path(path).read_bytes())


def delete(path: str) -> None:
    Path(path).unlink(missing_ok=True)  # may already be gone


def _is_pdf(content: bytes) -> bool:
    # Look at the content: a file's name and declared type can both be wrong.
    return content.startswith(b"%PDF-")


def _extract_text(content: bytes) -> str:
    if _is_pdf(content):
        return _extract_pdf_text(content)
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise DocumentError("Only PDF and plain text files are supported.")
    return text


def _extract_pdf_text(content: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted:
            raise DocumentError("Password-protected PDFs are not supported.")
        if len(reader.pages) > MAX_PAGES:
            raise DocumentError(f"PDFs can have at most {MAX_PAGES} pages.")
        return "\n".join(page.extract_text() for page in reader.pages)
    except PyPdfError as error:
        raise DocumentError("This PDF is damaged and cannot be read.") from error
