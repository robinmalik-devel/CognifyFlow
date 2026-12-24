"""Blob storage, with a small stand-in for Azure's client."""

from types import SimpleNamespace

import pytest
from azure.core.exceptions import ResourceNotFoundError

from app import documents


class FakeContainer:
    def __init__(self):
        self.blobs = {}

    def upload_blob(self, name, content):
        self.blobs[name] = content

    def download_blob(self, name):
        if name not in self.blobs:
            raise ResourceNotFoundError
        return SimpleNamespace(readall=lambda: self.blobs[name])

    def delete_blob(self, name):
        if self.blobs.pop(name, None) is None:
            raise ResourceNotFoundError


def test_documents_in_blob_storage(monkeypatch):
    container = FakeContainer()
    monkeypatch.setattr(documents, "_container", lambda: container)
    path = documents.save("run-1", b"Invoice")
    assert (path, list(container.blobs)) == ("blob:run-1.txt", ["run-1.txt"])
    assert documents.read_text(path) == "Invoice"

    documents.delete(path)
    documents.delete(path)  # deleting twice is fine
    with pytest.raises(documents.DocumentError, match="no longer stored"):
        documents.read(path)
