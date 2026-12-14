# RAG A do Polaris

O RAG A indexa o PDF oficial do SRD 5.2.1 em inglês com LangChain, embeddings da OpenAI e Chroma persistente em disco. O chat mantém o histórico e o idioma do sistema. A busca usa a pergunta atual no idioma em que o usuário a digitou. A avaliação usa perguntas independentes e respostas em português do Brasil.

## Preparar o índice e o chat

Use Python 3.13 e `uv sync --locked`. Baixe o [PDF oficial do SRD 5.2.1](https://media.dndbeyond.com/compendium-images/srd/5.2/SRD_CC_v5.2.1.pdf) em `data/`. A CLI confere o SHA-256 antes de gerar embeddings. O comando usa a configuração de desenvolvimento e faz chamadas à OpenAI. Na primeira execução, o `tiktoken` pode baixar o vocabulário público `cl100k_base`.

```bash
uv run --locked --env-file .envs/dev/.env.dev python -m app.knowledge.cli index-rag-a \
  --pdf data/SRD_CC_v5.2.1.pdf --index-dir data/rag-a/index
```

O manifesto do índice guarda o hash do PDF, a contagem de chunks e os parâmetros de indexação. Uma execução idêntica reaproveita o índice. Para uma configuração incompatível, use outro diretório. Use o Chroma embutido em um processo por vez sobre o mesmo diretório e rode o benchmark em uma sessão separada do chat.

No ambiente da API, configure `RAG_BACKEND=chroma` e `RAG_A_INDEX_DIR=data/rag-a/index`. O sistema `dnd-srd-5-2-1` precisa estar cadastrado. No modo Chroma, o cadastro pode existir sem Vector Store da OpenAI. Os endpoints mantêm o formato das fontes, com `page` e `section` quando conhecidos. `RAG_BACKEND=openai` seleciona o File Search e é o padrão.

## Configuração inicial

- `text-embedding-3-small` com 1.536 dimensões.
- Segmentação recursiva por página, com até 500 tokens e 75 tokens de sobreposição, usando `cl100k_base`. A seção é a entrada principal do sumário. A página física começa em 1.
- Distância cosseno no Chroma, com cinco resultados no piloto. A distância bruta é registrada como `cosine_distance` e valores menores indicam maior proximidade.
- Até 3.000 tokens de evidência, com trechos inteiros na ordem da recuperação. Resposta limitada a 1.200 tokens, com `reasoning=low` e `store=False`.

## Rodar o piloto e congelar a avaliação

Prepare um CSV UTF-8 com o cabeçalho `id,pergunta` e IDs únicos. Use até 12 perguntas para o piloto, escolhidas fora das 100 do conjunto final. Inclua evidências em tabelas, termos em português e perguntas sem resposta no SRD. Guarde o gabarito em arquivo separado para a correção por ID. Rode os comandos na raiz do backend.

```bash
uv run --locked --env-file .envs/dev/.env.dev python -m scripts.benchmark_rag pilot \
  --questions data/perguntas-piloto.csv --output-dir data/rag-a/piloto-01
```

Cada execução grava um manifesto e um `results.jsonl`. Cada linha tem a resposta do modelo e a resposta após validar citações, os resultados completos da busca com distância e posição, o texto exato do campo de evidência enviado ao modelo, as fontes citadas, os tempos em milissegundos e a etapa e classe de eventual falha. Uma recusa por falta de evidência é um resultado válido. Após uma falha técnica, o script continua com as perguntas seguintes. O tempo de busca abrange embedding e consulta vetorial. O tempo total vai até a verificação das citações.

Revise a extração, a pertinência dos trechos, as páginas, as citações e as recusas. Se ajustar `--top-k` ou `--context-tokens`, repita o piloto e use os mesmos valores ao congelar e rodar o benchmark. Depois de validar o piloto, registre o protocolo com as 100 perguntas finais e o commit da implementação. `freeze` verifica a configuração, a ausência de falhas técnicas no piloto e a ausência de perguntas repetidas entre os conjuntos após normalização. `final` confere o protocolo antes da primeira chamada ao modelo.

```bash
uv run --locked --env-file .envs/dev/.env.dev python -m scripts.benchmark_rag freeze \
  --questions data/perguntas.csv --pilot-manifest data/rag-a/piloto-01/manifest.json \
  --protocol data/rag-a/protocolo.json

uv run --locked --env-file .envs/dev/.env.dev python -m scripts.benchmark_rag final \
  --questions data/perguntas.csv --protocol data/rag-a/protocolo.json \
  --output-dir data/rag-a/benchmark-01
```

Na comparação, o RAG OpenAI deve usar busca direta em um Vector Store comprovadamente indexado com o mesmo PDF e chamar a geração com contexto explícito. RAG A e B compartilham embeddings e segmentação. Compare qualidade das respostas, suporte das citações, recusas, falhas e latências. Distâncias e escores de serviços diferentes têm escalas próprias. Para calcular `Recall@k`, julgue previamente quais evidências são relevantes para cada pergunta. A atribuição do corpus está em [Licenças](licencas.md).
