"""Sanitização de dados pessoais (LGPD) aplicada ANTES de qualquer envio ao Groq.

Os dados são de estudantes menores de idade e o Groq é um serviço externo. Por isso:

- o contexto estruturado só segue com `codigo_anonimo` (ids internos são removidos);
- CPF, e-mail, telefone, matrícula/RA/RG e UUIDs em texto livre são mascarados por regex;
- nomes de usuários conhecidos no banco viram códigos (`[PESSOA_1]`);
- nomes de arquivos anexados são trocados por `documento_N.ext`.

Limite conhecido: o banco não guarda nome de estudante (apenas `codigo_anonimo`), então
um nome de aluno digitado à mão em texto livre não pode ser reconhecido sem NER. Esse
risco residual é tratado pelo aviso exibido no frontend ("não digite dados pessoais").

Nunca registre em log o texto original nem o sanitizado; os contadores abaixo (somente
quantidades) são o que pode ir para auditoria.
"""

from collections import Counter
from collections.abc import Iterable
import re
import unicodedata
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.assistant.schemas import (
    DocumentoAssistenteLLM,
    MensagemConversaLLM,
    RequisicaoAssistenteLLM,
)
from app.modules.usuarios.models import Usuario

_RE_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_RE_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RE_CPF_FORMATADO = re.compile(r"(?<!\d)\d{3}\.\d{3}\.\d{3}-\d{2}(?!\d)")
_RE_CPF_NUMERICO = re.compile(r"(?<!\d)\d{11}(?!\d)")
_RE_MATRICULA = re.compile(
    r"(?i)\b(?:matr[ií]cula|ra|rg)\b\s*(?:n[º°o]\.?|n\.|n[úu]mero)?\s*[:#\-]?\s*"
    r"[A-Za-z]{0,3}\d[\d.\-/xX]{3,}"
)
# Telefones brasileiros. Evita falsos positivos comuns em contexto escolar
# (ex.: "2026-2027" ou "2026 2027" não são telefones).
_RE_TELEFONES = (
    re.compile(r"\+55[\s.-]?\(?\d{2}\)?[\s.-]?9?\d{4}[\s.-]?\d{4}(?!\d)"),
    re.compile(r"\(\d{2}\)\s?9?\d{4}[\s.-]?\d{4}(?!\d)"),
    re.compile(r"(?<![\d/-])\d{2}[\s.-]?9\d{4}[\s.-]?\d{4}(?!\d)"),
    re.compile(r"(?<![\d/-])(?!(?:19|20)\d{2}-(?:19|20)\d{2})9?[2-9]\d{3}-\d{4}(?!\d)"),
    re.compile(r"(?<![\d/-])9\d{8}(?!\d)"),
)

_PARTICULAS_DE_NOME = {"de", "da", "do", "dos", "das", "e", "di", "du"}
# Palavras comuns que podem aparecer dentro de um nome cadastrado (ex.: "Professor João",
# "Gestor Escola A") e que, sozinhas, não identificam ninguém: não viram código.
_PALAVRAS_COMUNS = {
    "professor",
    "professora",
    "gestor",
    "gestora",
    "coordenador",
    "coordenadora",
    "diretor",
    "diretora",
    "administrador",
    "administradora",
    "escola",
    "turma",
    "aluno",
    "aluna",
}
_CHAVES_PESSOAIS = {
    "nome",
    "nome_completo",
    "email",
    "cpf",
    "telefone",
    "celular",
    "matricula",
    "usuario_nome",
    "responsavel",
    "nome_responsavel",
}


def _dobrar(texto: str) -> str:
    """Minúsculas sem acento, preservando o comprimento (para mapear posições)."""
    dobrado = "".join(unicodedata.normalize("NFKD", c)[:1].lower() for c in texto)
    return dobrado if len(dobrado) == len(texto) else texto.lower()


def _cpf_valido(digitos: str) -> bool:
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d) * p for d, p in zip(digitos[:tamanho], range(tamanho + 1, 1, -1), strict=True))
        digito = (soma * 10 % 11) % 10
        if digito != int(digitos[tamanho]):
            return False
    return True


class Sanitizador:
    """Mascara dados pessoais em texto livre e conta o que foi mascarado."""

    def __init__(self, nomes_conhecidos: Iterable[str] = ()) -> None:
        self.contadores: Counter[str] = Counter()
        self._codigos: dict[str, str] = {}
        self._padrao_nomes: re.Pattern[str] | None = None
        for indice, nome in enumerate(
            (n for n in nomes_conhecidos if n and n.strip()),
            start=1,
        ):
            partes = nome.split()
            codigo = f"[PESSOA_{indice}]"
            chaves = {" ".join(_dobrar(p) for p in partes)}
            chaves.update(
                _dobrar(p)
                for p in partes
                if len(p) >= 4
                and _dobrar(p) not in _PARTICULAS_DE_NOME
                and _dobrar(p) not in _PALAVRAS_COMUNS
            )
            for chave in chaves:
                self._codigos.setdefault(chave, codigo)
        if self._codigos:
            alternativas = sorted(self._codigos, key=len, reverse=True)
            corpo = "|".join(
                r"\s+".join(re.escape(parte) for parte in alternativa.split(" "))
                for alternativa in alternativas
            )
            self._padrao_nomes = re.compile(rf"(?<![a-z0-9])(?:{corpo})(?![a-z0-9])")

    def _substituir(
        self,
        padrao: re.Pattern[str],
        marcador: str,
        chave: str,
        texto: str,
    ) -> str:
        novo, quantidade = padrao.subn(marcador, texto)
        if quantidade:
            self.contadores[chave] += quantidade
        return novo

    def _mascarar_cpf_numerico(self, texto: str) -> str:
        def _trocar(correspondencia: re.Match[str]) -> str:
            if _cpf_valido(correspondencia.group(0)):
                self.contadores["cpf"] += 1
                return "[CPF]"
            return correspondencia.group(0)

        return _RE_CPF_NUMERICO.sub(_trocar, texto)

    def _mascarar_nomes(self, texto: str) -> str:
        if self._padrao_nomes is None:
            return texto
        dobrado = _dobrar(texto)
        partes: list[str] = []
        posicao = 0
        for correspondencia in self._padrao_nomes.finditer(dobrado):
            chave = re.sub(r"\s+", " ", correspondencia.group(0))
            partes.append(texto[posicao : correspondencia.start()])
            partes.append(self._codigos[chave])
            posicao = correspondencia.end()
            self.contadores["nome"] += 1
        partes.append(texto[posicao:])
        return "".join(partes)

    def mascarar(self, texto: str) -> str:
        """Mascara CPF, e-mail, telefone, matrícula, UUID e nomes conhecidos."""
        if not texto:
            return texto
        texto = self._substituir(_RE_EMAIL, "[EMAIL]", "email", texto)
        texto = self._substituir(_RE_UUID, "[ID]", "uuid", texto)
        texto = self._substituir(_RE_CPF_FORMATADO, "[CPF]", "cpf", texto)
        texto = self._mascarar_cpf_numerico(texto)
        texto = self._substituir(_RE_MATRICULA, "[MATRICULA]", "matricula", texto)
        for padrao in _RE_TELEFONES:
            texto = self._substituir(padrao, "[TELEFONE]", "telefone", texto)
        return self._mascarar_nomes(texto)

    def sanitizar_estrutura(self, valor: Any) -> Any:
        """Aplica `mascarar` a todo texto de uma estrutura e remove chaves pessoais."""
        if isinstance(valor, str):
            return self.mascarar(valor)
        if isinstance(valor, dict):
            return {
                chave: self.sanitizar_estrutura(item)
                for chave, item in valor.items()
                if str(chave).lower() not in _CHAVES_PESSOAIS
            }
        if isinstance(valor, list):
            return [self.sanitizar_estrutura(item) for item in valor]
        return valor


def mascarar_identificadores_residuais(valor: Any) -> Any:
    """Rede de segurança sem estado: UUID, e-mail e CPF formatado em qualquer texto."""
    if isinstance(valor, str):
        valor = _RE_EMAIL.sub("[EMAIL]", valor)
        valor = _RE_UUID.sub("[ID]", valor)
        return _RE_CPF_FORMATADO.sub("[CPF]", valor)
    if isinstance(valor, dict):
        return {k: mascarar_identificadores_residuais(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [mascarar_identificadores_residuais(v) for v in valor]
    return valor


def garantir_sem_identificadores(mensagens: list[dict[str, str]]) -> None:
    """Bloqueia o envio se ainda houver e-mail, UUID ou CPF formatado no payload."""
    texto = "\n".join(mensagem["content"] for mensagem in mensagens)
    for rotulo, padrao in (
        ("e-mail", _RE_EMAIL),
        ("identificador interno", _RE_UUID),
        ("CPF", _RE_CPF_FORMATADO),
    ):
        if padrao.search(texto):
            raise ValueError(f"Envio bloqueado: {rotulo} não mascarado no payload.")


def carregar_nomes_conhecidos(
    db: Session,
    escola_id: uuid.UUID | None,
    usuario: Usuario,
) -> list[str]:
    """Nomes de usuários da escola do contexto (e do solicitante) conhecidos no banco.

    Estudantes não têm nome no banco (apenas `codigo_anonimo`), por isso não entram aqui.
    """
    nomes: set[str] = {usuario.nome}
    if escola_id is not None:
        nomes.update(
            db.execute(select(Usuario.nome).where(Usuario.escola_id == escola_id))
            .scalars()
            .all()
        )
    return sorted(nome for nome in nomes if nome and nome.strip())


def sanitizar_requisicao(
    requisicao: RequisicaoAssistenteLLM,
    sanitizador: Sanitizador,
) -> RequisicaoAssistenteLLM:
    """Devolve uma cópia da requisição sem dados pessoais, marcada como sanitizada."""
    contexto = requisicao.contexto
    acompanhamentos = [
        acompanhamento.model_copy(
            update={
                "usuario_nome": None,
                "tipo_acao": sanitizador.mascarar(acompanhamento.tipo_acao),
                "descricao": sanitizador.mascarar(acompanhamento.descricao),
                # alterações antigas podem conter texto livre e nunca são enviadas
                "historico_alteracoes": [],
            }
        )
        for acompanhamento in contexto.acompanhamentos_recentes
    ]
    documentos: list[DocumentoAssistenteLLM] = []
    for indice, documento in enumerate(requisicao.documentos_anexados, start=1):
        extensao = re.sub(r"[^a-z0-9.]", "", documento.nome_arquivo.lower().rsplit(".", 1)[-1])
        sufixo = f".{extensao[:8]}" if "." in documento.nome_arquivo and extensao else ""
        documentos.append(
            DocumentoAssistenteLLM(
                nome_arquivo=f"documento_{indice}{sufixo}",
                conteudo=sanitizador.mascarar(documento.conteudo),
            )
        )
    historico = [
        MensagemConversaLLM(
            papel=mensagem.papel,
            conteudo=sanitizador.mascarar(mensagem.conteudo),
        )
        for mensagem in requisicao.historico_mensagens
    ]
    return requisicao.model_copy(
        update={
            "pergunta_usuario": sanitizador.mascarar(requisicao.pergunta_usuario),
            "contexto": contexto.model_copy(
                update={"acompanhamentos_recentes": acompanhamentos}
            ),
            "historico_mensagens": historico,
            "documentos_anexados": documentos,
            "sanitizacao_aplicada": True,
        }
    )
