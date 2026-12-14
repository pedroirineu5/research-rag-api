# Polaris API

API FastAPI para conversar em inglês sobre regras e criação de personagens usando o Dungeons & Dragons SRD 5.2.1. O PDF está indexado no File Search da OpenAI; usuários, conversas e mensagens ficam no PostgreSQL. A [variante experimental RAG A](docs/rag-a.md) usa LangChain e ChromaDB e tem um script de avaliação independente.

## Executar com Docker

Requisitos: Docker com Compose. Desenvolvimento e produção usam arquivos de ambiente e volumes PostgreSQL independentes. Os arquivos `envs/.env.dev` e `envs/.env.prod` contêm segredos e não devem ser versionados. O arquivo `.env` original continua sendo usado apenas na execução local sem Docker.

### Comandos com Make

Instale GNU Make e Docker Compose; no Windows, use GNU Make no PowerShell ou no terminal do WSL. Execute os comandos na raiz do projeto. `make` usa desenvolvimento por padrão; acrescente `ENV=prod` para produção.

```text
make build                      # constrói as imagens
make migrate                    # aplica as migrações existentes
make start                      # inicia os serviços
make stop                       # para os serviços, preservando o banco
make restart                    # reinicia os serviços
make logs                       # acompanha os logs da API
make ps                         # mostra o estado dos serviços
make makemigrations MESSAGE="adiciona feedback"  # gera migração no desenvolvimento
make build ENV=prod             # constrói para produção
make migrate ENV=prod           # aplica migrações de produção manualmente
make start ENV=prod             # inicia produção
```

Crie migrações no desenvolvimento depois de alterar os modelos e de aplicar as migrações existentes. O Alembic compara os modelos com o banco de desenvolvimento; revise o arquivo gerado em `alembic/versions/` antes de aplicá-lo. `makemigrations` sempre usa desenvolvimento, mesmo com `ENV=prod`. No Linux, se seu UID/GID não for 1000, ajuste a propriedade do arquivo gerado usando `make makemigrations MIGRATION_USER=UID:GID MESSAGE="descrição"` (substitua UID e GID pelos números do usuário).

### Desenvolvimento

Se ainda não existir um `envs/.env.dev`, crie-o com:

```bash
cp envs/.env.dev.example envs/.env.dev
```

Edite `envs/.env.dev`: configure `OPENAI_API_KEY` e substitua `JWT_SECRET_KEY` por uma chave aleatória de pelo menos 32 caracteres (por exemplo, gerada com `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`). Depois:

```bash
docker compose -f docker-compose.dev.yml build
docker compose -f docker-compose.dev.yml run --rm api alembic upgrade head
docker compose -f docker-compose.dev.yml up -d
```

A API fica em http://localhost:8002/docs e o código é recarregado ao ser alterado. Acompanhe com `docker compose -f docker-compose.dev.yml logs -f api` e pare com `docker compose -f docker-compose.dev.yml down`. O volume do banco permanece após `down`.

### Produção

Se ainda não existir um `envs/.env.prod`, crie-o com:

```bash
cp envs/.env.prod.example envs/.env.prod
```

Configure no `envs/.env.prod` uma chave da OpenAI, uma chave JWT diferente da de desenvolvimento e uma senha PostgreSQL forte. Use uma senha alfanumérica para evitar caracteres que precisariam de codificação na URL; coloque a mesma senha em `POSTGRES_PASSWORD` e `DATABASE_URL`. Em uma instalação existente, alterar a senha no arquivo não altera automaticamente a senha já salva no volume do PostgreSQL.

Aplique as migrações **manualmente antes de iniciar ou atualizar a API**, após criar a imagem:

```bash
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml run --rm api alembic upgrade head
docker compose -f docker-compose.prod.yml up -d
```

A API escuta somente em http://localhost:8001. Para acesso externo, configure um proxy reverso com HTTPS e um domínio; essa configuração de deploy não está incluída. Acompanhe com `docker compose -f docker-compose.prod.yml logs -f api` e pare com `docker compose -f docker-compose.prod.yml down`. Planeje backup e recuperação do volume antes de usar dados reais. Não use `down -v` se quiser preservar o banco.

Cada banco começa vazio: o registro local do SRD existente não é copiado para os novos volumes, e o Vector Store precisa estar acessível pela chave do ambiente correspondente. Evite ingerir novamente sem verificar a base, pois isso pode criar arquivos e custos adicionais.

### Execução sem Docker para a API

O fluxo anterior permanece disponível com Python 3.13 e `uv`: copie `envs/.env.example` para `.env` e configure-o, inicie o PostgreSQL com `docker compose up -d --wait postgres`, execute `uv run alembic upgrade head` e inicie `uv run uvicorn main:app --reload`. Esse banco é separado dos volumes dos novos ambientes Docker.

## Autenticação

### Collection do Postman

Importe [Polaris-API.postman_collection.json](postman/Polaris-API.postman_collection.json) no Postman. Nas variáveis da collection, ajuste `base_url`, `email` e `password` (para produção local, use a porta `8001`). Cadastre o usuário e execute **Entrar**: os tokens serão salvos automaticamente. Se o usuário já existir, faça apenas o login; **Renovar access token** atualiza o token de acesso.

Execute **Listar sistemas** e ajuste `system_slug` para um sistema disponível. **Criar conversa** salva o ID para as requisições seguintes. O banco deve estar migrado e o sistema indexado; enviar mensagens requer a configuração da OpenAI e pode gerar custos. Evite compartilhar a collection com credenciais ou tokens preenchidos.

| Método | Rota | Corpo | Resultado |
|---|---|---|---|
| POST | `/accounts/register` | `{"email":"player@example.com","password":"senha-com-8-ou-mais"}` | Usuário criado (`201`) |
| POST | `/accounts/login` | Email e senha no mesmo formato | `access_token` e `refresh_token` |
| POST | `/accounts/refresh` | `{"refresh_token":"..."}` | Novo `access_token` |
| GET | `/accounts/me` | Header `Authorization: Bearer <access_token>` | Dados do usuário |

O access token dura 15 minutos; o refresh token, 7 dias. O cadastro retorna `409` para email já usado. Tokens inválidos ou com tipo incorreto retornam `401`.

## Base de conhecimento

Os comandos abaixo usam o ambiente local sem Docker. Para executá-los no ambiente de desenvolvimento conteinerizado, use `docker compose -f docker-compose.dev.yml run --rm api python -m app.knowledge.cli ...`; para ingestão de um PDF, disponibilize o arquivo dentro de `/app`, por exemplo na pasta local `data/`.

Antes de enviar livros, confirme que seus termos de uso permitem o armazenamento na OpenAI e configure `OPENAI_API_KEY` no `.env`. Os PDFs ficam fora do Git. Segundo os [controles de dados da OpenAI](https://developers.openai.com/api/docs/guides/your-data), arquivos e Vector Stores permanecem armazenados até a exclusão; dados da API não são usados para treinar modelos por padrão.

```bash
uv run alembic upgrade head
uv run python -m app.knowledge.cli register --slug sistema-a --name "Nome do sistema" --language pt-BR
uv run python -m app.knowledge.cli ingest --slug sistema-a --pdf /caminho/para/livro.pdf
uv run python -m app.knowledge.cli list
```

Para reutilizar um Vector Store já existente na OpenAI em um banco novo (sem reenviar o PDF nem gerar novo custo), cadastre o sistema e use `link`:

```bash
# Sincroniza automaticamente os arquivos já indexados (requer OPENAI_API_KEY)
uv run python -m app.knowledge.cli link --slug dnd-srd-5-2-1 --vector-store-id vs_...

# Ou vincula manualmente sem chamar a API da OpenAI
uv run python -m app.knowledge.cli link --slug dnd-srd-5-2-1 --vector-store-id vs_... --file-id file-... --filename SRD_CC_v5.2.1.pdf
```

O SRD 5.2.1 já foi ingerido. Esses comandos servem para adicionar outro sistema no futuro. Cada sistema recebe seu próprio Vector Store. Consulte `list` antes de repetir uma ingestão, pois cada execução pode reenviar o PDF e gerar custo.

O sistema `dnd-srd-5-2-1` usa o SRD 5.2.1 e responde em inglês. Veja a [atribuição exigida pela licença](docs/licencas.md).

## Conversar pela API

Faça login e use o `access_token` no header `Authorization: Bearer <token>`:

| Método | Rota | Corpo | Resultado |
|---|---|---|---|
| GET | `/systems` | — | Sistemas prontos para conversa |
| POST | `/conversations` | `{"system_slug":"dnd-srd-5-2-1"}` | Nova conversa |
| GET | `/conversations` | — | Conversas do usuário |
| GET | `/conversations/{id}` | — | Histórico da conversa |
| POST | `/conversations/{id}/messages` | `{"content":"What is the Longbow's range?"}` | Resposta em inglês com trechos do SRD |

O chat usa `gpt-6-luna` por padrão; `OPENAI_MODEL` permite mudar o modelo. O limite padrão é de 30 perguntas por usuário em uma hora, configurável por `CHAT_REQUESTS_PER_HOUR`. O modelo recebe as últimas 10 mensagens e até 5 trechos recuperados. Se nenhum trecho do SRD sustentar a resposta, a API devolve uma recusa explícita.

## Verificar

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

Os testes usam SQLite em memória; a configuração local usa PostgreSQL. As migrações estão em `alembic/versions/` e os testes de ingestão substituem a OpenAI por um cliente falso.
