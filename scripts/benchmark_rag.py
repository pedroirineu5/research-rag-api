import argparse
import csv
import hashlib
import io
import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError

from app.chat.grounded import (
    MAX_CONTEXT_TOKENS,
    MAX_OUTPUT_TOKENS,
    REASONING_EFFORT,
    GroundedError,
    answer_with_context,
    get_chat_client,
    get_generation_model,
)
from app.chat.prompt import EXPLICIT_PROMPT_VERSION, grounding_prompt
from app.knowledge.rag_a import (
    SRD_NAME,
    TOP_K,
    RagAIndexError,
    RetrievedChunk,
    make_embeddings,
    open_index,
    rag_a_index_dir,
    read_index_manifest,
    search_index,
)

REPO = Path(__file__).resolve().parents[1]
LANGUAGE = "pt-BR"
PILOT_SIZE = 12
FINAL_SIZE = 100


def read_questions(path: Path) -> tuple[list[tuple[str, str]], str]:
    contents = path.read_bytes()
    questions = []
    seen = set()
    with io.StringIO(contents.decode("utf-8-sig"), newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        if rows.fieldnames != ["id", "pergunta"]:
            raise ValueError("O CSV deve conter exatamente as colunas id,pergunta")
        for row in rows:
            question_id = (row["id"] or "").strip()
            question = row["pergunta"] or ""
            if (
                None in row
                or not question_id
                or not question.strip()
                or len(question) > 2000
            ):
                raise ValueError(f"Registro inválido na linha {rows.line_num} do CSV")
            if question_id in seen:
                raise ValueError(f"ID repetido na linha {rows.line_num} do CSV")
            seen.add(question_id)
            questions.append((question_id, question))
    return questions, hashlib.sha256(contents).hexdigest()


def _question_hashes(questions: list[tuple[str, str]]) -> list[str]:
    return [
        hashlib.sha256(" ".join(question.casefold().split()).encode()).hexdigest()
        for _, question in questions
    ]


def _write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
        output.write("\n")


def _commit() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _settings(index_dir: Path, top_k: int, context_tokens: int) -> dict:
    instructions = grounding_prompt(SRD_NAME, LANGUAGE, explicit_context=True)
    return {
        "variant": "rag-a",
        "index": read_index_manifest(index_dir),
        "generation_model": get_generation_model(),
        "language": LANGUAGE,
        "prompt_version": EXPLICIT_PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(instructions.encode()).hexdigest(),
        "top_k": top_k,
        "max_context_tokens": context_tokens,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
        "store": False,
        "lock_sha256": hashlib.sha256((REPO / "uv.lock").read_bytes()).hexdigest(),
    }


def run_questions(
    questions: list[tuple[str, str]],
    output: TextIO,
    *,
    client: OpenAI,
    retrieve: Callable[[str], list[RetrievedChunk]],
    model: str,
    context_tokens: int,
) -> int:
    failures = 0
    for question_id, question in questions:
        error = None
        try:
            run = answer_with_context(
                question=question,
                system_name=SRD_NAME,
                response_language=LANGUAGE,
                client=client,
                model=model,
                retrieve=retrieve,
                max_context_tokens=context_tokens,
            )
        except GroundedError as exc:
            run = exc.run
            error = {"stage": exc.stage, "type": type(exc.__cause__).__name__}
            failures += 1

        row = {
            "id": question_id,
            "pergunta": question,
            "generated_answer": run.generated_answer,
            "answer": run.answer,
            "response_id": run.response_id,
            "response_model": run.response_model,
            "retrieved": [
                {"rank": rank, **asdict(chunk)}
                for rank, chunk in enumerate(run.retrieved, 1)
            ],
            "context": run.context,
            "citations": [
                {
                    "reference": citation.reference,
                    "chunk_id": citation.chunk_id,
                    **citation.source.model_dump(mode="json"),
                }
                for citation in run.citations
            ],
            "retrieval_ms": run.retrieval_ms,
            "total_ms": run.total_ms,
            "error": error,
        }
        output.write(json.dumps(row, ensure_ascii=False) + "\n")
        output.flush()
    return failures


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Executar a avaliação independente do RAG A"
    )
    parser.add_argument("mode", choices=("pilot", "freeze", "final"))
    parser.add_argument("--questions", required=True, type=Path)
    parser.add_argument("--index-dir", type=Path, default=rag_a_index_dir())
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--pilot-manifest", type=Path)
    parser.add_argument("--protocol", type=Path)
    parser.add_argument("--top-k", type=int, default=TOP_K)
    parser.add_argument("--context-tokens", type=int, default=MAX_CONTEXT_TOKENS)
    args = parser.parse_args(argv)
    if args.top_k < 1 or args.context_tokens < 1:
        parser.error("--top-k e --context-tokens devem ser positivos")
    if args.mode != "freeze" and args.output_dir is None:
        parser.error("informe --output-dir para pilot ou final")
    if args.mode != "pilot" and args.protocol is None:
        parser.error("informe --protocol para freeze ou final")
    if args.mode == "freeze" and args.pilot_manifest is None:
        parser.error("informe --pilot-manifest com o manifesto do piloto revisado")

    try:
        questions, dataset_hash = read_questions(args.questions)
        if args.mode == "pilot" and not 1 <= len(questions) <= PILOT_SIZE:
            raise ValueError(f"Use entre 1 e {PILOT_SIZE} perguntas para o piloto")
        if args.mode != "pilot" and len(questions) != FINAL_SIZE:
            raise ValueError(
                f"O benchmark final requer exatamente {FINAL_SIZE} perguntas"
            )

        settings = _settings(args.index_dir, args.top_k, args.context_tokens)
        protocol = {
            "settings": settings,
            "commit": _commit(),
            "dataset_sha256": dataset_hash,
            "question_count": len(questions),
        }
        if args.mode == "freeze":
            pilot = json.loads(args.pilot_manifest.read_text(encoding="utf-8"))
            if (
                not isinstance(pilot, dict)
                or pilot.get("mode") != "pilot"
                or pilot.get("technical_failures") != 0
                or pilot.get("settings") != settings
                or not pilot.get("question_hashes")
            ):
                raise ValueError(
                    "Use um piloto concluído com as mesmas configurações e sem falhas técnicas"
                )
            if set(pilot["question_hashes"]).intersection(_question_hashes(questions)):
                raise ValueError("O conjunto final contém perguntas do piloto")
            _write_json(args.protocol, protocol)
            print(f"Protocolo gravado em {args.protocol}")
            return 0
        if (
            args.mode == "final"
            and json.loads(args.protocol.read_text(encoding="utf-8")) != protocol
        ):
            raise ValueError("Execução diverge do protocolo congelado")

        from tiktoken import get_encoding

        get_encoding(settings["index"]["encoding"])
        client = get_chat_client()
        with open_index(args.index_dir, make_embeddings()) as store:
            args.output_dir.mkdir(parents=True)
            started_at = datetime.now(UTC).isoformat()
            with (args.output_dir / "results.jsonl").open(
                "x", encoding="utf-8"
            ) as output:
                failures = run_questions(
                    questions,
                    output,
                    client=client,
                    retrieve=lambda question: search_index(
                        store, question, top_k=args.top_k
                    ),
                    model=settings["generation_model"],
                    context_tokens=args.context_tokens,
                )
        _write_json(
            args.output_dir / "manifest.json",
            {
                **protocol,
                "mode": args.mode,
                "started_at": started_at,
                "technical_failures": failures,
                "question_hashes": _question_hashes(questions),
            },
        )
    except (OSError, ValueError, csv.Error, RagAIndexError) as exc:
        parser.exit(1, f"Falha na avaliação: {exc}\n")
    except OpenAIError as exc:
        parser.exit(1, f"Falha ao configurar a OpenAI: {type(exc).__name__}\n")

    print(
        f"Resultados em {args.output_dir} ({len(questions)} perguntas, {failures} falhas)"
    )
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
