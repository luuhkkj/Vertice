"""Cache de contexto do assistente: armazenamento, isolamento e invalidação."""

from datetime import datetime, timezone
import uuid

from app.integrations.assistant.schemas import (
    ContextoAssistenteEstruturado,
    MetadadosContextoAssistente,
    SolicitacaoContextoAssistente,
    TipoContextoAssistente,
)
from app.integrations.assistant.service import AssistenteContextoService
from app.modules.usuarios.models import PapelUsuario, Usuario


def _contexto_minimo() -> ContextoAssistenteEstruturado:
    return ContextoAssistenteEstruturado(
        metadados=MetadadosContextoAssistente(
            auditoria_id=uuid.uuid4(),
            request_id=uuid.uuid4(),
            gerado_em=datetime.now(timezone.utc),
            tipo_contexto=TipoContextoAssistente.ESCOLA,
            usuario_papel="professor",
            garantias_privacidade=[],
            fontes_utilizadas=[],
        ),
        escopo_pedagogico={},
        diretrizes_interpretacao=[],
    )


def test_cache_contexto_armazenamento_isolamento_e_invalidacao() -> None:
    AssistenteContextoService.limpar_cache_completo()

    user_a = Usuario(id=uuid.uuid4(), email="prof_a@escola.br", papel=PapelUsuario.PROFESSOR)
    user_b = Usuario(id=uuid.uuid4(), email="prof_b@escola.br", papel=PapelUsuario.PROFESSOR)
    conv_id = uuid.uuid4()
    solicitacao = SolicitacaoContextoAssistente(
        tipo_contexto=TipoContextoAssistente.ESCOLA,
        conversation_id=conv_id,
    )

    armazenado = AssistenteContextoService._armazenar_contexto_em_cache(
        usuario=user_a,
        solicitacao=solicitacao,
        contexto=_contexto_minimo(),
    )
    cache_id = armazenado.metadados.context_cache_id
    assert cache_id is not None

    # Outro usuário não reutiliza o cache (isolamento).
    assert (
        AssistenteContextoService._obter_contexto_em_cache(
            usuario=user_b,
            solicitacao=SolicitacaoContextoAssistente(
                tipo_contexto=TipoContextoAssistente.ESCOLA,
                conversation_id=conv_id,
                context_cache_id=cache_id,
            ),
            db=None,
        )
        is None
    )

    # Outra conversa também não.
    assert (
        AssistenteContextoService._obter_contexto_em_cache(
            usuario=user_a,
            solicitacao=SolicitacaoContextoAssistente(
                tipo_contexto=TipoContextoAssistente.ESCOLA,
                conversation_id=uuid.uuid4(),
                context_cache_id=cache_id,
            ),
            db=None,
        )
        is None
    )

    assert AssistenteContextoService.invalidar_cache(usuario_id=user_a.id) == 1
    assert len(AssistenteContextoService._cache_contextos) == 0
