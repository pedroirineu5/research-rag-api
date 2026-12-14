import argparse
import os
from pathlib import Path

from openai import OpenAI, OpenAIError
from sqlalchemy import select

from app.db import SessionLocal
from app.knowledge.models import Document, RpgSystem
from app.knowledge.rag_a import (
    RagAIndexError,
    index_pdf,
    make_embeddings,
    rag_a_index_dir,
)
from app.knowledge.service import (
    ingest_pdf,
    link_document,
    register_system,
    sync_vector_store,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gerenciar livros de regras de RPG")
    commands = parser.add_subparsers(dest="command", required=True)

    register = commands.add_parser("register", help="Cadastrar um sistema")
    register.add_argument("--slug", required=True)
    register.add_argument("--name", required=True)
    register.add_argument("--language", required=True)
    register.add_argument("--response-language", default="pt-BR")

    ingest = commands.add_parser("ingest", help="Enviar PDF ao Vector Store")
    ingest.add_argument("--slug", required=True)
    ingest.add_argument("--pdf", required=True, type=Path)

    index = commands.add_parser(
        "index-rag-a", help="Indexar o SRD 5.2.1 no Chroma local"
    )
    index.add_argument("--pdf", required=True, type=Path)
    index.add_argument("--index-dir", type=Path, default=rag_a_index_dir())

    link = commands.add_parser(
        "link",
        help="Vincular um Vector Store já existente na OpenAI ao banco local",
    )
    link.add_argument("--slug", required=True)
    link.add_argument("--vector-store-id", required=True)
    link.add_argument("--file-id")
    link.add_argument("--filename")

    commands.add_parser("list", help="Listar sistemas e documentos")
    args = parser.parse_args(argv)

    if args.command == "index-rag-a":
        if not os.environ.get("OPENAI_API_KEY"):
            parser.error("configure OPENAI_API_KEY antes da indexação")
        try:
            manifest = index_pdf(args.pdf, args.index_dir, make_embeddings())
        except (OSError, RagAIndexError) as exc:
            parser.exit(1, f"Falha na indexação: {exc}\n")
        except OpenAIError as exc:
            parser.exit(1, f"Falha ao gerar embeddings: {type(exc).__name__}\n")
        print(f"Índice do RAG A: {args.index_dir} ({manifest['chunk_count']} trechos)")
        return 0

    if args.command == "ingest" and not os.environ.get("OPENAI_API_KEY"):
        parser.error("configure OPENAI_API_KEY no .env antes da ingestão")
    if args.command == "link":
        if bool(args.file_id) != bool(args.filename):
            parser.error("--file-id e --filename devem ser informados juntos")
        if not args.file_id and not os.environ.get("OPENAI_API_KEY"):
            parser.error(
                "configure OPENAI_API_KEY no .env para sincronizar com a OpenAI, "
                "ou informe --file-id e --filename"
            )

    with SessionLocal() as db:
        if args.command == "register":
            system = register_system(
                db,
                slug=args.slug,
                name=args.name,
                language=args.language,
                response_language=args.response_language,
            )
            print(f"Sistema cadastrado: {system.slug} ({system.name})")
        elif args.command == "ingest":
            document = ingest_pdf(
                db, slug=args.slug, pdf_path=args.pdf, client=OpenAI()
            )
            print(
                f"Documento {document.id}: {document.status}, "
                f"file_id={document.file_id}"
            )
        elif args.command == "link":
            if args.file_id:
                document = link_document(
                    db,
                    slug=args.slug,
                    vector_store_id=args.vector_store_id,
                    file_id=args.file_id,
                    filename=args.filename,
                )
                print(
                    f"Documento {document.id} vinculado: {document.filename} "
                    f"(file_id={document.file_id}, "
                    f"vector_store_id={args.vector_store_id})"
                )
            else:
                linked = sync_vector_store(
                    db,
                    slug=args.slug,
                    vector_store_id=args.vector_store_id,
                    client=OpenAI(),
                )
                if not linked:
                    print(
                        f"Sistema '{args.slug}' já está sincronizado com "
                        f"{args.vector_store_id}"
                    )
                for document in linked:
                    print(
                        f"Documento {document.id} vinculado: {document.filename} "
                        f"(file_id={document.file_id}, "
                        f"vector_store_id={args.vector_store_id})"
                    )
        else:
            systems = db.scalars(select(RpgSystem).order_by(RpgSystem.slug)).all()
            for system in systems:
                print(
                    f"{system.slug}\t{system.name}\t{system.language}\t"
                    f"{system.response_language}\t"
                    f"{system.vector_store_id or '-'}"
                )
                documents = db.scalars(
                    select(Document)
                    .where(Document.system_id == system.id)
                    .order_by(Document.id)
                )
                for document in documents:
                    print(
                        f"  {document.id}\t{document.filename}\t"
                        f"{document.status}\t{document.file_id or '-'}"
                    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
