"""Adaptador do provedor Groq (API compatível com OpenAI) para o Assistente IA.

Segurança e LGPD:
- só envia requisições já sanitizadas (`sanitizacao_aplicada`) e ainda confere o payload
  final antes de enviar (e-mail, identificador interno ou CPF => bloqueia);
- a chave de API só aparece no header `Authorization` e nunca é registrada em log;
- nunca registra o corpo da requisição nem o da resposta, apenas status e modelo.

Mapeamento de erros: o 401 do Groq NÃO é repassado como 401, pois o frontend trata 401
como sessão expirada e deslogaria o usuário; vira 502 (falha de configuração do servidor).
"""

import json
import logging
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, status

from app.integrations.assistant.contexto_llm import montar_mensagens
from app.integrations.assistant.interfaces import ProvedorLLMBase
from app.integrations.assistant.sanitizacao import garantir_sem_identificadores
from app.integrations.assistant.schemas import (
    RequisicaoAssistenteLLM,
    RespostaAssistenteLLM,
)

logger = logging.getLogger(__name__)

_HOSTS_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_MAXIMO_TOKENS_RESPOSTA = 1024
_TEMPERATURA = 0.2


class ProvedorLLMGroq(ProvedorLLMBase):
    """Gera respostas via `POST {base_url}/chat/completions` do Groq."""

    nome_provedor = "groq"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        modelo: str,
        timeout_segundos: int = 30,
    ) -> None:
        self._api_key = api_key.strip()
        self.base_url = base_url.strip().rstrip("/")
        self.modelo = modelo.strip()
        self.timeout_segundos = timeout_segundos

    def __repr__(self) -> str:  # evita vazar a chave em logs/tracebacks
        return f"ProvedorLLMGroq(modelo={self.modelo!r}, base_url={self.base_url!r})"

    def esta_configurado(self) -> bool:
        try:
            partes = urlsplit(self.base_url)
            porta = partes.port
        except ValueError:
            return False
        # A chave só trafega em HTTPS; HTTP é aceito apenas em loopback (testes locais).
        esquema_ok = partes.scheme == "https" or (
            partes.scheme == "http" and partes.hostname in _HOSTS_LOOPBACK
        )
        return (
            bool(self._api_key)
            and bool(self.modelo)
            and esquema_ok
            and bool(partes.hostname)
            and (porta is None or 1 <= porta <= 65535)
            and partes.username is None
            and partes.password is None
            and not partes.query
            and not partes.fragment
        )

    def _exigir_configuracao(self) -> None:
        if not self.esta_configurado():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "O assistente de IA não está configurado. Defina "
                    "ASSISTENTE_GROQ_API_KEY, ASSISTENTE_GROQ_MODELO e uma "
                    "ASSISTENTE_GROQ_BASE_URL com HTTPS."
                ),
            )

    def _montar_payload(
        self,
        requisicao: RequisicaoAssistenteLLM,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        if not requisicao.sanitizacao_aplicada:
            logger.error("Envio ao Groq bloqueado: requisição não sanitizada.")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Envio ao provedor de IA bloqueado: a requisição não passou "
                    "pela sanitização de dados pessoais."
                ),
            )
        mensagens = montar_mensagens(requisicao)
        try:
            garantir_sem_identificadores(mensagens)
        except ValueError as exc:
            logger.error("Envio ao Groq bloqueado: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=(
                    "Envio ao provedor de IA bloqueado: não foi possível remover "
                    "todos os dados pessoais da solicitação."
                ),
            ) from exc
        return {
            "model": self.modelo,
            "messages": mensagens,
            "stream": stream,
            "temperature": _TEMPERATURA,
            "max_tokens": _MAXIMO_TOKENS_RESPOSTA,
        }

    def _cabecalhos(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    def _url(self) -> str:
        return f"{self.base_url}/chat/completions"

    @staticmethod
    def _erro_por_status(resposta: httpx.Response) -> HTTPException:
        codigo = resposta.status_code
        if codigo in (401, 403):
            logger.error("Groq recusou a chave de API (HTTP %s).", codigo)
            return HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    "O Groq recusou a chave de API configurada no servidor. "
                    "Peça ao administrador para revisar ASSISTENTE_GROQ_API_KEY."
                ),
            )
        if codigo == 429:
            espera = resposta.headers.get("retry-after", "").strip()
            sugestao = (
                f" Tente novamente em cerca de {espera} segundos."
                if espera.isdigit()
                else " Aguarde alguns instantes e tente novamente."
            )
            headers = {"Retry-After": espera} if espera.isdigit() else None
            return HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "O limite de uso gratuito do Groq foi atingido." + sugestao
                ),
                headers=headers,
            )
        if codigo in (400, 404):
            return HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "O Groq não aceitou a solicitação. Verifique se o modelo em "
                    "ASSISTENTE_GROQ_MODELO existe e está disponível."
                ),
            )
        if codigo == 413:
            return HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=(
                    "A solicitação ficou grande demais para o Groq. Faça uma "
                    "pergunta mais curta ou anexe menos conteúdo."
                ),
            )
        logger.warning("Groq respondeu com HTTP %s.", codigo)
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="O Groq não conseguiu processar a solicitação no momento.",
        )

    @staticmethod
    def _erro_timeout() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="O Groq demorou demais para responder. Tente novamente.",
        )

    @staticmethod
    def _erro_rede() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Não foi possível conectar ao Groq. Verifique a conexão do "
                "servidor com a internet e tente novamente."
            ),
        )

    def gerar_resposta(
        self,
        requisicao: RequisicaoAssistenteLLM,
    ) -> RespostaAssistenteLLM:
        self._exigir_configuracao()
        payload = self._montar_payload(requisicao, stream=False)
        try:
            with httpx.Client(timeout=self.timeout_segundos) as cliente:
                resposta = cliente.post(
                    self._url(),
                    json=payload,
                    headers=self._cabecalhos(),
                )
        except httpx.TimeoutException as exc:
            raise self._erro_timeout() from exc
        except httpx.RequestError as exc:
            raise self._erro_rede() from exc

        if resposta.status_code >= 400:
            raise self._erro_por_status(resposta)

        try:
            dados = resposta.json()
            texto = dados["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="O Groq retornou uma resposta inválida.",
            ) from exc
        if not isinstance(texto, str) or not texto.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="O Groq não retornou texto para a pergunta.",
            )

        uso = dados.get("usage") if isinstance(dados, dict) else None
        if isinstance(uso, dict):
            logger.info(
                "Uso Groq: model=%s prompt_tokens=%s completion_tokens=%s",
                self.modelo,
                uso.get("prompt_tokens"),
                uso.get("completion_tokens"),
            )

        metadados = requisicao.contexto.metadados
        return RespostaAssistenteLLM(
            provedor=self.nome_provedor,
            modelo=self.modelo,
            resposta_texto=texto.strip(),
            auditoria_id=metadados.auditoria_id,
            request_id=metadados.request_id,
            conversation_id=metadados.conversation_id,
            citacoes_fontes=metadados.fontes_utilizadas,
            aviso_responsavel=(
                "Resposta baseada nos indicadores disponíveis; deve ser avaliada "
                "por um profissional. Previsões não são certezas."
            ),
        )

    def gerar_resposta_stream(
        self,
        requisicao: RequisicaoAssistenteLLM,
    ) -> Iterator[str]:
        """Gera fragmentos de texto via SSE (`data: {...}` / `data: [DONE]`)."""
        self._exigir_configuracao()
        payload = self._montar_payload(requisicao, stream=True)
        try:
            with httpx.Client(timeout=self.timeout_segundos) as cliente:
                with cliente.stream(
                    "POST",
                    self._url(),
                    json=payload,
                    headers=self._cabecalhos(),
                ) as resposta:
                    if resposta.status_code >= 400:
                        # Nota: o corpo do erro não é lido nem registrado.
                        raise self._erro_por_status(resposta)
                    for linha in resposta.iter_lines():
                        if not linha.startswith("data:"):
                            continue
                        conteudo = linha[5:].strip()
                        if conteudo == "[DONE]":
                            break
                        try:
                            evento = json.loads(conteudo)
                            fragmento = evento["choices"][0]["delta"].get("content")
                        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                            continue
                        if isinstance(fragmento, str) and fragmento:
                            yield fragmento
        except httpx.TimeoutException as exc:
            raise self._erro_timeout() from exc
        except httpx.RequestError as exc:
            raise self._erro_rede() from exc
