"""Search company documents by meaning.

This is the only file that knows where passages are stored. To move to Azure AI
Search, rewrite replace_all() and find_passages() and nothing else.

    python -m app.search knowledge     (index every document in a folder)
"""

import sys
from pathlib import Path

from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from app import documents, llm
from app.database import connect

# Whole documents are too broad to match one question. Small passages match
# precisely; the overlap keeps a sentence cut at a boundary readable.
splitter = RecursiveCharacterTextSplitter.from_language(
    Language.MARKDOWN, chunk_size=600, chunk_overlap=80
)


def index_folder(folder: Path) -> int:
    """Make the search data match the folder exactly. Returns the passage count."""
    passages = [
        (path.name, passage)
        for path in sorted(folder.iterdir())
        if path.suffix in {".md", ".txt", ".pdf"}
        for passage in splitter.split_text(documents.read_text(str(path)))
    ]
    if not passages:
        raise ValueError(f"No documents found in {folder}")
    # The file name is included, so "What does ABC's contract say about late
    # payment?" can match a passage that never mentions ABC.
    embeddings = llm.embed([f"{source}\n{text}" for source, text in passages])
    replace_all(
        [(*passage, vector) for passage, vector in zip(passages, embeddings, strict=True)]
    )
    return len(passages)


def replace_all(rows: list[tuple[str, str, list[float]]]) -> None:
    # One transaction: searches see the old data or the new, never half of each.
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM document_chunks")
        cursor.executemany(
            "INSERT INTO document_chunks (source, content, embedding)"
            " VALUES (%s, %s, %s::vector)",
            [(source, content, str(vector)) for source, content, vector in rows],
        )


def find_passages(query: str, limit: int = 4) -> list[dict]:
    """The passages closest in meaning. There is always a closest one, so the
    results are not necessarily relevant."""
    [vector] = llm.embed([query])
    with connect() as connection:
        return connection.execute(
            "SELECT source, content FROM document_chunks"
            " ORDER BY embedding <=> %s::vector LIMIT %s",  # <=> is cosine distance
            (str(vector), limit),
        ).fetchall()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.search <folder>")
    print(f"Indexed {index_folder(Path(sys.argv[1]))} passages")
