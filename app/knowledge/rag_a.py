from __future__ import annotations

import hashlib
import io
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langchain_chroma import Chroma
    from langchain_core.embeddings import Embeddings


SRD_NAME = "Dungeons & Dragons SRD 5.2.1"
SRD_SLUG = "dnd-srd-5-2-1"
SRD_SHA256 = "8974902d109d6e63672d7c490bde9ccf052410503d9cfa768237154fbc5e3d87"
COLLECTION = SRD_SLUG
INDEX_FORMAT = 1
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
ENCODING = "cl100k_base"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 75
TOP_K = 5
DISTANCE = "cosine"
INDEX_MANIFEST = "manifest.json"

# Physical pages of the top-level entries in the official table of contents.
SECTION_STARTS = (
    (1, "Legal Information"),
    (2, "Contents"),
    (5, "Playing the Game"),
    (19, "Character Creation"),
    (28, "Classes"),
    (83, "Character Origins"),
    (87, "Feats"),
    (89, "Equipment"),
    (104, "Spells"),
    (176, "Rules Glossary"),
    (192, "Gameplay Toolbox"),
    (204, "Magic Items"),
    (254, "Monsters"),
)


class RagAIndexError(RuntimeError):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    id: str
    text: str
    file_id: str
    filename: str
    page: int | None = None
    section: str | None = None
    score: float | None = None
    score_type: str | None = None


def use_rag_a() -> bool:
    backend = os.environ.get("RAG_BACKEND", "openai")
    if backend not in {"openai", "chroma"}:
        raise ValueError("RAG_BACKEND deve ser openai ou chroma")
    return backend == "chroma"


def rag_a_index_dir() -> Path:
    return Path(os.environ.get("RAG_A_INDEX_DIR", "data/rag-a/index"))


def make_embeddings() -> Embeddings:
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        model=EMBEDDING_MODEL,
        dimensions=EMBEDDING_DIMENSIONS,
        check_embedding_ctx_length=False,
        request_timeout=60.0,
        max_retries=1,
    )


def _index_parameters() -> dict:
    return {
        "index_format": INDEX_FORMAT,
        "collection": COLLECTION,
        "pdf_sha256": SRD_SHA256,
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dimensions": EMBEDDING_DIMENSIONS,
        "distance": DISTANCE,
        "encoding": ENCODING,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }


def read_index_manifest(index_dir: Path) -> dict:
    try:
        manifest = json.loads((index_dir / INDEX_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RagAIndexError("Índice do RAG A ausente ou manifesto ilegível") from exc
    if (
        not (index_dir / "chroma.sqlite3").is_file()
        or not isinstance(manifest, dict)
        or any(manifest.get(key) != value for key, value in _index_parameters().items())
        or type(manifest.get("chunk_count")) is not int
        or manifest["chunk_count"] < 1
    ):
        raise RagAIndexError("Índice do RAG A incompatível")
    return manifest


def extract_chunks(pdf_contents: bytes, filename: str) -> Iterator[RetrievedChunk]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    from pypdf import PdfReader
    from tiktoken import get_encoding

    reader = PdfReader(io.BytesIO(pdf_contents))
    encoding = get_encoding(ENCODING)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        length_function=lambda text: len(encoding.encode_ordinary(text)),
    )
    for page_number, page in enumerate(reader.pages, start=1):
        lines = page.extract_text().splitlines()
        # Strip only the repeating running head and page number.
        if len(lines) >= 2 and {line.strip() for line in lines[:2]} == {
            "System Reference Document 5.2.1",
            str(page_number),
        }:
            lines = lines[2:]
        section = next(
            title for start, title in reversed(SECTION_STARTS) if start <= page_number
        )
        page_text = "\n".join(line.rstrip() for line in lines)
        for position, text in enumerate(splitter.split_text(page_text), start=1):
            identity = f"{SRD_SHA256}:{INDEX_FORMAT}:{page_number}:{position}:{text}"
            yield RetrievedChunk(
                id=hashlib.sha256(identity.encode()).hexdigest(),
                text=text,
                file_id=SRD_SHA256,
                filename=filename,
                page=page_number,
                section=section,
            )


@contextmanager
def open_index(
    index_dir: Path, embeddings: Embeddings | None = None
) -> Iterator[Chroma]:
    import chromadb
    from langchain_chroma import Chroma

    manifest = read_index_manifest(index_dir)
    with chromadb.PersistentClient(path=str(index_dir.resolve())) as client:
        try:
            collection = client.get_collection(COLLECTION, embedding_function=None)
        except chromadb.errors.ChromaError as exc:
            raise RagAIndexError("Coleção do RAG A ilegível") from exc
        if (
            collection.count() != manifest["chunk_count"]
            or collection.metadata != _index_parameters()
            or (collection.configuration.get("hnsw") or {}).get("space") != DISTANCE
        ):
            raise RagAIndexError("Coleção do RAG A incompatível com o manifesto")
        yield Chroma(
            client=client,
            collection_name=COLLECTION,
            embedding_function=embeddings,
            create_collection_if_not_exists=False,
        )


def rag_a_is_ready() -> bool:
    import chromadb

    try:
        with open_index(rag_a_index_dir()):
            return True
    except (RagAIndexError, chromadb.errors.ChromaError, OSError, ValueError):
        return False


def index_pdf(pdf_path: Path, index_dir: Path, embeddings: Embeddings) -> dict:
    import chromadb
    from langchain_chroma import Chroma

    pdf_contents = pdf_path.read_bytes()
    if hashlib.sha256(pdf_contents).hexdigest() != SRD_SHA256:
        raise RagAIndexError("O PDF não corresponde ao SRD 5.2.1 oficial")

    if index_dir.exists():
        with open_index(index_dir):
            return read_index_manifest(index_dir)

    chunks = list(extract_chunks(pdf_contents, pdf_path.name))
    if not chunks:
        raise RagAIndexError("Nenhum texto extraído do PDF")
    manifest = {
        **_index_parameters(),
        "filename": pdf_path.name,
        "chunk_count": len(chunks),
    }

    index_dir.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rag-a-", dir=index_dir.parent) as temporary:
        staging = Path(temporary) / "index"
        with chromadb.PersistentClient(path=str(staging.resolve())) as client:
            store = Chroma(
                client=client,
                collection_name=COLLECTION,
                embedding_function=embeddings,
                collection_metadata=_index_parameters(),
                collection_configuration={"hnsw": {"space": DISTANCE}},
            )
            for offset in range(0, len(chunks), 64):
                batch = chunks[offset : offset + 64]
                store.add_texts(
                    texts=[chunk.text for chunk in batch],
                    ids=[chunk.id for chunk in batch],
                    metadatas=[
                        {
                            "file_id": chunk.file_id,
                            "filename": chunk.filename,
                            "page": chunk.page,
                            "section": chunk.section,
                        }
                        for chunk in batch
                    ],
                )
        (staging / INDEX_MANIFEST).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with open_index(staging):
            pass
        try:
            staging.rename(index_dir)
        except OSError:
            if not index_dir.exists():
                raise
            with open_index(index_dir):
                return read_index_manifest(index_dir)
    return manifest


def search_index(
    store: Chroma, question: str, *, top_k: int = TOP_K
) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            id=document.id,
            text=document.page_content,
            file_id=document.metadata["file_id"],
            filename=document.metadata["filename"],
            page=document.metadata["page"],
            section=document.metadata.get("section"),
            score=score,
            score_type="cosine_distance",
        )
        for document, score in store.similarity_search_with_score(question, k=top_k)
    ]


def retrieve_rag_a(question: str) -> list[RetrievedChunk]:
    with open_index(rag_a_index_dir(), make_embeddings()) as store:
        return search_index(store, question)
