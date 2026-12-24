"""Store uploaded documents and read their text.

Files go to Azure Blob Storage when it is configured, so that every server can
reach them. Otherwise they go to the local "uploads" folder.
"""

import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.identity import ManagedIdentityCredential
from azure.storage.blob import ContainerClient
from pypdf import PdfReader
from pypdf.errors import PyPdfError

import app.config  # noqa: F401  (loads .env)

UPLOADS = Path(__file__).parent.parent / "uploads"
CONTAINER = "documents"
BLOB = "blob:"  # marks a stored path as a blob name instead of a local file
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
    # Named by us. A user-supplied name such as "../../app/api.py" could
    # otherwise overwrite our own files.
    name = f"{run_id}{'.pdf' if is_pdf(content) else '.txt'}"
    if container := _container():
        container.upload_blob(name, content)
        return BLOB + name
    UPLOADS.mkdir(exist_ok=True)
    (UPLOADS / name).write_bytes(content)
    return str(UPLOADS / name)


def read(path: str) -> bytes:
    try:
        if path.startswith(BLOB):
            blob = _container().download_blob(path.removeprefix(BLOB))
            return blob.readall()
        return Path(path).read_bytes()
    except (FileNotFoundError, ResourceNotFoundError) as error:
        raise DocumentError("The document is no longer stored.") from error


def read_text(path: str) -> str:
    return _extract_text(read(path))


def delete(path: str) -> None:
    """Does nothing if the document is already gone."""
    if path.startswith(BLOB):
        try:
            _container().delete_blob(path.removeprefix(BLOB))
        except ResourceNotFoundError:
            pass
    else:
        Path(path).unlink(missing_ok=True)


def create_local_container() -> None:
    """For the storage emulator. In Azure, the deployment creates it."""
    if os.getenv("AZURE_STORAGE_CONNECTION_STRING"):
        try:
            _container().create_container()
        except ResourceExistsError:
            pass


@lru_cache
def _container() -> ContainerClient | None:
    if connection_string := os.getenv("AZURE_STORAGE_CONNECTION_STRING"):
        return ContainerClient.from_connection_string(connection_string, CONTAINER)
    if account_url := os.getenv("AZURE_STORAGE_ACCOUNT_URL"):
        # The app's own identity in Azure, so there is no storage key to leak.
        # Not DefaultAzureCredential: on a developer's computer that would use
        # whichever account the "az" command happens to be signed in to.
        identity = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        return ContainerClient(account_url, CONTAINER, credential=identity)
    return None


def is_pdf(content: bytes) -> bool:
    # Look at the content: a file's name and declared type can both be wrong.
    return content.startswith(b"%PDF-")


def _extract_text(content: bytes) -> str:
    if is_pdf(content):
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
