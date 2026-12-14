import hashlib
from pathlib import Path

import pytest
from langchain_core.embeddings import Embeddings
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.knowledge import rag_a


class FakeEmbeddings(Embeddings):
    def __init__(self) -> None:
        self.document_calls = 0
        self.queries = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_calls += 1
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        is_bow = "longbow" in text.lower() or "arco" in text.lower()
        return [float(is_bow), float(not is_bow)] + [0.0] * (
            rag_a.EMBEDDING_DIMENSIONS - 2
        )


@pytest.fixture
def source_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "srd.pdf"
    writer = PdfWriter()
    for text in ("Longbow 150/600 ft.", "Plate armor AC 18."):
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 36 720 Td ({text}) Tj ET".encode())
        page.replace_contents(stream)
    writer.write(path)
    monkeypatch.setattr(
        rag_a, "SRD_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()
    )
    return path


def test_index_is_reopened_and_reused_without_reembedding(
    source_pdf: Path, tmp_path: Path
) -> None:
    index_dir = tmp_path / "index"
    embeddings = FakeEmbeddings()
    manifest = rag_a.index_pdf(source_pdf, index_dir, embeddings)
    assert manifest["chunk_count"] == 2
    assert embeddings.document_calls == 1

    with rag_a.open_index(index_dir, embeddings) as store:
        results = rag_a.search_index(store, "Qual é o alcance do arco?")
    expected = list(rag_a.extract_chunks(source_pdf.read_bytes(), source_pdf.name))
    assert [(chunk.id, chunk.page, chunk.section) for chunk in results] == [
        (chunk.id, chunk.page, "Contents" if chunk.page == 2 else "Legal Information")
        for chunk in expected
    ]
    assert results[0].text == "Longbow 150/600 ft."
    assert results[0].score_type == "cosine_distance"
    assert results[0].score < results[1].score
    assert embeddings.queries == ["Qual é o alcance do arco?"]

    assert rag_a.index_pdf(source_pdf, index_dir, embeddings) == manifest
    assert embeddings.document_calls == 1


def test_failed_indexing_never_publishes_and_can_be_retried(
    source_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embeddings = FakeEmbeddings()
    embed_documents = embeddings.embed_documents

    def fail(texts):
        raise RuntimeError("embedding unavailable")

    monkeypatch.setattr(embeddings, "embed_documents", fail)
    index_dir = tmp_path / "index"
    with pytest.raises(RuntimeError, match="embedding unavailable"):
        rag_a.index_pdf(source_pdf, index_dir, embeddings)
    assert not index_dir.exists()
    assert not list(tmp_path.glob(".rag-a-*"))

    monkeypatch.setattr(embeddings, "embed_documents", embed_documents)
    assert rag_a.index_pdf(source_pdf, index_dir, embeddings)["chunk_count"] == 2
    (index_dir / rag_a.INDEX_MANIFEST).write_text("{}", encoding="utf-8")
    with (
        pytest.raises(rag_a.RagAIndexError, match="incompatível"),
        rag_a.open_index(index_dir, embeddings),
    ):
        pytest.fail("Um índice incompatível não pode ser aberto")


def test_index_rejects_a_different_pdf_before_embedding(
    source_pdf: Path, tmp_path: Path
) -> None:
    source_pdf.write_bytes(source_pdf.read_bytes() + b"changed")
    embeddings = FakeEmbeddings()
    with pytest.raises(rag_a.RagAIndexError, match="não corresponde"):
        rag_a.index_pdf(source_pdf, tmp_path / "index", embeddings)
    assert embeddings.document_calls == 0
