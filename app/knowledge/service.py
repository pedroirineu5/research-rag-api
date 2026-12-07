import re
from pathlib import Path

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.knowledge.models import Document, RpgSystem


def register_system(
    db: Session,
    *,
    slug: str,
    name: str,
    language: str,
    response_language: str = "pt-BR",
) -> RpgSystem:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Slug inválido: use letras minúsculas, números e hífens")
    if not name.strip() or not language.strip() or not response_language.strip():
        raise ValueError("Nome e idiomas são obrigatórios")
    system = RpgSystem(
        slug=slug,
        name=name.strip(),
        language=language.strip(),
        response_language=response_language.strip(),
    )
    db.add(system)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ValueError(f"Sistema '{slug}' já cadastrado") from exc
    db.refresh(system)
    return system


def ingest_pdf(db: Session, *, slug: str, pdf_path: Path, client: OpenAI) -> Document:
    system = db.scalar(select(RpgSystem).where(RpgSystem.slug == slug))
    if system is None:
        raise ValueError(f"Sistema '{slug}' não cadastrado")
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        raise ValueError(f"PDF não encontrado: {pdf_path}")
    with pdf_path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ValueError(f"Arquivo não é um PDF válido: {pdf_path}")

    document = Document(system_id=system.id, filename=pdf_path.name, status="pending")
    db.add(document)
    db.commit()

    try:
        if system.vector_store_id is None:
            store = client.vector_stores.create(name=system.name)
            system.vector_store_id = store.id
            db.commit()

        with pdf_path.open("rb") as stream:
            uploaded = client.files.create(file=stream, purpose="assistants")
        document.file_id = uploaded.id
        document.status = "in_progress"
        db.commit()

        result = client.vector_stores.files.create_and_poll(
            uploaded.id,
            vector_store_id=system.vector_store_id,
            max_wait_seconds=300,
        )
        strategy = result.chunking_strategy
        document.chunking_strategy = (
            strategy.model_dump(mode="json") if strategy is not None else None
        )
        if result.status != "completed":
            raise RuntimeError(f"Indexação terminou com status {result.status}")
        document.status = "completed"
        db.commit()
        db.refresh(document)
        return document
    except Exception as exc:
        document.status = "failed"
        document.error = str(exc)[:1000]
        db.commit()
        raise


def _validate_system_for_store(
    db: Session, *, slug: str, vector_store_id: str
) -> tuple[RpgSystem, str]:
    system = db.scalar(select(RpgSystem).where(RpgSystem.slug == slug))
    if system is None:
        raise ValueError(f"Sistema '{slug}' não cadastrado")
    clean_store_id = vector_store_id.strip()
    if not clean_store_id:
        raise ValueError("vector_store_id é obrigatório")
    if system.vector_store_id is not None and system.vector_store_id != clean_store_id:
        raise ValueError(
            f"Sistema '{slug}' já está vinculado ao Vector Store "
            f"'{system.vector_store_id}'"
        )
    other = db.scalar(
        select(RpgSystem).where(
            RpgSystem.vector_store_id == clean_store_id,
            RpgSystem.id != system.id,
        )
    )
    if other is not None:
        raise ValueError(
            f"Vector Store '{clean_store_id}' já vinculado a outro sistema"
        )
    return system, clean_store_id


def link_document(
    db: Session,
    *,
    slug: str,
    vector_store_id: str,
    file_id: str,
    filename: str,
    chunking_strategy: dict | None = None,
) -> Document:
    system, clean_store_id = _validate_system_for_store(
        db, slug=slug, vector_store_id=vector_store_id
    )
    clean_file_id = file_id.strip()
    clean_filename = filename.strip()
    if not clean_file_id or not clean_filename:
        raise ValueError("file_id e filename são obrigatórios")

    existing = db.scalar(select(Document).where(Document.file_id == clean_file_id))
    if existing is not None:
        raise ValueError(f"Arquivo '{clean_file_id}' já vinculado")

    system.vector_store_id = clean_store_id
    document = Document(
        system_id=system.id,
        filename=clean_filename,
        file_id=clean_file_id,
        status="completed",
        chunking_strategy=chunking_strategy,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def sync_vector_store(
    db: Session,
    *,
    slug: str,
    vector_store_id: str,
    client: OpenAI,
) -> list[Document]:
    system, clean_store_id = _validate_system_for_store(
        db, slug=slug, vector_store_id=vector_store_id
    )
    client.vector_stores.retrieve(clean_store_id)
    remote_files = [
        item
        for item in client.vector_stores.files.list(vector_store_id=clean_store_id)
        if item.status == "completed"
    ]
    if not remote_files:
        raise ValueError(
            f"Nenhum arquivo indexado (completed) encontrado no Vector Store "
            f"'{clean_store_id}'"
        )

    linked: list[Document] = []
    for vs_file in remote_files:
        existing = db.scalar(select(Document).where(Document.file_id == vs_file.id))
        if existing is not None:
            if existing.system_id != system.id:
                raise ValueError(f"Arquivo '{vs_file.id}' já vinculado a outro sistema")
            continue
        remote_file = client.files.retrieve(vs_file.id)
        filename = getattr(remote_file, "filename", None) or vs_file.id
        strategy = getattr(vs_file, "chunking_strategy", None)
        document = Document(
            system_id=system.id,
            filename=filename,
            file_id=vs_file.id,
            status="completed",
            chunking_strategy=(
                strategy.model_dump(mode="json") if strategy is not None else None
            ),
        )
        db.add(document)
        linked.append(document)

    system.vector_store_id = clean_store_id
    db.commit()
    for document in linked:
        db.refresh(document)
    return linked
