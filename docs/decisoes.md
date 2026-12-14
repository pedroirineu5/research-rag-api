# Registro de decisões arquiteturais

Formato: ADR simplificado. Status possíveis: **Aceita**, **Substituída por Dxx**, **Descartada**.
Decisões substituídas são mantidas para preservar o histórico do raciocínio.

Sessão de planejamento inicial: **2026-11-16**.

## Resumo

| # | Decisão | Status |
|---|---|---|
| D01 | Chatbot de regras e criação de personagens de RPG, com 2 sistemas | Substituída por D30 |
| D02 | Os 2 sistemas são bases independentes; o usuário escolhe o sistema | Substituída por D30 |
| D03 | Um sistema com conteúdo aberto + um nacional/comercial; PDFs fora do git | Substituída por D30 |
| D04 | Perguntas e respostas em PT; livros no idioma original | Substituída por D29 |
| D05 | Provider abstrato (API externa + Ollama depois) | Substituída por D18 |
| D06 | PostgreSQL + pgvector como vector store | Substituída por D18 |
| D07 | Pipeline de RAG próprio | Substituída por D18 |
| D08 | Ingestão por linha de comando, síncrona, sem fila | Aceita (ajustada por D18 e D26) |
| D09 | Chunking fixo como baseline experimental | Substituída por D18 |
| D10 | Criação de personagem apenas conversacional no MVP | Aceita |
| D11 | Histórico salvo no banco; janela das últimas N mensagens | Aceita (detalhada em D21) |
| D12 | Autenticação JWT, isolamento por usuário, throttling | Aceita (ajustada por D26) |
| D13 | Resposta única em JSON com fontes; streaming depois | Aceita (ajustada por D26) |
| D14 | Avaliação técnica com dataset "golden" e métricas de recuperação | Substituída por D32 |
| D15 | Apps Django por domínio + camada de serviço | Substituída por D26 |
| D16 | Docker só para o PostgreSQL; uv; .env; pytest; ruff | Aceita (ajustada por D18 e D26) |
| D17 | Grounding estrito, com recusa explícita e prompt versionado | Aceita (citação revista em D20) |
| D18 | RAG gerenciado: OpenAI Responses API + File Search | Aceita |
| D19 | Um Vector Store por sistema de RPG | Aceita |
| D20 | Citação por livro + trecho recuperado, sem página no MVP | Aceita |
| D21 | PostgreSQL como fonte da verdade da conversa; salvar `response_id` | Aceita |
| D22 | Avaliação com jogadores: questionário SUS + feedback 👍/👎 | Aceita |
| D23 | Frontend Next.js mínimo antes da avaliação | Aceita |
| D24 | Deploy simples antes da avaliação (acesso remoto) | Aceita (plataforma pendente) |
| D25 | Estrutura da pasta `/docs` | Aceita |
| D26 | FastAPI como framework do backend | Aceita |
| D27 | SQLAlchemy, Alembic e JWT para a fundação | Aceita |
| D28 | Ingestão em duas etapas com IDs persistidos | Aceita |
| D29 | Idioma de resposta configurado por sistema | Aceita |
| D30 | MVP com um único SRD | Aceita |
| D31 | Modelo e limites da API de chat | Aceita |
| D32 | RAG A e protocolo de comparação técnica | Aceita |

---

## D01 — Propósito do sistema
- **Status:** Substituída por D30
- **Decisão original:** chatbot que responde dúvidas de regras e orienta a criação de personagens de RPG de mesa, com base nos livros (PDF) de 2 sistemas.

## D02 — Papel dos 2 sistemas
- **Status:** Substituída por D30
- **Contexto:** os 2 sistemas existem para avaliar melhor os resultados.
- **Decisão:** os 2 livros são bases **independentes**. O usuário escolhe em qual sistema está perguntando e a busca considera só aquele livro.
- **Alternativas:** o bot comparar os sistemas entre si; buscar nos dois livros ao mesmo tempo.
- **Consequências:** as regras dos sistemas não se misturam. Dá para comparar o desempenho entre os sistemas.

## D03 — Sistemas e licenças
- **Status:** Substituída por D30
- **Decisão original:** um sistema com conteúdo aberto (ex.: D&D 5e SRD 5.1, CC-BY) e um nacional/comercial que o autor possui (ex.: Tormenta20, Ordem Paranormal).
- **Situação atual:** Dungeons & Dragons SRD 5.2.1, licenciado sob CC BY 4.0, está indexado na OpenAI. Os PDFs ficam fora do repositório git.

## D04 — Idioma
- **Status:** Substituída por D29
- **Decisão original:** o usuário pergunta em português e o bot responde sempre em português. Os livros ficam no idioma original.

## D05 — Provider de LLM/embeddings abstrato
- **Status:** Substituída por D18
- **Decisão original:** interface trocável, começando com API externa e testando Ollama depois.

## D06 — PostgreSQL + pgvector
- **Status:** Substituída por D18
- **Decisão original:** um único banco para os dados do Django e os vetores.
- **Situação atual:** o PostgreSQL armazena os dados da aplicação. Os vetores ficam nos Vector Stores da OpenAI.

## D07 — Pipeline de RAG próprio
- **Status:** Substituída por D18
- **Decisão original:** serviços próprios de extração, chunking, embeddings e busca, sem LangChain/LlamaIndex.

## D08 — Ingestão por linha de comando
- **Status:** Aceita (ajustada por D18 e D26)
- **Decisão:** comando local em Python, síncrono e sem fila. O comando **envia o PDF ao Vector Store** do sistema e salva no banco os IDs (`file_id`, `vector_store_id`), o status e a estratégia de chunking usada.
- **Plano anterior:** usar um management command do Django.
- **Alternativas:** upload via endpoint com Celery; upload pelo Django Admin.
- **Consequências:** é reprodutível e não expõe upload de arquivo na API.

## D09 — Chunking fixo como baseline experimental
- **Status:** Substituída por D18
- **Situação atual:** usa a `chunking_strategy` da OpenAI (padrão `auto`: 800 tokens, overlap 400), registrada no banco a cada ingestão.

## D10 — Escopo da criação de personagens
- **Status:** Aceita
- **Decisão:** no MVP, apenas conversa (perguntas de regras e orientação da criação em texto). A ficha estruturada e salva fica no backlog.
- **Consequências:** não precisamos de modelo de dados de ficha por sistema nem de validação de regras.

## D11 — Memória da conversa
- **Status:** Aceita (detalhada em D21)
- **Decisão:** salvar `Conversation` e `Message` no banco e enviar as últimas N mensagens ao LLM. A reescrita da pergunta com base no histórico fica como melhoria futura.

## D12 — Autenticação e controle de uso
- **Status:** Aceita (ajustada por D26)
- **Decisão:** login com emissão e renovação de JWT. Cada usuário só acessa as próprias conversas. Limite de requisições por usuário para controlar o custo da API.
- **Plano anterior:** usar Simple JWT e o throttling do DRF.
- **Alternativas consideradas no plano inicial:** TokenAuthentication do DRF, sessão ou acesso sem autenticação.
- **Consequências:** funciona bem com um frontend separado (D23).

## D13 — Entrega da resposta
- **Status:** Aceita (ajustada por D26)
- **Decisão:** o cliente faz um `POST` e recebe uma única resposta JSON, com o texto e as fontes. Avaliar streaming (SSE) na Fase 4.
- **Consequências:** o FastAPI roda em um servidor ASGI. A resposta única em JSON funciona tanto com `def` quanto com `async def`.

## D14 — Avaliação técnica (dataset "golden")
- **Status:** Substituída por D32
- **Histórico:** com D18 a recuperação era opaca e o foco inicial passou para a utilidade aos jogadores (D22). D32 retoma a avaliação técnica no TCC.

## D15 — Organização do projeto Django
- **Status:** Substituída por D26
- **Decisão original:** apps por domínio:
  - `accounts`: usuários.
  - `knowledge`: `RpgSystem` (com `vector_store_id`), `Document`, registro de ingestões.
  - `chat`: `Conversation`, `Message`, citações, feedback.
  - Camada de serviço para a integração com a OpenAI (ingestão e consulta), sem depender de views.
- **Consequências:** as views do DRF ficam finas (validar → chamar serviço → serializar). O serviço é reutilizado pelo endpoint, pelos commands e pelos testes (com a OpenAI mockada).

## D16 — Ambiente e ferramentas
- **Status:** Aceita (ajustada por D18 e D26)
- **Decisão:** Docker Compose **apenas para o PostgreSQL** (com D18, o pgvector deixou de ser necessário). FastAPI roda local com `uv` (lockfile). Configuração por variáveis de ambiente (`.env` fora do git). Testes de API com `pytest` e `TestClient`, lint e formatação com `ruff`.
- **Plano anterior:** executar Django localmente e usar `pytest-django` nos testes.

## D17 — Comportamento da resposta (grounding)
- **Status:** Aceita (a forma de citação foi revista em D20)
- **Decisão:** responder só com base nos trechos recuperados. Se o contexto não bastar, dizer que não encontrou nas regras, sem inventar. O prompt fica **versionado no código**.
- **Motivo:** o LLM já conhece sistemas populares de memória e poderia responder fora do livro.

## D18 — RAG gerenciado com OpenAI File Search
- **Status:** Aceita
- **Contexto:** o objetivo do artigo é resolver o problema o mais rápido possível com a tecnologia disponível, não comparar técnicas de RAG.
- **Decisão:** usar a **OpenAI Responses API** com a ferramenta **File Search** e Vector Stores hospedados. A OpenAI faz extração, chunking, embeddings, busca e geração.
- **Alternativas:** pipeline próprio com pgvector (D06/D07); LangChain/LlamaIndex.
- **Consequências:**
  - ✅ MVP muito mais rápido, com menos código.
  - ❌ Dependência de um único fornecedor (lock-in). A recuperação é caixa-preta.
  - ❌ Sem número de página nativo (ver D20). O chunking só permite ajustar tamanho e overlap.
  - ❌ Custo de armazenamento dos Vector Stores, além do custo por uso. O livro comercial fica nos servidores da OpenAI.

## D19 — Um Vector Store por sistema
- **Status:** Aceita
- **Decisão:** cada `RpgSystem` tem seu próprio Vector Store. O backend passa ao File Search apenas o `vector_store_id` do sistema escolhido na conversa.
- **Alternativas:** um Vector Store único com filtro por atributo; um único store sem filtro.
- **Consequências:** isolamento garantido entre os sistemas. Dá para reingerir um livro sem afetar o outro.

## D20 — Citações
- **Status:** Aceita
- **Decisão:** citar **livro + trecho recuperado**, usando `include=["file_search_call.results"]` da Responses API. Sem número de página no MVP.
- **Alternativas:** pré-processar o PDF com marcadores `[Página N]` (fica no backlog).

## D21 — Estado da conversa
- **Status:** Aceita
- **Decisão:** o PostgreSQL armazena `Conversation` e `Message` como fonte da verdade. O backend envia as últimas N mensagens como input e salva o `response_id` da OpenAI na mensagem para depuração.
- **Alternativas:** estado na OpenAI (`previous_response_id` / Conversations API).
- **Consequências:** controle do custo pela janela de mensagens, sem depender da retenção da OpenAI. O frontend lista as conversas pela API.

## D22 — Avaliação com jogadores
- **Status:** Aceita
- **Decisão:** avaliação de usabilidade e satisfação com jogadores reais:
  - Questionário externo padronizado, com a escala **SUS** (ex.: Google Forms).
  - Feedback 👍/👎 por resposta, salvo pela API e exportável para análise.
- **Consequências:** exige um frontend usável (D23) e deploy (D24). Por ser pesquisa com pessoas, é preciso alinhar consentimento e ética com o orientador (ver pendências).

## D23 — Frontend antes da avaliação
- **Status:** Aceita
- **Decisão:** frontend mínimo em Next.js (login, escolha do sistema, conversa, feedback) construído antes da avaliação.
- **Alternativas:** templates do Django temporários; bot no Discord.

## D24 — Deploy antes da avaliação
- **Status:** Aceita (plataforma pendente)
- **Decisão:** deploy simples da API e do frontend para que os jogadores acessem remotamente.

## D25 — Estrutura da documentação
- **Status:** Aceita
- **Decisão:** `docs/README.md` (visão geral), `docs/decisoes.md` (este registro) e `docs/fases.md` (roadmap).

## D26 — FastAPI no backend
- **Status:** Aceita em 2026-11-18
- **Contexto:** o backend está em planejamento. O projeto também servirá para aprender FastAPI desde a primeira rota.
- **Decisão:** usar FastAPI para as rotas HTTP e Pydantic para os contratos de entrada e saída. Organizar o código por domínio (`accounts`, `knowledge`, `chat`) conforme as funcionalidades forem implementadas. Manter a integração com a OpenAI em serviços que possam ser chamados pelas rotas e pela linha de comando.
- **Alternativa considerada:** seguir o plano inicial com Django e DRF.
- **Consequências:** a primeira etapa é uma API local com uma rota simples. A escolha da camada de persistência, da ferramenta de migrações e das bibliotecas de autenticação fica para a Fase 0, depois da primeira rota. O mecanismo de limitação de requisições será definido na Fase 2.

## D27 — Persistência e autenticação da Fase 0
- **Status:** Aceita em 2026-11-26
- **Decisão:** usar SQLAlchemy 2.x com PostgreSQL via Psycopg, migrações Alembic, senhas com Argon2 via pwdlib e tokens JWT HS256 via PyJWT. O cadastro e o login usam JSON. Access tokens duram 15 minutos e refresh tokens, 7 dias.
- **Consequências:** testes de API usam SQLite em memória e substituem a sessão do banco. A chave JWT vem de `JWT_SECRET_KEY` e precisa ter pelo menos 32 caracteres. Nesta fase, refresh tokens não são revogados nem rotacionados; isso exige estado adicional se necessário depois.

## D28 — Ingestão em duas etapas com IDs persistidos
- **Status:** Aceita em 2026-11-26
- **Decisão:** o comando local registra cada sistema no PostgreSQL; ao ingerir um PDF, cria um Vector Store para o sistema caso ainda não exista, envia o arquivo à OpenAI, salva o `file_id` e aguarda a indexação pelo SDK. O `vector_store_id` é salvo antes do upload e o `file_id` antes da indexação. A estratégia de chunking retornada e o status final são registrados em `Document`.
- **Consequências:** falhas ficam registradas no banco e os testes substituem a OpenAI por um cliente falso. Reexecutar a ingestão cria um novo registro e pode enviar o arquivo novamente; o operador deve consultar o histórico antes de repetir o comando.

## D29 — Idioma de resposta por sistema
- **Status:** Aceita em 2026-11-26
- **Decisão:** registrar separadamente `language` (idioma do livro) e `response_language` (idioma das respostas). Para Dungeons & Dragons SRD 5.2.1, ambos são `en`. O chat usa `response_language` no prompt para responder em inglês. O padrão para novos sistemas continua `pt-BR`, até decisão específica.
- **Consequências:** a regra antiga de resposta sempre em português (D04) deixa de valer.

## D30 — MVP com um único SRD
- **Status:** Aceita em 2026-11-26
- **Decisão:** entregar e avaliar o MVP apenas com o PDF do Dungeons & Dragons SRD 5.2.1. Os planos de dois sistemas e de livro comercial (D01–D03) deixam de ser requisitos para concluir as fases. A estrutura de banco continua capaz de receber outros sistemas no futuro.
- **Consequências:** a Fase 1 está concluída com um Vector Store; o roteiro e a análise da avaliação não comparam sistemas.

## D31 — Modelo e limites da API de chat
- **Status:** Aceita em 2026-11-26
- **Decisão:** usar `gpt-6-luna` por padrão, configurável por `OPENAI_MODEL`. Enviar as últimas 10 mensagens, pedir até 5 resultados de File Search e limitar a resposta a 1200 tokens. Forçar uma chamada de File Search e recusar quando nenhum trecho do arquivo registrado sustentar a resposta. Limitar a 30 perguntas por usuário em uma hora, configurável por `CHAT_REQUESTS_PER_HOUR`. Guardar o histórico no PostgreSQL e chamar a Responses API com `store=False`.
- **Consequências:** o controle de uso é compartilhado entre instâncias via PostgreSQL. O orçamento mensal total fica para a configuração de produção da Fase 5. O `response_id` é guardado para diagnóstico, mas a resposta não fica armazenada na OpenAI para consulta posterior.

## D32 — RAG A e comparação técnica

- **Decisão:** manter File Search como padrão do chat e oferecer ChromaDB como opção do RAG A na mesma API. O corpus é o PDF oficial do SRD 5.2.1. Os chunks preservam página física e seção principal. As fontes da resposta com contexto explícito correspondem aos identificadores citados pelo modelo e validados contra o contexto enviado.
- **Protocolo:** executar perguntas isoladas e gerar respostas em português do Brasil. Usar o mesmo PDF, dataset, modelo, prompt, formato de evidência e orçamento nas três variantes. Na etapa do RAG OpenAI, usar busca direta no Vector Store. Compartilhar embeddings e segmentação entre RAG A e B, salvo justificativa registrada.
- **Consequências:** publicar o Chroma pela CLI e executar o benchmark fora da API. Validar o piloto e congelar as configurações antes das 100 perguntas. [Operação e protocolo do RAG A](rag-a.md)

---

## Pendências

| Pendência | Impacta | Quando resolver |
|---|---|---|
| Definir orçamento mensal total da OpenAI | D18, D31 | Antes do deploy da Fase 5 |
| Alinhar o método de avaliação com o orientador: consentimento (TCLE), necessidade de comitê de ética e LGPD dos dados dos participantes | D22 | Antes da Fase 6 |
| Plataforma de deploy | D24 | Antes da Fase 5 |
