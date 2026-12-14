import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.knowledge.rag_a import RetrievedChunk
from scripts import benchmark_rag


def test_benchmark_records_context_and_continues_after_provider_failures() -> None:
    chunk = RetrievedChunk(
        "chunk",
        "Longbow 150/600 feet",
        "srd",
        "SRD.pdf",
        91,
        "Equipment",
        0.25,
        "cosine_distance",
    )
    omitted = RetrievedChunk("second", "A very long chunk " * 100, "srd", "SRD.pdf")
    requests = []

    def retrieve(question):
        if question == "A busca falha?":
            raise TimeoutError("private provider details")
        return [chunk, omitted]

    def generate(**kwargs):
        requests.append(kwargs)
        question = json.loads(kwargs["input"][0]["content"])["question"]
        if question == "A geração falha?":
            raise ConnectionError("private provider details")
        return SimpleNamespace(
            status="completed",
            id="resp_benchmark",
            model="test-model-snapshot",
            output_text=(
                "Trecho fora do contexto [T2]"
                if question == "Referência inválida?"
                else "O alcance é 150/600 pés. [T1]"
            ),
        )

    questions = [
        ("a", "A busca falha?"),
        ("b", "A geração falha?"),
        ("c", "Referência inválida?"),
        ("d", "Qual o alcance?"),
    ]
    output = io.StringIO()
    assert (
        benchmark_rag.run_questions(
            questions,
            output,
            client=SimpleNamespace(responses=SimpleNamespace(create=generate)),
            retrieve=retrieve,
            model="test-model",
            context_tokens=40,
        )
        == 2
    )

    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [row["id"] for row in rows] == ["a", "b", "c", "d"]
    assert rows[0]["error"] == {"stage": "retrieval", "type": "TimeoutError"}
    assert rows[0]["context"] is None
    assert rows[1]["error"] == {"stage": "generation", "type": "ConnectionError"}
    assert rows[2]["answer"] == "Não encontrei isso nas regras fornecidas."
    assert rows[2]["citations"] == []
    assert rows[3]["citations"][0]["chunk_id"] == "chunk"
    assert rows[3]["response_model"] == "test-model-snapshot"
    assert [result["rank"] for result in rows[3]["retrieved"]] == [1, 2]
    assert rows[3]["retrieved"][0]["score"] == 0.25
    assert "private provider details" not in output.getvalue()
    for request, row in zip(requests, rows[1:], strict=True):
        assert "Brazilian Portuguese" in request["instructions"]
        assert len(request["input"]) == 1
        assert json.loads(request["input"][0]["content"]) == {
            "question": row["pergunta"],
            "evidence": row["context"],
        }
        assert row["context"] == "[T1]\nLongbow 150/600 feet"
        assert row["total_ms"] >= row["retrieval_ms"] >= 0


@pytest.mark.parametrize(
    "contents",
    ["id,pergunta,gabarito\na,pergunta,resposta\n", "id,pergunta\na,uma\na,outra\n"],
)
def test_rejects_answer_key_columns_and_duplicate_ids(
    tmp_path: Path, contents: str
) -> None:
    path = tmp_path / "questions.csv"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError):
        benchmark_rag.read_questions(path)


def test_final_requires_the_exact_frozen_dataset_and_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = {"generation_model": "test-model", "top_k": 5}
    monkeypatch.setattr(benchmark_rag, "_settings", lambda *args: settings)
    monkeypatch.setattr(benchmark_rag, "_commit", lambda: "test-commit")
    questions = tmp_path / "questions.csv"
    questions.write_text(
        "id,pergunta\n"
        + "".join(f"{number},Pergunta final {number}?\n" for number in range(100)),
        encoding="utf-8",
    )
    pilot = tmp_path / "pilot.json"
    pilot.write_text(
        json.dumps(
            {
                "mode": "pilot",
                "technical_failures": 0,
                "settings": settings,
                "question_hashes": benchmark_rag._question_hashes(
                    [("pilot", "Pergunta piloto?")]
                ),
            }
        ),
        encoding="utf-8",
    )
    protocol = tmp_path / "protocol.json"
    args = ["--questions", str(questions), "--protocol", str(protocol)]
    assert benchmark_rag.main(["freeze", "--pilot-manifest", str(pilot), *args]) == 0
    assert json.loads(protocol.read_text(encoding="utf-8"))["question_count"] == 100

    questions.write_text(
        questions.read_text(encoding="utf-8").replace(
            "Pergunta final 0?", "Outra pergunta?"
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        benchmark_rag, "get_chat_client", lambda: pytest.fail("called the model")
    )
    with pytest.raises(SystemExit) as exit_info:
        benchmark_rag.main(["final", "--output-dir", str(tmp_path / "out"), *args])
    assert exit_info.value.code == 1
    assert not (tmp_path / "out").exists()
