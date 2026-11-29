"""Testes da sanitização LGPD aplicada antes de qualquer envio ao Groq."""

from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import pytest

from app.integrations.assistant.sanitizacao import (
    Sanitizador,
    garantir_sem_identificadores,
    mascarar_identificadores_residuais,
    sanitizar_requisicao,
)
from app.integrations.assistant.schemas import (
    DocumentoAssistenteLLM,
    MensagemConversaLLM,
    RequisicaoAssistenteLLM,
)
from app.modules.acompanhamento.models import OrigemAcompanhamento
from app.modules.acompanhamento.schemas import AcompanhamentoResponse

CPF_VALIDO = "529.982.247-25"
CPF_VALIDO_NUMERICO = "52998224725"


def test_mascara_cpf_formatado_e_numerico_valido() -> None:
    sanitizador = Sanitizador()

    texto = sanitizador.mascarar(
        f"CPF {CPF_VALIDO} e também {CPF_VALIDO_NUMERICO} do responsável."
    )

    assert CPF_VALIDO not in texto
    assert CPF_VALIDO_NUMERICO not in texto
    assert texto.count("[CPF]") == 2
    assert sanitizador.contadores["cpf"] == 2


def test_nao_mascara_numero_de_11_digitos_que_nao_e_cpf() -> None:
    texto = Sanitizador().mascarar("Protocolo 12345678901 registrado.")

    assert "12345678901" in texto
    assert "[CPF]" not in texto


def test_mascara_email_em_texto_livre() -> None:
    sanitizador = Sanitizador()

    texto = sanitizador.mascarar("Falar com maria.souza+escola@exemplo.com.br hoje.")

    assert "@" not in texto
    assert "[EMAIL]" in texto
    assert sanitizador.contadores["email"] == 1


@pytest.mark.parametrize(
    "telefone",
    [
        "(71) 98765-4321",
        "(71) 3345-6789",
        "71 98765-4321",
        "71987654321",
        "+55 71 98765-4321",
        "98765-4321",
    ],
)
def test_mascara_telefones_brasileiros(telefone: str) -> None:
    sanitizador = Sanitizador()

    texto = sanitizador.mascarar(f"Contato da família: {telefone}.")

    assert "[TELEFONE]" in texto
    assert "9876" not in texto and "3345" not in texto
    assert sanitizador.contadores["telefone"] >= 1


def test_nao_confunde_periodo_letivo_nem_nota_com_telefone() -> None:
    texto = Sanitizador().mascarar(
        "Ano letivo 2026-2027, média 7,5 e frequência 92% no 1º bimestre."
    )

    assert texto == "Ano letivo 2026-2027, média 7,5 e frequência 92% no 1º bimestre."


def test_mascara_matricula_ra_e_uuid() -> None:
    identificador = str(uuid.uuid4())
    sanitizador = Sanitizador()

    texto = sanitizador.mascarar(
        f"Matrícula: 2024001234, RA 556677 e registro {identificador}."
    )

    assert "2024001234" not in texto
    assert "556677" not in texto
    assert identificador not in texto
    assert "[MATRICULA]" in texto and "[ID]" in texto


def test_substitui_nome_conhecido_por_codigo_sem_diferenciar_acento_e_caixa() -> None:
    sanitizador = Sanitizador(["Maria Aparecida Souza", "Carlos Eduardo Lima"])

    texto = sanitizador.mascarar(
        "A professora MARIA APARECIDA SOUZA conversou com carlos lima; "
        "depois a Maria avisou que a Aparecida faltou."
    )

    assert "souza" not in texto.lower()
    assert "carlos" not in texto.lower()
    assert "maria" not in texto.lower()
    assert "[PESSOA_1]" in texto and "[PESSOA_2]" in texto
    assert sanitizador.contadores["nome"] >= 4


def test_nome_com_acento_e_encontrado_em_texto_sem_acento() -> None:
    texto = Sanitizador(["João Antônio Pereira"]).mascarar("joao antonio pereira ligou.")

    assert "joao" not in texto.lower()
    assert texto.startswith("[PESSOA_1]")


def test_nome_conhecido_nao_mascara_palavra_parecida_nem_termo_generico() -> None:
    sanitizador = Sanitizador(["Gestor Escola A", "Ana Paula Ramos"])

    texto = sanitizador.mascarar(
        "A escola precisa de reforço. Banana e panamá não são nomes. Ana Paula Ramos sim."
    )

    assert "A escola precisa de reforço" in texto
    assert "Banana" in texto and "panamá" in texto
    assert "Ramos" not in texto


def test_sanitizar_estrutura_remove_chaves_pessoais_e_mascara_textos() -> None:
    estrutura = {
        "nome": "Fulano de Tal",
        "email": "fulano@exemplo.com",
        "itens": [{"descricao": f"CPF {CPF_VALIDO}", "cpf": CPF_VALIDO_NUMERICO}],
    }

    resultado = Sanitizador().sanitizar_estrutura(estrutura)

    assert "nome" not in resultado and "email" not in resultado
    assert resultado["itens"] == [{"descricao": "CPF [CPF]"}]


def test_rede_de_seguranca_sem_estado_mascara_uuid_email_e_cpf() -> None:
    identificador = str(uuid.uuid4())

    resultado = mascarar_identificadores_residuais(
        {"a": [f"id {identificador}", "x@y.com", f"cpf {CPF_VALIDO}"]}
    )

    assert resultado == {"a": ["id [ID]", "[EMAIL]", "cpf [CPF]"]}


def test_garantir_sem_identificadores_bloqueia_vazamento() -> None:
    garantir_sem_identificadores([{"role": "user", "content": "Pergunta limpa"}])

    for conteudo in (
        "contato fulano@exemplo.com",
        f"id {uuid.uuid4()}",
        f"cpf {CPF_VALIDO}",
    ):
        with pytest.raises(ValueError):
            garantir_sem_identificadores([{"role": "user", "content": conteudo}])


def _contexto_com_acompanhamento() -> SimpleNamespace:
    agora = datetime(2026, 3, 1, tzinfo=timezone.utc)
    acompanhamento = AcompanhamentoResponse(
        id=uuid.uuid4(),
        escola_id=uuid.uuid4(),
        usuario_id=uuid.uuid4(),
        usuario_nome="Professora Maria Souza",
        codigo_anonimo="ALUNO-01",
        origem=OrigemAcompanhamento.ESTUDANTES,
        tipo_acao="Conversa com a mãe (71) 98765-4321",
        descricao=(
            f"Maria Souza ligou para o responsável, CPF {CPF_VALIDO}, "
            "e-mail mae@exemplo.com."
        ),
        historico_alteracoes=[{"descricao": "texto antigo com dado pessoal"}],
        ativo=True,
        data_registro=agora,
        atualizado_em=agora,
    )

    class _Contexto:
        acompanhamentos_recentes = [acompanhamento]

        def model_copy(self, update: dict[str, object]) -> "_Contexto":
            copia = _Contexto()
            for chave, valor in update.items():
                setattr(copia, chave, valor)
            return copia

    return _Contexto()


def test_sanitizar_requisicao_mascara_pergunta_historico_acompanhamento_e_documentos() -> None:
    requisicao = SimpleNamespace(
        pergunta_usuario="O aluno de CPF 529.982.247-25 está em risco? Fale com Maria Souza.",
        contexto=_contexto_com_acompanhamento(),
        historico_mensagens=[
            MensagemConversaLLM(papel="user", conteudo="meu e-mail é gestor@escola.com"),
        ],
        documentos_anexados=[
            DocumentoAssistenteLLM(
                nome_arquivo="Relatório João da Silva.PDF",
                conteudo="Contato 71 98765-4321 e matrícula: 20240099.",
            )
        ],
    )

    class _Req(SimpleNamespace):
        def model_copy(self, update: dict[str, object]) -> "_Req":
            return _Req(**{**self.__dict__, **update})

    resultado = sanitizar_requisicao(
        _Req(**requisicao.__dict__),  # type: ignore[arg-type]
        Sanitizador(["Maria Souza"]),
    )

    assert resultado.sanitizacao_aplicada is True
    assert CPF_VALIDO not in resultado.pergunta_usuario
    assert "Maria" not in resultado.pergunta_usuario
    assert "@" not in resultado.historico_mensagens[0].conteudo

    acompanhamento = resultado.contexto.acompanhamentos_recentes[0]
    assert acompanhamento.usuario_nome is None
    assert acompanhamento.historico_alteracoes == []
    assert "98765" not in acompanhamento.tipo_acao
    for dado in ("Maria", "Souza", CPF_VALIDO, "mae@exemplo.com"):
        assert dado not in acompanhamento.descricao

    documento = resultado.documentos_anexados[0]
    assert documento.nome_arquivo == "documento_1.pdf"
    assert "98765" not in documento.conteudo
    assert "20240099" not in documento.conteudo
    assert RequisicaoAssistenteLLM.model_fields["sanitizacao_aplicada"].default is False
