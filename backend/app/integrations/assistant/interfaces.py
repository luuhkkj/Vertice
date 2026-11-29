"""Contrato desacoplado para provedores do Assistente IA."""

from abc import ABC, abstractmethod

from fastapi import HTTPException, status

from app.integrations.assistant.schemas import (
    RequisicaoAssistenteLLM,
    RespostaAssistenteLLM,
)


class ProvedorLLMBase(ABC):
    """Interface padrão para provedores LLM."""

    nome_provedor: str

    @abstractmethod
    def esta_configurado(self) -> bool:
        """Indica se o provedor está configurado."""

    @abstractmethod
    def gerar_resposta(
        self,
        requisicao: RequisicaoAssistenteLLM,
    ) -> RespostaAssistenteLLM:
        """Gera uma resposta a partir do contexto estruturado autorizado."""

    def gerar_resposta_stream(
        self,
        requisicao: RequisicaoAssistenteLLM,
    ):
        """Opcional: gera fragmentos de texto progressivamente."""
        yield from ()


class ProvedorLLMNaoConfigurado(ProvedorLLMBase):
    """Estado explícito quando nenhum provedor de IA foi configurado."""

    nome_provedor = "nao_configurado"

    def esta_configurado(self) -> bool:
        return False

    def gerar_resposta(
        self,
        requisicao: RequisicaoAssistenteLLM,
    ) -> RespostaAssistenteLLM:
        _ = requisicao
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "O assistente de IA não está configurado. Defina "
                "ASSISTENTE_LLM_PROVEDOR=groq, ASSISTENTE_GROQ_API_KEY e "
                "ASSISTENTE_GROQ_MODELO para responder às perguntas."
            ),
        )
