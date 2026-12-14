import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from time import perf_counter

from openai import OpenAI

from app.chat.prompt import grounding_prompt, refusal_text
from app.chat.schemas import Source
from app.knowledge.rag_a import ENCODING, RetrievedChunk

MAX_CONTEXT_TOKENS = 3000
MAX_OUTPUT_TOKENS = 1200
REASONING_EFFORT = "low"
SOURCE_REFERENCE = re.compile(r"\[T[0-9]+\]")


@dataclass(frozen=True)
class CitedSource:
    reference: str
    chunk_id: str
    source: Source


@dataclass
class GroundedRun:
    retrieved: list[RetrievedChunk] = field(default_factory=list)
    context: str | None = None
    response_id: str | None = None
    response_model: str | None = None
    generated_answer: str | None = None
    answer: str | None = None
    citations: list[CitedSource] = field(default_factory=list)
    retrieval_ms: float | None = None
    total_ms: float | None = None


class GroundedError(RuntimeError):
    def __init__(self, stage: str, run: GroundedRun) -> None:
        super().__init__(f"Falha no RAG durante {stage}")
        self.stage = stage
        self.run = run


def get_chat_client() -> OpenAI:
    return OpenAI(timeout=60.0, max_retries=1)


def get_generation_model() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-6-luna")


def build_context(
    chunks: Sequence[RetrievedChunk], max_tokens: int
) -> tuple[str, dict[str, RetrievedChunk]]:
    from tiktoken import get_encoding

    encoding = get_encoding(ENCODING)
    context = ""
    included = {}
    for rank, chunk in enumerate(chunks, start=1):
        reference = f"[T{rank}]"
        block = f"{reference}\n{chunk.text}"
        candidate = f"{context}\n\n{block}" if context else block
        if len(encoding.encode_ordinary(candidate)) > max_tokens:
            break
        context = candidate
        included[reference] = chunk
    return context, included


def _set_grounded_answer(
    run: GroundedRun,
    included: dict[str, RetrievedChunk],
    system_name: str,
    response_language: str,
) -> None:
    refusal = refusal_text(response_language)
    generated = (run.generated_answer or "").strip()
    references = list(dict.fromkeys(SOURCE_REFERENCE.findall(generated)))
    answer = re.sub(
        r"[ \t]+([.,;:!?])", r"\1", SOURCE_REFERENCE.sub("", generated)
    ).strip()
    if (
        answer == refusal
        or not answer
        or not references
        or any(reference not in included for reference in references)
    ):
        run.answer = refusal
        return

    run.answer = answer
    for reference in references:
        chunk = included[reference]
        run.citations.append(
            CitedSource(
                reference=reference,
                chunk_id=chunk.id,
                source=Source(
                    book=system_name,
                    filename=chunk.filename,
                    excerpt=chunk.text[:1000],
                    file_id=chunk.file_id,
                    page=chunk.page,
                    section=chunk.section,
                ),
            )
        )


def answer_with_context(
    *,
    question: str,
    system_name: str,
    response_language: str,
    client: OpenAI,
    model: str,
    retrieve: Callable[[str], list[RetrievedChunk]],
    history: Sequence[dict[str, str]] = (),
    max_context_tokens: int = MAX_CONTEXT_TOKENS,
) -> GroundedRun:
    start = perf_counter()
    run = GroundedRun()
    stage = "retrieval"
    try:
        try:
            run.retrieved = retrieve(question)
        finally:
            run.retrieval_ms = (perf_counter() - start) * 1000

        stage = "context"
        context, included = build_context(run.retrieved, max_context_tokens)
        user_input = json.dumps(
            {"question": question, "evidence": context}, ensure_ascii=False
        )
        instructions = grounding_prompt(
            system_name, response_language, explicit_context=True
        )
        stage = "generation"
        run.context = context
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=[*history, {"role": "user", "content": user_input}],
            max_output_tokens=MAX_OUTPUT_TOKENS,
            reasoning={"effort": REASONING_EFFORT},
            store=False,
        )
        run.response_id = response.id
        run.response_model = response.model
        if response.status != "completed":
            raise RuntimeError(f"Resposta incompleta: {response.status}")
        run.generated_answer = response.output_text
        stage = "citations"
        _set_grounded_answer(run, included, system_name, response_language)
        return run
    except Exception as exc:
        raise GroundedError(stage, run) from exc
    finally:
        run.total_ms = (perf_counter() - start) * 1000
