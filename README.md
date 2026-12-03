# Vértice — Sistema Preditivo de Risco de Evasão e Reprovação Escolar

Plataforma educacional orientada a dados para acompanhamento longitudinal de estudantes anonimizados, análise de avaliações (Mapa de Acertos), controle de participação e entregas de atividades, registro pedagógico, ingestão auditada de previsões de risco (Machine Learning) e construção segura de contexto para Assistente IA.

---

## Visão Geral da Arquitetura

- **Backend API (`backend/`)**: FastAPI, Pydantic v2, SQLAlchemy 2 (`postgresql+psycopg`) e migrações versionadas com Alembic.
- **Banco de Dados**: PostgreSQL 16 (produção/homologação e suíte de integração dedicada em banco isolado `*_test`).
- **Frontend Web (`frontend/`)**: Aplicação Streamlit integrada integralmente à API REST via `frontend/data/api_client.py` (sem dados mockados nas telas de produção).
- **CI/CD e Containers**: `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` e `.github/workflows/ci.yml`.

## AV3 — Análises de Negócios com Uso de Big Data

**Problema de negócio:** identificar cedo alunos em risco de **reprovação** e **evasão** escolar, base do sistema Vértice.
**Integrantes:** Camila Gomes Faleiro, Matheus Philip Sandes Nepomuceno, Rafael Araujo Valério e Yan Lucas Cunha Santa Izabel

### Base de dados
| Item | Informação |
|---|---|
| Nome | **Student Performance** (UCI Machine Learning Repository) |
| Link | https://archive.ics.uci.edu/dataset/320/student+performance |
| Download usado | https://archive.ics.uci.edu/static/public/320/student+performance.zip |
| Data de acesso | 02/12/2026 |
| Arquivos usados | `student-mat.csv` (Matemática) e `student-por.csv` (Português) |
| Registros × variáveis | 395 + 649 = **1.044** registros × 33 variáveis originais (+ `disciplina`, criada por nós) |
| Tamanho | ≈ 147 KB (CSVs brutos) — base inteira processada, sem amostragem e sem duplicação artificial |
| Volume efetivamente processado | 1.044 registros (100% da base). Arquivo tratado: `data/estudantes_tratado.parquet` (1.044 linhas × 38 colunas, ≈ 40 KB) |
| Licença | CC BY 4.0 (conforme a página do dataset na UCI) |
| Citação | Cortez, P. (2008). *Student Performance* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5TG7T |

> ⚠️ **Os arquivos brutos NÃO estão no repositório.** O notebook `01` baixa os dados da UCI por código e os salva em `data/raw/` (ignorada pelo Git).

### Ambiente de execução (análise AV3)

| Ferramenta | Versão |
|---|---|
| Python | 3.11 ou superior |
| pandas | ≥ 2.2 |
| numpy | ≥ 1.26 |
| matplotlib | ≥ 3.8 |
| seaborn | ≥ 0.13 |
| scipy | ≥ 1.11 |
| statsmodels | ≥ 0.14 |
| pyarrow | ≥ 15 |
| jupyter / nbconvert / ipykernel | ≥ 1.0 / ≥ 7 / ≥ 6 |

As dependências estão em [`notebooks/requirements.txt`](notebooks/requirements.txt) (versões mínimas aceitas). Para instalar: `pip install -r notebooks/requirements.txt`.

### Organização dos arquivos de análise
```
notebooks/
  legado/: primeira versão da análise e gerador do CSV de importação do Vértice; o tratamento final está nos notebooks 01–03
  01_importacao_qualidade_limpeza.ipynb   # baixa dados, mostra problemas de qualidade, trata e gera o .parquet
  02_exploratoria.ipynb                   # análise exploratória
  03_estatistica.ipynb                    # testes de hipótese, regressões e robustez
  requirements.txt                        # dependências da análise (Python 3.11+)
data/
  estudantes_tratado.parquet              # arquivo final tratado, lido pelos notebooks 02 e 03 (gerado pelo notebook 01)
  raw/                                    # CSVs baixados (não versionados)
resultados/
  tabelas/   # CSVs: prefixo 01_/02_/03_ = notebook que gerou a tabela
  figuras/   # PNGs: mesmo prefixo
```

### Como reproduzir

#### Alternativa A — Linux / macOS / Git Bash (`bash`)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r notebooks/requirements.txt
cd notebooks
jupyter nbconvert --to notebook --execute --inplace 01_importacao_qualidade_limpeza.ipynb
jupyter nbconvert --to notebook --execute --inplace 02_exploratoria.ipynb
jupyter nbconvert --to notebook --execute --inplace 03_estatistica.ipynb
```

#### Alternativa B — Windows (`PowerShell`)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r notebooks/requirements.txt
cd notebooks
jupyter nbconvert --to notebook --execute --inplace 01_importacao_qualidade_limpeza.ipynb
jupyter nbconvert --to notebook --execute --inplace 02_exploratoria.ipynb
jupyter nbconvert --to notebook --execute --inplace 03_estatistica.ipynb
```
> Caso o PowerShell bloqueie a ativação da `.venv`, execute antes uma única vez: `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`.

**Ordem obrigatória: 01 → 02 → 03** (02 e 03 leem `data/estudantes_tratado.parquet`). No Colab, basta enviar a pasta/clonar o repo e executar os notebooks na mesma ordem. Se a UCI estiver fora do ar, defina `AV3_DADOS_LOCAL` apontando para uma pasta com os dois CSVs.

> O `requirements.txt` da **raiz** é do frontend Streamlit do Vértice; as dependências da análise ficam em `notebooks/requirements.txt`.

### Principais decisões de tratamento (detalhe no notebook 01)
| Problema | Decisão |
|---|---|
| G3 = 0 (53) e G2 = 0 (20) | Mantidos e **sinalizados** (`flag_abandono`, `flag_t2_zero`); `nota_t3_valida` exclui os zeros em análises de desempenho |
| Faltas até 75 (54 outliers pelo IQR) | Original mantido; criada `ausencias_win` (limitada à cerca do IQR = 15) |
| Idade 20–22 (14 alunos) | Mantidos e sinalizados (`flag_idade_20mais`) |
| Alunos em MAT e POR (≈ 382 pares) | Linhas tratadas como independentes, com `flag_aluno_em_ambas` e análise de robustez sem a sobreposição |
| Escala 0–20 | Convertida para 0–10 (÷ 2) |
| Normalização | Não aplicada ao arquivo; z-score somente dentro das regressões |
| `situacao_final` | Regra própria: Evadido (frequência < 75% **ou** nota T3 = 0), Reprovado (T3 < 5), Aprovado (demais). Depende só de T3 e frequência, evitando circularidade com T1 |

### Resultados e relação com o código

Cada arquivo de `resultados/` é gerado por um notebook e identificado pelo prefixo do nome.

| Notebook | O que produz | Tabelas (`resultados/tabelas/`) | Figuras (`resultados/figuras/`) |
|---|---|---|---|
| `01_importacao_qualidade_limpeza.ipynb` | Diagnóstico de qualidade, tratamento e arquivo `.parquet` | `01_*.csv` (volume da base, nulos e tipos, zeros em G2/G3, evidência de abandono, outliers e antes/depois de faltas, idade, sobreposição MAT×POR, regras de `situacao_final`, resumo da limpeza) | `01_idade.png`, `01_outliers_faltas.png`, `01_zeros_g3.png` |
| `02_exploratoria.ipynb` | Análise exploratória e descritivas | `02_*.csv` (distribuição da situação final, descritivas, médias por situação, situação por faixa de T1 e por variável, correlação de Spearman, composição da evasão) | `02_boxplots_situacao.png`, `02_correlacao.png`, `02_faixa_t1.png`, `02_situacao_final.png`, `02_situacao_por_categorias.png` |
| `03_estatistica.ipynb` | Testes de hipótese, regressões e robustez | `03_*.csv` (Mann-Whitney da T1, qui-quadrado, Spearman e OLS da T3, regressão logística com odds ratio, recortes usados, robustez sem sobreposição) | `03_odds_ratio.png` |

### Estrutura Principal do Repositório

```text
Vertice/
├── .env.example                     # Modelo de variáveis de ambiente para Docker Compose
├── .dockerignore
├── .github/workflows/ci.yml         # Pipeline CI (Ruff, SQLite, PostgreSQL + Alembic, Frontend, Compose E2E)
├── docker-compose.yml               # Orquestração PostgreSQL (isolado) + Migrate + Backend + Frontend
├── docker-compose.postgres-local.yml # Override opcional expondo PostgreSQL apenas em 127.0.0.1
├── pyproject.toml                   # Configuração global do linter Ruff (Python 3.12)
├── notebooks/                       # Análise AV3 (notebooks 01–03 e requirements.txt)
├── data/                            # Arquivo tratado em .parquet (dados brutos baixados em data/raw/)
├── resultados/                      # Tabelas e figuras geradas pelos notebooks
├── docs/
│   ├── INSTALACAO_E_COLD_START.md   # Guia de instalação e bootstrap do zero
│   ├── MANUTENCAO_E_DESENVOLVIMENTO.md # Fluxo de desenvolvimento, Alembic, backup e deploy
│   └── ARQUITETURA_E_COMPATIBILIDADE.md # Autoridade técnica, RBAC, fluxos e compatibilidade
├── backend/
│   ├── alembic/versions/            # Migrações Alembic (Fases 2, 3, 4 e 7)
│   ├── app/
│   │   ├── core/                    # Config Pydantic Settings, JWT/Argon2 e RBAC
│   │   ├── database/                # Base ORM e sessão SQLAlchemy
│   │   ├── integrations/
│   │   │   ├── prediction/          # Previsões append-only, X-Service-Token e anti-leakage
│   │   │   └── assistant/           # Contexto IA escopado, auditoria e abstração LLM
│   │   ├── modules/                 # auth, usuarios, escolas, turmas, disciplinas,
│   │   │                            # atribuicoes, estudantes, importacao, avaliacoes,
│   │   │                            # participacao, acompanhamento, indicadores
│   │   └── scripts/create_admin.py  # CLI para criação do primeiro administrador
│   ├── docs/
│   │   ├── API_ENDPOINTS.md         # Referência completa dos endpoints REST v1
│   │   └── FASE7_INTEGRACAO_PREDITIVA_E_IA.md
│   ├── .env.example
│   ├── Dockerfile
│   ├── pytest.ini                   # Registro do marker `postgres`
│   ├── requirements.txt
│   ├── requirements-dev.txt         # Inclui Ruff para lint local e CI
│   └── tests/                       # Suíte SQLite, paridade OpenAPI e tests/postgres/
└── frontend/
    ├── app.py                       # Ponto de entrada Streamlit e roteamento por papel
    ├── config.py                    # Configuração de `VERTICE_API_URL`
    ├── components/                  # Auth UI, cards, chat, filtros, gráficos, layout, tabelas
    ├── data/api_client.py           # Cliente HTTP oficial para a API FastAPI
    ├── pages/                       # Telas integradas ao backend real
    └── Dockerfile
```

---

## Segurança, RBAC e Governança de Dados

1. **Papéis Canônicos (`PapelUsuario`)**: exclusivamente `administrador`, `gestor` e `professor`.
2. **Isolamento Multi-escola e por Vínculo**:
   - `administrador`: perfil técnico da plataforma; gerencia usuários, cadastros estruturais (escolas, turmas e disciplinas), credenciais de serviço ML e auditoria técnica/IA (`/api/v1/admin/*`), com bloqueio (`HTTP 403`) em atribuições docentes e rotas pedagógicas (`/api/v1/atribuicoes/*`, `/api/v1/estudantes/*`, `/api/v1/indicadores/*`, `/api/v1/importacoes/*`, `/api/v1/avaliacoes/*`, `/api/v1/atividades/*`, `/api/v1/previsoes/resumo`, `/api/v1/assistente/contexto`).
   - `gestor`: rotulado na interface como `Gestor/Coordenador` e restrito à sua `escola_id` em atribuições de turmas, cadastros escolares, indicadores, importações, contexto IA e auditoria (`HTTP 403` se sem `escola_id` vinculada).
   - `professor`: restrito às escolas, turmas e disciplinas vinculadas em `professor_turmas` (suporta unidocência/polivalência com `disciplina_id = NULL`, protegido por índice único parcial no PostgreSQL).
3. **LGPD e Anonimização**: estudantes são identificados exclusivamente por `id` (UUID) e `codigo_anonimo`. A importação bloqueia planilhas com colunas nominais ou dados pessoais identificáveis (nome, CPF, e-mail, telefone, etc.).
4. **Importação em Duas Etapas**:
   - Etapa 1 (`POST /api/v1/importacoes/validar`): valida formato, vínculos, PII e gera prévia sem persistir dados pedagógicos.
   - Etapa 2 (`POST /api/v1/importacoes/{lote_id}/confirmar`): efetiva inserções/atualizações em transação atômica única com rollback integral em falhas.
5. **Anti-Data Leakage e Auditoria IA**:
   - Variáveis usadas em modelos externos passam por contrato fechado (`situacao_final` reservada exclusivamente como futuro alvo supervisionado; campos pós-desfecho, PII e variáveis desconhecidas sem contrato são rejeitados com `HTTP 422`).
   - Solicitações de contexto IA e respostas do assistente usam indicadores reais com escopo autorizado e auditoria. O chat generativo usa o Groq (serviço externo, camada gratuita) e só envia dados depois de uma sanitização LGPD (somente `codigo_anonimo`; CPF, e-mail, telefone e nomes conhecidos são mascarados). Com `ASSISTENTE_LLM_PROVEDOR=desativado` (padrão) nada é enviado.

---

## Assistente de IA (Render + Groq)

O assistente usa o **Groq** (API compatível com OpenAI) como único provedor de IA. O código vem **seguro por padrão** (`ASSISTENTE_LLM_PROVEDOR=desativado`); para ativá-lo, cadastre estas variáveis no serviço do backend no Render (**Environment**):

| Variável | Valor |
| --- | --- |
| `ASSISTENTE_LLM_PROVEDOR` | `groq` |
| `ASSISTENTE_GROQ_API_KEY` | chave criada em console.groq.com (marque como *secret*; nunca commite) |
| `ASSISTENTE_GROQ_MODELO` | ID do modelo (ex.: `openai/gpt-oss-120b`) |

Opcionais: `ASSISTENTE_GROQ_BASE_URL` (padrão `https://api.groq.com/openai/v1`, HTTPS obrigatório em produção) e `ASSISTENTE_GROQ_TIMEOUT_SEGUNDOS` (padrão `30`). Em produção, o backend **não inicia** com `groq` sem chave, sem modelo ou sem HTTPS.

- **LGPD:** antes de qualquer envio, o backend usa apenas `codigo_anonimo`, mascara CPF, e-mail, telefone e matrícula em texto livre (pergunta, histórico e documentos anexados) e troca nomes de usuários conhecidos por códigos. A auditoria registra o provedor usado e que a sanitização foi aplicada, sem gravar texto. Nomes de estudantes digitados à mão em texto livre não podem ser detectados automaticamente: por isso o frontend orienta a **não digitar dados pessoais**.
- **Limite gratuito:** ao atingir o limite do Groq, o assistente informa o erro (HTTP 429) e orienta tentar novamente.

---

## Documentação Detalhada

- **Guia Completo de Instalação e Cold Start (Docker e Local):** [docs/INSTALACAO_E_COLD_START.md](docs/INSTALACAO_E_COLD_START.md)
- **Guia de Manutenção, Migrações, Testes e Deploy:** [docs/MANUTENCAO_E_DESENVOLVIMENTO.md](docs/MANUTENCAO_E_DESENVOLVIMENTO.md)
- **Arquitetura, Matriz RBAC e Compatibilidade Histórica:** [docs/ARQUITETURA_E_COMPATIBILIDADE.md](docs/ARQUITETURA_E_COMPATIBILIDADE.md)
- **Guia do Backend:** [backend/README.md](backend/README.md)
- **Referência Completa de Endpoints (`v1`):** [backend/docs/API_ENDPOINTS.md](backend/docs/API_ENDPOINTS.md)
- **Arquitetura Preditiva e Assistente IA (Fase 7):** [backend/docs/FASE7_INTEGRACAO_PREDITIVA_E_IA.md](backend/docs/FASE7_INTEGRACAO_PREDITIVA_E_IA.md)

---

## Como Executar com Docker Compose (Recomendado)

### 1. Configurar variáveis de ambiente na raiz

```bash
cp .env.example .env
```

Gere uma `SECRET_KEY` forte (`>= 32` caracteres) e defina uma `POSTGRES_PASSWORD` segura no arquivo `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 2. Construir e iniciar os serviços

```bash
docker compose up --build -d
```

Ordem controlada de inicialização definida no `docker-compose.yml`:
1. `db` (`postgres:16-alpine`) inicia e aguarda `pg_isready` saudável.
2. `migrate` executa `alembic upgrade head` uma única vez e encerra (`service_completed_successfully`).
3. `backend` (FastAPI/Uvicorn na porta `8000`) sobe após `db` + `migrate` e expõe `/health`.
4. `frontend` (Streamlit na porta `8501`, configurado com `VERTICE_API_URL=http://backend:8000/api/v1`) sobe após `backend` saudável.

### 3. Criar o primeiro administrador

```bash
docker compose exec backend python -m app.scripts.create_admin
```

Acessos locais:
- **Frontend Streamlit**: `http://localhost:8501`
- **API Backend (Health)**: `http://localhost:8000/health`
- **Swagger UI / ReDoc / OpenAPI** (habilitados por padrão em `backend/app/main.py`; restrinja externamente em produção): `http://localhost:8000/docs` | `/redoc` | `/api/v1/openapi.json`

> Por segurança, o `docker-compose.yml` **não publica a porta `5432` do PostgreSQL no host** por padrão. Caso precise conectar ferramentas locais (`psql`, DBeaver, pgAdmin), utilize o override vinculado apenas a `127.0.0.1`:
> ```bash
> docker compose -f docker-compose.yml -f docker-compose.postgres-local.yml up -d
> ```

---

## Como Executar Localmente (Sem Docker)

> Requer **Python 3.12** e **PostgreSQL 16**. Consulte o passo a passo completo para PowerShell e Bash em [docs/INSTALACAO_E_COLD_START.md](docs/INSTALACAO_E_COLD_START.md).

### 1. Backend FastAPI + PostgreSQL

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Edite `backend/.env` com os dados do seu PostgreSQL local (`POSTGRES_SERVER`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`) e uma `SECRET_KEY` segura, e execute:

```powershell
alembic upgrade head
python -m app.scripts.create_admin
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend Streamlit

Em outro terminal (com ambiente virtual que possua as dependências de `frontend/requirements.txt`):

```powershell
cd frontend
pip install -r requirements.txt
$env:VERTICE_API_URL = "http://127.0.0.1:8000/api/v1"
streamlit run app.py
```

---

## Execução de Lint e Testes Automatizados

### 1. Lint Estático (Ruff — Backend e Frontend)

```powershell
# A partir da raiz do repositório (após instalar backend/requirements-dev.txt)
ruff check backend frontend
```

### 2. Suíte Principal (SQLite em memória, sem dependência externa)

```powershell
cd backend
pytest -m "not postgres" -v
```

### 3. Suíte Real de PostgreSQL + Ciclo Completo Alembic

Executa `alembic upgrade head -> downgrade base -> upgrade head -> check`, valida DDL, tipos nativos, chaves estrangeiras, índice único parcial (`disciplina_id IS NULL`), idempotência, rollback atômico e concorrência entre sessões em banco **isolado** com sufixo `_test` (nunca utiliza o banco principal configurado no `.env`):

```powershell
cd backend
# Opção A: usando credenciais do backend/.env (cria e remove automaticamente o banco efêmero `vertice_test`)
pytest tests/postgres/test_postgres_integracao.py -m postgres -v

# Opção B: informando URL dedicada terminado obrigatoriamente em `_test`
$env:VERTICE_TEST_DATABASE_URL = "postgresql+psycopg://usuario:senha@localhost:5432/vertice_test"
pytest tests/postgres/test_postgres_integracao.py -m postgres -v
```

---

## Licença

Consulte o arquivo [LICENSE](LICENSE).
