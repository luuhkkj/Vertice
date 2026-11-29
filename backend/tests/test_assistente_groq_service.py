"""Seleção do provedor Groq, status, configuração e envio sanitizado ponta a ponta."""

import json
import uuid

from fastapi.testclient import TestClient
import httpx
from pydantic import SecretStr, ValidationError
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.integrations.assistant import service as assistant_service
from app.integrations.assistant.groq import ProvedorLLMGroq
from app.integrations.assistant.interfaces import ProvedorLLMNaoConfigurado
from app.integrations.assistant.models import AuditoriaConsultaIA
from tests.test_fase4_modulos_pedagogicos import (
    _criar_cenario_fase4,
    _login_headers,
)

_CLIENTE_REAL = httpx.Client
CHAVE = "gsk_chave_secreta_de_teste_123456"
CPF = "529.982.247-25"
SEGREDO_VALIDO = "a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d2c1b0a9f8"


# ------------------------------------------------------------------- seleção do provedor


def test_service_seleciona_groq_quando_configurado(monkeypatch) -> None:
    configuracao = assistant_service.settings
    monkeypatch.setattr(configuracao, "ASSISTENTE_LLM_PROVEDOR", "groq")
    monkeypatch.setattr(configuracao, "ASSISTENTE_GROQ_API_KEY", SecretStr(CHAVE))
    monkeypatch.setattr(configuracao, "ASSISTENTE_GROQ_MODELO", "llama-3.3-70b-versatile")
    monkeypatch.setattr(configuracao, "ASSISTENTE_GROQ_TIMEOUT_SEGUNDOS", 20)

    provedor = assistant_service._criar_provedor_llm_padrao()

    assert isinstance(provedor, ProvedorLLMGroq)
    assert provedor.modelo == "llama-3.3-70b-versatile"
    assert provedor.timeout_segundos == 20
    assert provedor.base_url == "https://api.groq.com/openai/v1"
    assert provedor.esta_configurado()


def test_service_desativado_por_padrao_e_groq_sem_chave_nao_configurado(monkeypatch) -> None:
    configuracao = assistant_service.settings
    monkeypatch.setattr(configuracao, "ASSISTENTE_LLM_PROVEDOR", "desativado")
    assert isinstance(assistant_service._criar_provedor_llm_padrao(), ProvedorLLMNaoConfigurado)

    monkeypatch.setattr(configuracao, "ASSISTENTE_LLM_PROVEDOR", "groq")
    monkeypatch.setattr(configuracao, "ASSISTENTE_GROQ_API_KEY", None)
    monkeypatch.setattr(configuracao, "ASSISTENTE_GROQ_MODELO", "llama-3.3-70b-versatile")
    provedor = assistant_service._criar_provedor_llm_padrao()
    assert isinstance(provedor, ProvedorLLMGroq)
    assert not provedor.esta_configurado()


def test_status_groq_configurado_e_sem_mencao_a_ollama() -> None:
    configurado = assistant_service.AssistenteContextoService.obter_status(
        ProvedorLLMGroq(api_key=CHAVE, base_url="https://api.groq.com/openai/v1", modelo="m")
    )
    assert configurado.provedor_llm_configurado is True
    assert configurado.provedor_nome == "groq"
    assert configurado.modo_operacao == "groq_configurado"
    assert "externo" in configurado.mensagem and "Groq" in configurado.mensagem

    desativado = assistant_service.AssistenteContextoService.obter_status(
        ProvedorLLMNaoConfigurado()
    )
    assert desativado.provedor_llm_configurado is False
    assert desativado.modo_operacao == "somente_contexto_auditado_sem_llm"
    assert "ASSISTENTE_GROQ_API_KEY" in desativado.mensagem
    for resposta in (configurado, desativado):
        assert "ollama" not in resposta.model_dump_json().lower()
    erro = ProvedorLLMNaoConfigurado()
    with pytest.raises(Exception) as excecao:
        erro.gerar_resposta(None)  # type: ignore[arg-type]
    assert "ollama" not in str(excecao.value.detail).lower()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------- configuração


def _settings(**kwargs: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        SECRET_KEY=SEGREDO_VALIDO,
        DATABASE_URL="sqlite:///:memory:",
        **kwargs,  # type: ignore[arg-type]
    )


def test_config_padrao_seguro_sem_chave_e_ollama_removido() -> None:
    configuracao = _settings()

    assert configuracao.ASSISTENTE_LLM_PROVEDOR == "desativado"
    assert configuracao.ASSISTENTE_GROQ_API_KEY is None
    assert configuracao.ASSISTENTE_GROQ_BASE_URL == "https://api.groq.com/openai/v1"
    assert configuracao.ASSISTENTE_GROQ_TIMEOUT_SEGUNDOS == 30
    assert not any(nome.startswith("ASSISTENTE_OLLAMA") for nome in Settings.model_fields)
    with pytest.raises(ValidationError):
        _settings(ASSISTENTE_LLM_PROVEDOR="ollama")


def test_config_nao_expoe_a_chave_em_repr() -> None:
    configuracao = _settings(ASSISTENTE_LLM_PROVEDOR="groq", ASSISTENTE_GROQ_API_KEY=CHAVE)

    assert CHAVE not in repr(configuracao)
    assert CHAVE not in str(configuracao.model_dump())
    assert configuracao.ASSISTENTE_GROQ_API_KEY.get_secret_value() == CHAVE  # type: ignore[union-attr]


def test_config_producao_com_groq_exige_chave_modelo_e_https() -> None:
    base = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "DATABASE_URL": None,
        "POSTGRES_USER": "vertice_prod",
        "POSTGRES_PASSWORD": "StrongProdPassword#2026",
        "POSTGRES_DB": "vertice_prod",
        "ASSISTENTE_LLM_PROVEDOR": "groq",
    }

    def _criar(**extra: object) -> Settings:
        parametros = {**base, **extra}
        return Settings(
            _env_file=None,  # type: ignore[call-arg]
            SECRET_KEY=SEGREDO_VALIDO,
            **parametros,  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="ASSISTENTE_GROQ_API_KEY"):
        _criar(ASSISTENTE_GROQ_MODELO="llama-3.3-70b-versatile")
    with pytest.raises(ValidationError, match="ASSISTENTE_GROQ_API_KEY"):
        _criar(ASSISTENTE_GROQ_API_KEY="   ", ASSISTENTE_GROQ_MODELO="m")
    with pytest.raises(ValidationError, match="HTTPS"):
        _criar(
            ASSISTENTE_GROQ_API_KEY=CHAVE,
            ASSISTENTE_GROQ_MODELO="m",
            ASSISTENTE_GROQ_BASE_URL="http://api.groq.com/openai/v1",
        )
    with pytest.raises(ValidationError, match="ASSISTENTE_GROQ_MODELO"):
        _criar(ASSISTENTE_GROQ_API_KEY=CHAVE)

    valida = _criar(ASSISTENTE_GROQ_API_KEY=CHAVE, ASSISTENTE_GROQ_MODELO="m")
    assert valida.ASSISTENTE_LLM_PROVEDOR == "groq"
    # Com o provedor desativado (padrão), produção não exige nada do Groq.
    assert _criar(ASSISTENTE_LLM_PROVEDOR="desativado").ASSISTENTE_LLM_PROVEDOR == "desativado"


# ------------------------------------------------- envio sanitizado, ponta a ponta


def _instalar_groq_falso(monkeypatch: pytest.MonkeyPatch, stream: bool = False) -> list[bytes]:
    """Usa o ProvedorLLMGroq real, com transporte httpx simulado, e captura os corpos."""
    corpos: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        corpos.append(request.content)
        if stream:
            evento = {"choices": [{"delta": {"content": "Resposta ok."}}]}
            return httpx.Response(
                200,
                content=(f"data: {json.dumps(evento)}\n\ndata: [DONE]\n\n").encode(),
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "A taxa observada está nos indicadores."}}]},
        )

    def _fabrica(*args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(_handler)
        return _CLIENTE_REAL(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.integrations.assistant.groq.httpx.Client", _fabrica)
    monkeypatch.setattr(
        assistant_service,
        "_criar_provedor_llm_padrao",
        lambda: ProvedorLLMGroq(
            api_key=CHAVE,
            base_url="https://api.groq.com/openai/v1",
            modelo="llama-3.3-70b-versatile",
        ),
    )
    return corpos


def _preparar_cenario_com_dados_pessoais(
    client: TestClient, db_session: Session
) -> tuple[dict[str, str], dict[str, object]]:
    cenario = _criar_cenario_fase4(db_session)
    headers_prof1 = _login_headers(client, "prof1@vertice.edu.br", "SenhaForte@123")
    headers_gestor = _login_headers(client, "gestor.a@vertice.edu.br", "SenhaForte@123")
    resposta = client.post(
        "/api/v1/acompanhamentos",
        headers=headers_prof1,
        json={
            "estudante_id": str(cenario["est2"].id),
            "turma_id": str(cenario["turma_1a"].id),
            "disciplina_id": str(cenario["disc_mat"].id),
            "origem": "MAPA_ACERTOS",
            "tipo_acao": "Contato com a família",
            "descricao": (
                f"Professor João ligou para (71) 98765-4321; CPF do responsável {CPF}; "
                "e-mail da mãe: mae.aluno@exemplo.com."
            ),
        },
    )
    assert resposta.status_code == 201, resposta.text
    return headers_gestor, cenario


def _corpo_individual(cenario: dict[str, object], pergunta: str) -> dict[str, object]:
    return {
        "tipo_contexto": "INDIVIDUAL",
        "estudante_id": str(cenario["est2"].id),  # type: ignore[attr-defined]
        "pergunta_usuario": pergunta,
        "historico_mensagens": [
            {"papel": "user", "conteudo": "Meu e-mail é gestor.a@vertice.edu.br"}
        ],
    }


def _verificar_payload_limpo(corpo: bytes, cenario: dict[str, object]) -> None:
    texto = corpo.decode()
    payload = json.loads(texto)
    assert payload["model"] == "llama-3.3-70b-versatile"
    assert CHAVE not in texto

    # Nenhum e-mail, CPF, telefone, nome conhecido ou identificador interno.
    assert "@" not in texto
    for proibido in (
        CPF,
        "529.982.247",
        "98765",
        "João",
        "Joao",
        "mae.aluno",
        "Escola A",
    ):
        assert proibido not in texto, proibido
    for chave in ("est1", "est2", "est3", "est4", "est_b1", "turma_1a", "prof1", "prof2", "disc_mat"):
        objeto = cenario.get(chave)
        if objeto is not None and hasattr(objeto, "id"):
            assert str(objeto.id) not in texto, chave
    assert "estudante_id" not in texto and "usuario_id" not in texto and "escola_id" not in texto
    # Somente o código anonimizado identifica o estudante.
    assert "EST-002" in texto
    # O texto livre foi mascarado (e a informação útil permanece).
    assert "[TELEFONE]" in texto or "[CPF]" in texto
    assert "Contato com a família" in texto


def test_envio_ao_groq_sanitizado_e_auditado_ponta_a_ponta(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    headers, cenario = _preparar_cenario_com_dados_pessoais(client, db_session)
    corpos = _instalar_groq_falso(monkeypatch)
    pergunta = (
        f"O responsável (CPF {CPF}, e-mail pai@exemplo.com, tel 71 98765-4321) "
        "falou com o Professor João. Resuma os acompanhamentos do estudante."
    )

    resposta = client.post(
        "/api/v1/assistente/consultar",
        headers=headers,
        json=_corpo_individual(cenario, pergunta),
    )

    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["provedor"] == "groq"
    assert len(corpos) == 1
    _verificar_payload_limpo(corpos[0], cenario)
    mensagens = json.loads(corpos[0])["messages"]
    assert "[CPF]" in mensagens[-1]["content"] and "[EMAIL]" in mensagens[-1]["content"]
    assert "[PESSOA_" in mensagens[-1]["content"]

    # Auditoria: provedor usado e sanitização aplicada, sem texto sensível.
    registro = db_session.execute(
        select(AuditoriaConsultaIA).where(
            AuditoriaConsultaIA.id == uuid.UUID(str(dados["auditoria_id"]))
        )
    ).scalar_one()
    db_session.refresh(registro)
    filtros = registro.filtros_utilizados
    assert filtros["provedor_llm"] == "groq"
    assert filtros["modelo_llm"] == "llama-3.3-70b-versatile"
    assert filtros["sanitizacao_aplicada"] is True
    assert filtros["campos_mascarados"]["cpf"] >= 1
    assert filtros["campos_mascarados"]["email"] >= 1
    serializado = json.dumps(filtros, ensure_ascii=False)
    for sensivel in (CPF, "pai@exemplo.com", "98765", "João", CHAVE):
        assert sensivel not in serializado


def test_stream_ao_groq_tambem_e_sanitizado(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    headers, cenario = _preparar_cenario_com_dados_pessoais(client, db_session)
    corpos = _instalar_groq_falso(monkeypatch, stream=True)

    resposta = client.post(
        "/api/v1/assistente/consultar-stream",
        headers=headers,
        json=_corpo_individual(
            cenario, f"Quem é o responsável de CPF {CPF}? Veja os acompanhamentos."
        ),
    )

    assert resposta.status_code == 200
    assert "Resposta ok." in resposta.text and "[DONE]" in resposta.text
    assert len(corpos) == 1
    _verificar_payload_limpo(corpos[0], cenario)


def test_anexos_so_vao_ao_groq_depois_de_sanitizados(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    headers, cenario = _preparar_cenario_com_dados_pessoais(client, db_session)
    corpos = _instalar_groq_falso(monkeypatch)
    anexo = (
        "Relatório do aluno.\n"
        f"Responsável: Professor João, CPF {CPF}, e-mail resp@exemplo.com, "
        "telefone (71) 98765-4321, matrícula: 20240099.\n"
        "Taxa de entrega: 72%.\n"
    ).encode()

    resposta = client.post(
        "/api/v1/assistente/consultar-arquivos",
        headers=headers,
        data={"dados_json": json.dumps(_corpo_individual(cenario, "Resuma o anexo e os acompanhamentos."))},
        files=[("arquivos", ("Relatório João Silva.txt", anexo, "text/plain"))],
    )

    assert resposta.status_code == 200, resposta.text
    corpo = corpos[0].decode()
    assert "Taxa de entrega: 72%" in corpo
    assert "documento_1.txt" in corpo
    for proibido in ("resp@exemplo.com", "20240099", "João Silva", "Relatório João"):
        assert proibido not in corpo
    _verificar_payload_limpo(corpos[0], cenario)


def test_sem_provedor_configurado_nada_e_enviado_e_retorna_503(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    headers, cenario = _preparar_cenario_com_dados_pessoais(client, db_session)
    monkeypatch.setattr(assistant_service.settings, "ASSISTENTE_LLM_PROVEDOR", "desativado")
    chamadas: list[object] = []
    monkeypatch.setattr(
        "app.integrations.assistant.groq.httpx.Client",
        lambda *a, **k: chamadas.append(1),
    )

    resposta = client.post(
        "/api/v1/assistente/consultar",
        headers=headers,
        json=_corpo_individual(cenario, "Resuma os acompanhamentos."),
    )

    assert resposta.status_code == 503
    assert "ollama" not in resposta.text.lower()
    assert chamadas == []
