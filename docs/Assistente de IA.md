Assistente de IA do Vértice (Groq)

1. Visão geral

O Assistente de IA responde perguntas pedagógicas usando indicadores autorizados e auditados do Vértice. O único provedor é o Groq (https://api.groq.com/openai/v1, API compatível com OpenAI), serviço externo com camada gratuita. O padrão do código é ASSISTENTE_LLM_PROVEDOR=desativado: nada é enviado a terceiros até que o provedor seja configurado explicitamente.

Módulos principais (backend/app/integrations/assistant/):

groq.py: adaptador ProvedorLLMGroq (resposta única e streaming por SSE).

contexto_llm.py: montagem do contexto e do prompt de sistema.

sanitizacao.py: sanitização LGPD aplicada antes de qualquer envio.

documents.py: extração de texto de anexos (PDF, DOCX, TXT, CSV, XLSX).

service.py: autorização, auditoria e seleção do provedor.

2. Como habilitar

Defina no ambiente do backend (no Render, em Environment; localmente, no .env):

ASSISTENTE_LLM_PROVEDOR=groq
ASSISTENTE_GROQ_API_KEY=<chave criada em console.groq.com>
ASSISTENTE_GROQ_MODELO=<modelo, por exemplo llama-3.3-70b-versatile>

Opcionais: ASSISTENTE_GROQ_BASE_URL (padrão https://api.groq.com/openai/v1; HTTPS obrigatório em produção) e ASSISTENTE_GROQ_TIMEOUT_SEGUNDOS (padrão 30).

Em produção, o backend não inicia com o provedor groq sem chave, sem modelo ou sem HTTPS. A chave nunca deve ser commitada nem registrada em log. O Ollama não é necessário.

3. Privacidade e LGPD

Os dados são de estudantes menores de idade. Antes de qualquer envio ao Groq:

Somente codigo_anonimo segue no contexto; ids internos são removidos.

CPF, e-mail, telefone, matrícula/RA/RG e UUIDs em texto livre (pergunta, histórico, descrição de acompanhamentos e documentos anexados) são mascarados.

Nomes de usuários conhecidos no banco são trocados por códigos ([PESSOA_1]).

Nomes de arquivos anexados viram documento_N.ext.

Documentos anexados só são enviados depois de sanitizados.

Limite conhecido: o banco não guarda nome de estudante (apenas codigo_anonimo); por isso um nome de aluno digitado à mão em texto livre não pode ser reconhecido automaticamente. O frontend exibe um aviso para não digitar dados pessoais.

Auditoria: cada consulta registra em filtros_utilizados o provedor usado (provedor_llm), o modelo, sanitizacao_aplicada e campos_mascarados (apenas contagens por tipo), sem gravar texto.

4. Erros comuns

503: provedor, chave ou modelo não configurados, modelo inexistente ou falha de rede com o Groq.

429: limite da camada gratuita do Groq atingido; aguarde e tente novamente.

502: chave de API recusada pelo Groq (revise ASSISTENTE_GROQ_API_KEY) ou resposta inválida do provedor.

504: o Groq excedeu ASSISTENTE_GROQ_TIMEOUT_SEGUNDOS.

5. Predição de risco

A estrutura de treinamento e comparação de modelos de risco (baseline, Regressão Logística e Random Forest, com prevenção de vazamento temporal) está em treinar_modelo_risco.py e modelo_risco.py. Conforme RELATORIO_MODELO_RISCO.md, os rótulos vêm de uma base pública e não representam validação de risco real dos estudantes do Vértice.
