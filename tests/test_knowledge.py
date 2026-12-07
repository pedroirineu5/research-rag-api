from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.accounts.models import User  # noqa: F401 - registers all tables
from app.db import Base
from app.knowledge import cli
from app.knowledge.models import Document, RpgSystem
from app.knowledge.service import (
    ingest_pdf,
    link_document,
    register_system,
    sync_vector_store,
)


class FakeOpenAI:
    def __init__(
        self,
        *,
        file_status: str = "completed",
        existing_store_files: dict[str, list[tuple[str, str, str]]] | None = None,
    ) -> None:
        self.file_status = file_status
        self.existing_store_files = existing_store_files or {}
        self.created_stores: list[str] = []
        self.uploaded_names: list[str] = []
        self.attached_store_ids: list[str] = []
        self.vector_stores = SimpleNamespace(
            create=self.create_store,
            retrieve=self.retrieve_store,
            files=SimpleNamespace(
                create_and_poll=self.attach_file,
                list=self.list_store_files,
            ),
        )
        self.files = SimpleNamespace(
            create=self.upload_file,
            retrieve=self.retrieve_file,
        )

    def create_store(self, *, name: str):
        self.created_stores.append(name)
        return SimpleNamespace(id=f"vs_{len(self.created_stores)}")

    def retrieve_store(self, vector_store_id: str):
        if vector_store_id not in self.existing_store_files:
            raise RuntimeError(f"Vector store not found: {vector_store_id}")
        return SimpleNamespace(id=vector_store_id)

    def list_store_files(self, *, vector_store_id: str):
        files = self.existing_store_files.get(vector_store_id, [])
        return [
            SimpleNamespace(
                id=file_id,
                status=status,
                chunking_strategy=SimpleNamespace(
                    model_dump=lambda **_: {"type": "auto"}
                ),
            )
            for file_id, _filename, status in files
        ]

    def retrieve_file(self, file_id: str):
        for files in self.existing_store_files.values():
            for existing_id, filename, _status in files:
                if existing_id == file_id:
                    return SimpleNamespace(id=file_id, filename=filename)
        raise RuntimeError(f"File not found: {file_id}")

    def upload_file(self, *, file, purpose: str):
        assert purpose == "assistants"
        self.uploaded_names.append(Path(file.name).name)
        return SimpleNamespace(id=f"file_{len(self.uploaded_names)}")

    def attach_file(self, file_id: str, *, vector_store_id: str, max_wait_seconds: int):
        assert max_wait_seconds > 0
        self.attached_store_ids.append(vector_store_id)
        return SimpleNamespace(
            id=file_id,
            status=self.file_status,
            chunking_strategy=SimpleNamespace(model_dump=lambda **_: {"type": "auto"}),
            last_error=None,
        )


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_register_and_ingest_persists_completed_file(
    db: Session, tmp_path: Path
) -> None:
    system = register_system(
        db, slug="alpha", name="Sistema Alpha", language="en", response_language="en"
    )
    pdf = tmp_path / "regras.pdf"
    pdf.write_bytes(b"%PDF-1.4\nexample")
    client = FakeOpenAI()

    document = ingest_pdf(db, slug="alpha", pdf_path=pdf, client=client)
    db.expire_all()

    assert system.vector_store_id == "vs_1"
    assert system.response_language == "en"
    assert document.file_id == "file_1"
    assert document.status == "completed"
    assert document.chunking_strategy == {"type": "auto"}
    assert document.created_at is not None
    assert client.created_stores == ["Sistema Alpha"]
    assert client.uploaded_names == ["regras.pdf"]
    assert client.attached_store_ids == ["vs_1"]


def test_different_systems_use_different_stores(db: Session, tmp_path: Path) -> None:
    register_system(db, slug="alpha", name="Alpha", language="en")
    register_system(db, slug="beta", name="Beta", language="pt-BR")
    pdf = tmp_path / "regras.pdf"
    pdf.write_bytes(b"%PDF-1.4\nexample")
    client = FakeOpenAI()

    ingest_pdf(db, slug="alpha", pdf_path=pdf, client=client)
    ingest_pdf(db, slug="beta", pdf_path=pdf, client=client)

    assert client.attached_store_ids == ["vs_1", "vs_2"]
    assert [
        s.vector_store_id
        for s in db.scalars(select(RpgSystem).order_by(RpgSystem.slug))
    ] == [
        "vs_1",
        "vs_2",
    ]


def test_failed_processing_is_recorded(db: Session, tmp_path: Path) -> None:
    register_system(db, slug="alpha", name="Alpha", language="en")
    pdf = tmp_path / "regras.pdf"
    pdf.write_bytes(b"%PDF-1.4\nexample")

    with pytest.raises(RuntimeError, match="failed"):
        ingest_pdf(
            db, slug="alpha", pdf_path=pdf, client=FakeOpenAI(file_status="failed")
        )

    document = db.scalar(select(Document))
    assert document is not None
    assert document.status == "failed"
    assert document.file_id == "file_1"


def test_unknown_system_does_not_upload(db: Session, tmp_path: Path) -> None:
    pdf = tmp_path / "regras.pdf"
    pdf.write_bytes(b"%PDF-1.4\nexample")
    client = FakeOpenAI()

    with pytest.raises(ValueError, match="não cadastrado"):
        ingest_pdf(db, slug="desconhecido", pdf_path=pdf, client=client)

    assert client.created_stores == []
    assert client.uploaded_names == []


def test_link_document_attaches_existing_store_and_file_without_openai(
    db: Session,
) -> None:
    system = register_system(
        db,
        slug="dnd-srd-5-2-1",
        name="D&D SRD 5.2.1",
        language="en",
        response_language="en",
    )

    document = link_document(
        db,
        slug="dnd-srd-5-2-1",
        vector_store_id="vs_existing_123",
        file_id="file_existing_456",
        filename="SRD_CC_v5.2.1.pdf",
    )
    db.expire_all()

    assert system.vector_store_id == "vs_existing_123"
    assert document.system_id == system.id
    assert document.file_id == "file_existing_456"
    assert document.filename == "SRD_CC_v5.2.1.pdf"
    assert document.status == "completed"


def test_link_document_rejects_conflicts_and_duplicates(db: Session) -> None:
    register_system(db, slug="alpha", name="Alpha", language="en")
    register_system(db, slug="beta", name="Beta", language="pt-BR")

    link_document(
        db,
        slug="alpha",
        vector_store_id="vs_1",
        file_id="file_1",
        filename="book1.pdf",
    )

    second = link_document(
        db,
        slug="alpha",
        vector_store_id="vs_1",
        file_id="file_2",
        filename="book2.pdf",
    )
    assert second.file_id == "file_2"

    with pytest.raises(ValueError, match="já está vinculado ao Vector Store"):
        link_document(
            db,
            slug="alpha",
            vector_store_id="vs_other",
            file_id="file_3",
            filename="book3.pdf",
        )

    with pytest.raises(ValueError, match="já vinculado a outro sistema"):
        link_document(
            db,
            slug="beta",
            vector_store_id="vs_1",
            file_id="file_3",
            filename="book3.pdf",
        )

    with pytest.raises(ValueError, match="já vinculado"):
        link_document(
            db,
            slug="alpha",
            vector_store_id="vs_1",
            file_id="file_1",
            filename="book1.pdf",
        )

    with pytest.raises(ValueError, match="não cadastrado"):
        link_document(
            db,
            slug="desconhecido",
            vector_store_id="vs_9",
            file_id="file_9",
            filename="book9.pdf",
        )


def test_sync_vector_store_imports_completed_files_idempotently(db: Session) -> None:
    system = register_system(
        db,
        slug="dnd-srd-5-2-1",
        name="D&D SRD 5.2.1",
        language="en",
        response_language="en",
    )
    client = FakeOpenAI(
        existing_store_files={
            "vs_existing_1": [
                ("file_ok", "SRD_CC_v5.2.1.pdf", "completed"),
                ("file_bad", "broken.pdf", "failed"),
            ]
        }
    )

    linked = sync_vector_store(
        db, slug="dnd-srd-5-2-1", vector_store_id="vs_existing_1", client=client
    )
    db.expire_all()

    assert system.vector_store_id == "vs_existing_1"
    assert len(linked) == 1
    assert linked[0].file_id == "file_ok"
    assert linked[0].filename == "SRD_CC_v5.2.1.pdf"
    assert linked[0].status == "completed"
    assert linked[0].chunking_strategy == {"type": "auto"}

    repeated = sync_vector_store(
        db, slug="dnd-srd-5-2-1", vector_store_id="vs_existing_1", client=client
    )
    assert repeated == []
    assert len(db.scalars(select(Document)).all()) == 1


def test_sync_vector_store_rejects_store_without_completed_files(db: Session) -> None:
    system = register_system(db, slug="alpha", name="Alpha", language="en")
    client = FakeOpenAI(
        existing_store_files={"vs_empty": [("file_pending", "a.pdf", "in_progress")]}
    )

    with pytest.raises(ValueError, match="Nenhum arquivo indexado"):
        sync_vector_store(db, slug="alpha", vector_store_id="vs_empty", client=client)

    db.expire_all()
    assert system.vector_store_id is None


def test_cli_link_requires_filename_when_file_id_is_given() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "link",
                "--slug",
                "alpha",
                "--vector-store-id",
                "vs_1",
                "--file-id",
                "file_1",
            ]
        )

    assert exc.value.code == 2
