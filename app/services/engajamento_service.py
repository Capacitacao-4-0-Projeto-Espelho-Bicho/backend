from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert

from app.extensions import db
from app.models import EventoUsuario, Recomendacao, UsuarioCompetencia


class DadosEventoInvalidos(ValueError):
    pass


class CompetenciaNaoDisponivel(LookupError):
    pass


def inteiro_entre(minimo, maximo):
    return lambda valor: type(valor) is int and minimo <= valor <= maximo


def referencia(valor):
    return (
        isinstance(valor, str) and 0 < len(valor) <= 128
        and all(caractere.isascii() and (caractere.isalnum() or caractere in '-_:.') for caractere in valor)
    )


DADOS_ETAPA = {
    'subtrilha_ref': referencia,
    'etapa_ref': referencia,
    'etapa_indice': inteiro_entre(0, 2147483647),
}
VALIDAR_RECOMENDACAO_ID = inteiro_entre(1, 2147483647)
DADOS_INCENTIVO = {
    'subtrilha_ref': referencia,
    'etapa_ref': referencia,
    'incentivo_id': referencia,
    'variante': referencia,
}
EVENTOS_TRILHA = {
    'trilha_aberta': {},
    'trilha_tempo_foco': {'duracao_ms': inteiro_entre(1000, 9007199254740991)},
    'tempo_disponivel_selecionado': {'faixa': inteiro_entre(1, 3), 'subtrilha_ref': referencia},
    'oferta_visualizada': {'recomendacao_id': VALIDAR_RECOMENDACAO_ID},
    'etapa_iniciada': DADOS_ETAPA,
    'etapa_adiada': DADOS_ETAPA,
    'etapa_recusada': {
        **DADOS_ETAPA,
        'motivo': lambda valor: valor in ('tempo', 'dificil', 'utilidade', 'recursos', 'outro'),
    },
    'incentivo_exibido': DADOS_INCENTIVO,
    'incentivo_aceito': DADOS_INCENTIVO,
    'incentivo_dispensado': DADOS_INCENTIVO,
}
EVENTOS_PROGRESSO = {
    'etapa_concluida': DADOS_ETAPA,
    'etapa_pulada': DADOS_ETAPA,
    'subtrilha_concluida': {'subtrilha_ref': referencia},
    'subtrilha_reiniciada': {'subtrilha_ref': referencia},
    'reinicio_desfeito': {'subtrilha_ref': referencia, 'reinicio_id': referencia},
}
EVENTOS_TRILHA.update(EVENTOS_PROGRESSO)
EVENTOS_NIVELAMENTO = ('nivelamento_iniciado', 'nivelamento_concluido')
CAMPOS_EVENTO = {'evento_id', 'nome_evento', 'ocorrido_em', 'competencia_id', 'nivel_origem', 'dados'}


def exigir_escolha(usuario_id, competencia_id):
    escolha = db.session.get(UsuarioCompetencia, (usuario_id, competencia_id))
    if escolha is None or not escolha.ativa:
        raise CompetenciaNaoDisponivel('Competência não selecionada pela conta.')


def consultar_progresso(usuario_id, competencia_id, nivel_origem):
    if not inteiro_entre(1, 4)(nivel_origem) or not inteiro_entre(1, 2147483647)(competencia_id):
        raise DadosEventoInvalidos('Competência ou nível de origem inválido.')
    exigir_escolha(usuario_id, competencia_id)
    eventos = db.session.scalars(db.select(EventoUsuario).where(
        EventoUsuario.usuario_id == usuario_id,
        EventoUsuario.competencia_id == competencia_id,
        EventoUsuario.nivel_origem == nivel_origem,
        EventoUsuario.nome_evento.in_(EVENTOS_PROGRESSO),
    ).order_by(EventoUsuario.recebido_em, EventoUsuario.evento_id)).all()
    estados = {}
    reinicios = {}
    for evento in eventos:
        ref = evento.dados['subtrilha_ref']
        nome = evento.nome_evento
        etapas, fechada = estados.get(ref, (set(), False))
        if nome in ('etapa_concluida', 'etapa_pulada'):
            etapas.add(evento.dados['etapa_indice'])
        elif nome == 'subtrilha_concluida':
            fechada = True
        elif nome == 'subtrilha_reiniciada':
            reinicios[ref] = (str(evento.evento_id), etapas, fechada)
            etapas, fechada = set(), False
        elif nome == 'reinicio_desfeito':
            anterior = reinicios.get(ref)
            if anterior and anterior[0] == evento.dados['reinicio_id'] and not etapas and not fechada:
                _, etapas, fechada = reinicios.pop(ref)
        estados[ref] = etapas, fechada

    subtrilhas = {}
    for ref, (etapas, fechada) in estados.items():
        quantidade = next((i for i in range(len(etapas) + 1) if i not in etapas), 0)
        subtrilhas[ref] = {'etapas_processadas': quantidade, 'fechada': fechada}
    return {'subtrilhas': subtrilhas}


def registrar_evento(usuario_id, payload):
    if not isinstance(payload, dict) or payload.keys() - CAMPOS_EVENTO:
        raise DadosEventoInvalidos('Envie um objeto com os campos do evento.')

    nome = payload.get('nome_evento')
    if not isinstance(nome, str) or (
        nome not in EVENTOS_TRILHA and nome not in EVENTOS_NIVELAMENTO and nome != 'competencias_salvas'
    ):
        raise DadosEventoInvalidos('nome_evento inválido.')

    try:
        evento_id = UUID(payload['evento_id'])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise DadosEventoInvalidos('evento_id deve ser um UUID.') from None

    try:
        ocorrido_em = datetime.fromisoformat(payload['ocorrido_em'].replace('Z', '+00:00'))
        if ocorrido_em.utcoffset() is None:
            raise ValueError
        ocorrido_em = ocorrido_em.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise DadosEventoInvalidos('ocorrido_em deve ser uma data ISO 8601 com fuso horário.') from None

    competencia_id = payload.get('competencia_id')
    nivel_origem = payload.get('nivel_origem')
    if nome == 'competencias_salvas':
        if competencia_id is not None or nivel_origem is not None:
            raise DadosEventoInvalidos('Este evento não recebe competência ou nível de origem.')
    elif not inteiro_entre(1, 2147483647)(competencia_id):
        raise DadosEventoInvalidos('competencia_id deve ser um inteiro positivo.')

    if nome in EVENTOS_TRILHA:
        if not inteiro_entre(1, 4)(nivel_origem):
            raise DadosEventoInvalidos('nivel_origem deve ser um inteiro entre 1 e 4.')
    elif nivel_origem is not None:
        raise DadosEventoInvalidos('Este evento não recebe nível de origem.')

    dados = payload.get('dados', {})
    campos = EVENTOS_TRILHA.get(nome, {})
    if nome == 'etapa_iniciada' and isinstance(dados, dict) and 'recomendacao_id' in dados:
        campos = {**campos, 'recomendacao_id': VALIDAR_RECOMENDACAO_ID}
    if not isinstance(dados, dict) or dados.keys() != campos.keys() or any(
        not validar(dados[chave]) for chave, validar in campos.items()
    ):
        raise DadosEventoInvalidos('dados inválidos para este evento.')

    existente = db.session.get(EventoUsuario, (usuario_id, evento_id))
    if existente is not None:
        return

    if competencia_id is not None:
        exigir_escolha(usuario_id, competencia_id)

    if 'recomendacao_id' in campos:
        recomendacao = db.session.scalar(db.select(Recomendacao.id).where(
            Recomendacao.id == dados['recomendacao_id'],
            Recomendacao.usuario_id == usuario_id,
            Recomendacao.competencia_id == competencia_id,
        ))
        if recomendacao is None:
            raise CompetenciaNaoDisponivel('Recomendação não encontrada para esta conta e competência.')

    comando = insert(EventoUsuario).values(
        usuario_id=usuario_id, evento_id=evento_id, nome_evento=nome,
        competencia_id=competencia_id, nivel_origem=nivel_origem,
        ocorrido_em=ocorrido_em, dados=dados,
    ).on_conflict_do_nothing(index_elements=['usuario_id', 'evento_id'])
    db.session.execute(comando)
    db.session.commit()
