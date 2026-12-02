"""Escolhe e grava as tarefas de cada sub-trilha (habilidade) para cada pessoa.

O random forest (ml/tarefas_rf) é aplicado fora da API: exportar.py pontua as 60 tarefas para
cada perfil (nível 1-4 x tempo 1-3) e grava app/data/criatividade/. Aqui só se consulta esse
ranking, então o resultado é o do modelo sem scikit-learn em produção.

Cada tarefa dada é uma linha de `recomendacao`; linhas nunca são apagadas. Uma sub-trilha tem
QUANTIDADE vagas (`ordem`) por `rodada`:
  gerada     é a tarefa da vaga, ainda por fazer
  concluida / pulada   fecham a vaga
  recusada   saiu a pedido da pessoa; a vaga recebe outra
  cancelada  saiu porque o nível ou o tempo mudou, ou a rodada foi desfeita

O tempo vem do perfil (perfil_usuario.tempo, escolhido no cadastro). Quando o corpo traz `tempo`,
a pessoa trocou a faixa na sub-trilha: o perfil é atualizado e o trigger guarda o valor anterior em
historico_perfil. Assim a mesma conta recebe as mesmas tarefas em qualquer aparelho.
"""
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

from app.extensions import db
from app.models import (
    Atividade, AtividadeAlternativa, AtividadeQuestao, Execucao, ExecucaoQuestao, FeedbackAtividade,
    Habilidade, PerfilUsuario, ProgressoUsuario, Recomendacao, RespostaAtividade, UsuarioCompetencia,
)
from app.services.atividade_service import DadosInvalidos, inteiro
from app.services.nivelamento_service import bloquear_usuario

DADOS = Path(__file__).resolve().parent.parent / 'data' / 'criatividade'
QUANTIDADE = 3
TEMPO_PADRAO = 2
MINUTOS = {1: 10, 2: 25, 3: 45}
TEMPO_VALOR = {1: 'ate_15_min', 2: '15_a_30_min', 3: '30_a_60_min'}
# As faixas do cadastro não são as do modelo; quem tem 30 a 45 min fica na faixa 2 (15 a 30 min).
FAIXA_DO_PERFIL = {'ate_15_min': 1, '15_a_45_min': 2, 'mais_45_min': 3}
PERFIL_DA_FAIXA = {faixa: valor for valor, faixa in FAIXA_DO_PERFIL.items()}
MOTIVO_MAX = 500
DURACAO_MAX_SEG = 24 * 60 * 60


class NaoEncontrado(LookupError):
    pass


class Conflito(ValueError):
    pass


@lru_cache(maxsize=1)
def catalogo():
    tarefas = json.loads((DADOS / 'tarefas.json').read_text(encoding='utf-8'))
    ranking = json.loads((DADOS / 'ranking.json').read_text(encoding='utf-8'))
    return tarefas['tarefas'], ranking['ranking'], ranking['meta']['regra']


def limitar(n, maximo):
    return min(max(n, 1), maximo)


def ranquear(habilidade_id, nivel, tempo, excluir=()):
    lista = catalogo()[1].get(f'{habilidade_id}|{limitar(nivel, 4)}|{limitar(tempo, 3)}', [])
    return [(codigo, nota) for codigo, nota in lista if codigo not in excluir]


def carregar_tarefas():
    """Cria as atividades que faltam (pelo código). Repetir não duplica nem altera as existentes."""
    tarefas = catalogo()[0]
    try:
        existentes = set(db.session.scalars(db.select(Atividade.codigo).where(Atividade.codigo.in_(tarefas))))
        competencias = dict(db.session.execute(
            db.select(Habilidade.id, Habilidade.competencia_id)
            .where(Habilidade.id.in_({t['habilidadeId'] for t in tarefas.values()}))
        ).tuples().all())
        novas = [t for codigo, t in tarefas.items() if codigo not in existentes]
        for t in novas:
            atividade = Atividade(
                codigo=t['codigo'], nome=t['titulo'], descricao=t['objetivo'],
                competencia_id=competencias[t['habilidadeId']], habilidade_id=t['habilidadeId'],
                dificuldade=t['nivel'], duracao_min=MINUTOS[t['tempo']], tempo=TEMPO_VALOR[t['tempo']],
            )
            for q in t['questoes']:
                atividade.questoes.append(AtividadeQuestao(
                    enunciado=q['enunciado'], instrucoes=t['instrucao'], ordem=q['ordem'],
                    alternativas=[AtividadeAlternativa(texto=a['texto'], ordem=a['ordem'], pontuacao=a['pontos'])
                                  for a in q['alternativas']],
                ))
            db.session.add(atividade)
        db.session.commit()
        return len(novas)
    except Exception:
        db.session.rollback()
        raise


def ler_situacao(dados, permitir_nivel=False):
    """(tempo, nível forçado) do corpo. Sem `tempo`, vale o do perfil (resolver_tempo).
    O nível só pode ser forçado em desenvolvimento."""
    if not isinstance(dados, dict):
        raise DadosInvalidos('Envie um objeto JSON válido.')
    tempo = dados.get('tempo')
    if tempo is not None and inteiro(tempo, 'tempo') > 3:
        raise DadosInvalidos('tempo deve ser 1, 2 ou 3.')
    nivel = dados.get('nivel') if permitir_nivel else None
    if nivel is not None and inteiro(nivel, 'nivel') > 4:
        raise DadosInvalidos('nivel deve ser de 1 a 4.')
    return tempo, nivel


def resolver_tempo(usuario_id, situacao):
    """Troca o tempo do corpo pelo do perfil. Com tempo no corpo, grava a nova faixa no perfil."""
    tempo, nivel = situacao
    perfil = db.session.scalar(db.select(PerfilUsuario).where(PerfilUsuario.usuario_id == usuario_id))
    if tempo is None:
        return (FAIXA_DO_PERFIL.get(perfil.tempo, TEMPO_PADRAO) if perfil else TEMPO_PADRAO), nivel
    if perfil is not None and perfil.tempo != PERFIL_DA_FAIXA[tempo]:
        perfil.tempo = PERFIL_DA_FAIXA[tempo]
        perfil.origem_atualizacao = 'recomendacao'
        db.session.flush()
    return tempo, nivel


def agora():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def exigir_competencia(usuario_id, competencia_id):
    selecao = db.session.get(UsuarioCompetencia, (usuario_id, competencia_id))
    if selecao is None or not selecao.ativa:
        raise NaoEncontrado('Competência não selecionada pelo usuário.')


def codigos_por_atividade(habilidade_id):
    tarefas = catalogo()[0]
    linhas = db.session.execute(db.select(Atividade.id, Atividade.codigo).where(
        Atividade.habilidade_id == habilidade_id, Atividade.codigo.is_not(None))).tuples()
    return {i: c for i, c in linhas if c in tarefas}


def historico(usuario_id, habilidade_id):
    return db.session.scalars(db.select(Recomendacao).where(
        Recomendacao.usuario_id == usuario_id, Recomendacao.habilidade_id == habilidade_id,
        Recomendacao.rodada.is_not(None),
    ).order_by(Recomendacao.id)).all()


def rodada_atual(linhas):
    # uma rodada desfeita só tem canceladas e deixa de contar
    return max((r.rodada for r in linhas if r.status != 'cancelada'), default=0)


def preencher(usuario_id, habilidade, tempo, nivel_forcado=None, nova_rodada=False):
    """Garante as vagas da rodada atual e devolve a sub-trilha. Quem chama faz o commit."""
    regra = catalogo()[2]
    codigos = codigos_por_atividade(habilidade.id)
    if not codigos:
        return None
    ids = {c: i for i, c in codigos.items()}
    progresso = db.session.get(ProgressoUsuario, (usuario_id, habilidade.competencia_id))
    nivel = nivel_forcado or (progresso.nivel_atual if progresso else 1)
    linhas = historico(usuario_id, habilidade.id)
    if nova_rodada or not rodada_atual(linhas):
        rodada = max((r.rodada for r in linhas), default=0) + 1
    else:
        rodada = rodada_atual(linhas)

    da_rodada = [r for r in linhas if r.rodada == rodada]
    vistas = {codigos.get(r.atividade_id) for r in linhas
              if r.rodada != rodada and r.status in ('concluida', 'pulada', 'recusada')}
    recusadas = [r for r in da_rodada if r.status == 'recusada']
    vagas = {r.ordem: r for r in da_rodada if r.status not in ('recusada', 'cancelada')}

    ajustes = {}
    for ordem in range(1, QUANTIDADE + 1):
        motivos = [r.motivo_recusa for r in recusadas if r.ordem == ordem]
        ajustes[ordem] = (limitar(nivel - motivos.count('dificil'), 4),
                          limitar(tempo - motivos.count('tempo'), 3), motivos)
        aberta = vagas.get(ordem)
        if aberta and aberta.status == 'gerada' and (aberta.nivel_usado, aberta.tempo_usado) != ajustes[ordem][:2]:
            aberta.status, aberta.data_decisao = 'cancelada', agora()
            del vagas[ordem]
    db.session.flush()  # libera as vagas antes de gravar as novas

    for ordem in range(1, QUANTIDADE + 1):
        if ordem in vagas:
            continue
        n, t, _ = ajustes[ordem]
        base = {codigos.get(r.atividade_id) for r in [*vagas.values(), *recusadas]}
        # prefere tarefas que a pessoa ainda não viu; sem elas, repete as de rodadas anteriores
        lista = [(c, v) for c, v in ranquear(habilidade.id, n, t, base) if c in ids]
        lista = [(c, v) for c, v in lista if c not in vistas] or lista
        if not lista:
            break
        codigo, nota = lista[0]
        nova = Recomendacao(
            usuario_id=usuario_id, atividade_id=ids[codigo], competencia_id=habilidade.competencia_id,
            avaliacao_id=progresso.avaliacao_id if progresso else None, regra_usada=regra, status='gerada',
            habilidade_id=habilidade.id, rodada=rodada, ordem=ordem, nivel_usado=n, tempo_usado=t, nota=nota,
        )
        db.session.add(nova)
        vagas[ordem] = nova
    db.session.flush()
    return {
        'habilidade_id': habilidade.id, 'nivel': nivel, 'tempo': tempo, 'rodada': rodada,
        'tarefas': [serializar(vagas[o], codigos, ajustes[o][2], nivel, tempo) for o in sorted(vagas)],
    }


def serializar(rec, codigos, motivos, nivel, tempo):
    t = catalogo()[0][codigos[rec.atividade_id]]
    partes = []
    if motivos and rec.status == 'gerada':
        partes.append('Escolhemos outra tarefa para você.')
        if 'tempo' in motivos and t['tempo'] < tempo:
            partes.append('Esta é mais curta.')
        if 'dificil' in motivos and t['nivel'] < nivel:
            partes.append('Esta é um pouco mais fácil.')
    return {
        'id': rec.id, 'ordem': rec.ordem, 'status': rec.status, 'regra': rec.regra_usada,
        'nota': float(rec.nota), 'nivel': rec.nivel_usado, 'tempo': rec.tempo_usado,
        'ajustada': ' '.join(partes) or None,
        'tarefa': {
            'atividade_id': rec.atividade_id, 'codigo': t['codigo'], 'nivel': t['nivel'], 'tempo': t['tempo'],
            'duracao_min': MINUTOS[t['tempo']], 'tipo': t['tipo'], 'titulo': t['titulo'],
            'objetivo': t['objetivo'], 'instrucao': t['instrucao'],
            # os pontos das alternativas nunca saem da API
            'questoes': [{'ordem': q['ordem'], 'enunciado': q['enunciado'],
                          'alternativas': [{k: a[k] for k in ('ordem', 'letra', 'texto')} for a in q['alternativas']]}
                         for q in t['questoes']],
        },
    }


def gravar(func):
    """Confirma tudo no fim ou desfaz tudo."""
    def wrapper(usuario_id, *args):
        try:
            bloquear_usuario(usuario_id)  # serializa chamadas concorrentes da mesma pessoa
            resultado = func(usuario_id, *args)
            db.session.commit()
            return resultado
        except Exception:
            db.session.rollback()
            raise
    return wrapper


@gravar
def recomendar_competencia(usuario_id, competencia_id, situacao):
    exigir_competencia(usuario_id, competencia_id)
    situacao = resolver_tempo(usuario_id, situacao)
    habilidades = db.session.scalars(db.select(Habilidade).where(
        Habilidade.competencia_id == competencia_id).order_by(Habilidade.ordem)).all()
    subs = [preencher(usuario_id, h, *situacao) for h in habilidades]
    return {'competencia_id': competencia_id, 'tempo': situacao[0], 'habilidades': [s for s in subs if s]}


def obter_habilidade(usuario_id, habilidade_id):
    habilidade = db.session.get(Habilidade, habilidade_id)
    if habilidade is None:
        raise NaoEncontrado('Habilidade não encontrada.')
    exigir_competencia(usuario_id, habilidade.competencia_id)
    return habilidade


def ler_resultado(dados):
    """Valida o formato de respostas, utilidade e duração. A existência é conferida em salvar_resultado."""
    respostas, utilidade = dados.get('respostas'), dados.get('utilidade')
    if not isinstance(respostas, list) or not respostas or any(not isinstance(r, dict) for r in respostas):
        raise DadosInvalidos('Envie respostas como uma lista de {questao, alternativa}.')
    escolhidas = {}
    for r in respostas:
        questao = inteiro(r.get('questao'), 'respostas.questao')
        if questao in escolhidas:
            raise DadosInvalidos('respostas não pode repetir uma questão.')
        escolhidas[questao] = inteiro(r.get('alternativa'), 'respostas.alternativa')
    if type(utilidade) is not int or not 1 <= utilidade <= 5:
        raise DadosInvalidos('utilidade deve ser um inteiro de 1 a 5.')
    duracao = dados.get('duracao_seg', 0)
    if type(duracao) is not int or duracao < 0:
        raise DadosInvalidos('duracao_seg deve ser um inteiro não negativo.')
    return escolhidas, utilidade, min(duracao, DURACAO_MAX_SEG)


def salvar_resultado(rec, escolhidas, utilidade, duracao):
    """Grava a execução concluída, as respostas com os pontos da época e a utilidade."""
    atividade = db.session.get(Atividade, rec.atividade_id)
    questoes = {q.ordem: q for q in atividade.questoes}
    if set(escolhidas) != set(questoes):
        raise DadosInvalidos('Responda a todas as questões da tarefa, e só a elas.')
    itens = []
    for ordem, q in questoes.items():
        alternativa = next((a for a in q.alternativas if a.ordem == escolhidas[ordem]), None)
        if alternativa is None:
            raise DadosInvalidos(f'A questão {ordem} não tem a alternativa informada.')
        itens.append((q, alternativa, max(a.pontuacao for a in q.alternativas)))
    total = sum((a.pontuacao for _, a, _ in itens), Decimal('0'))
    maximo = sum((m for _, _, m in itens), Decimal('0'))
    fim = rec.data_decisao
    execucao = Execucao(
        recomendacao_id=rec.id, atividade_id=rec.atividade_id, status='concluida',
        data_inicio=fim - timedelta(seconds=duracao), data_conclusao=fim, pontuacao_total=total,
        # o banco não aceita máximo zero: sem pontos possíveis não há percentual
        pontuacao_maxima=maximo or None,
        percentual_pontuacao=(total * 100 / maximo).quantize(Decimal('0.01'), ROUND_HALF_UP) if maximo else None,
    )
    db.session.add(execucao)
    db.session.flush()
    db.session.add_all([ExecucaoQuestao(execucao_id=execucao.id, atividade_id=rec.atividade_id,
                                        questao_id=q.id, pontuacao_maxima=m) for q, _, m in itens])
    db.session.flush()
    db.session.add_all([RespostaAtividade(execucao_id=execucao.id, questao_id=q.id, alternativa_id=a.id,
                                          pontuacao_obtida=a.pontuacao) for q, a, _ in itens])
    db.session.add(FeedbackAtividade(execucao_id=execucao.id, avaliacao_likert=utilidade))
    db.session.flush()


@gravar
def decidir(usuario_id, recomendacao_id, dados, situacao):
    status, motivo = dados.get('status'), dados.get('motivo')
    if status not in ('concluida', 'recusada', 'pulada'):
        raise DadosInvalidos('Informe status: concluida, recusada ou pulada.')
    if status == 'recusada' and (not isinstance(motivo, str) or not motivo.strip()):
        raise DadosInvalidos('Informe o motivo da recusa.')
    if motivo is not None and (not isinstance(motivo, str) or len(motivo) > MOTIVO_MAX):
        raise DadosInvalidos(f'motivo deve ser um texto de até {MOTIVO_MAX} caracteres.')
    resultado = ler_resultado(dados) if status == 'concluida' else None
    rec = db.session.scalar(db.select(Recomendacao).where(
        Recomendacao.id == recomendacao_id, Recomendacao.usuario_id == usuario_id,
        Recomendacao.rodada.is_not(None)))
    if rec is None:
        raise NaoEncontrado('Recomendação não encontrada.')
    habilidade = obter_habilidade(usuario_id, rec.habilidade_id)
    situacao = resolver_tempo(usuario_id, situacao)
    if rec.rodada != rodada_atual(historico(usuario_id, habilidade.id)):
        raise Conflito('Esta tarefa não é da rodada atual.')
    if rec.status == 'gerada':
        rec.status, rec.data_decisao = status, agora()
        rec.motivo_recusa = motivo.strip() or None if motivo else None
        db.session.flush()
        if resultado:
            salvar_resultado(rec, *resultado)
    elif rec.status != status:  # repetir a mesma decisão é inofensivo
        raise Conflito('Esta tarefa já foi decidida.')
    return preencher(usuario_id, habilidade, *situacao)


@gravar
def refazer(usuario_id, habilidade_id, situacao):
    habilidade = obter_habilidade(usuario_id, habilidade_id)
    situacao = resolver_tempo(usuario_id, situacao)
    if not historico(usuario_id, habilidade_id):
        raise Conflito('Esta sub-trilha ainda não tem tarefas.')
    return preencher(usuario_id, habilidade, *situacao, True)


@gravar
def desfazer_refazer(usuario_id, habilidade_id, situacao):
    habilidade = obter_habilidade(usuario_id, habilidade_id)
    situacao = resolver_tempo(usuario_id, situacao)
    linhas = historico(usuario_id, habilidade_id)
    rodada = rodada_atual(linhas)
    novas = [r for r in linhas if r.rodada == rodada and r.status != 'cancelada']
    tem_anterior = any(r.rodada < rodada and r.status != 'cancelada' for r in linhas)
    if not tem_anterior or any(r.status != 'gerada' for r in novas):
        raise Conflito('Não dá mais para desfazer: a nova rodada já começou.')
    for r in novas:
        r.status, r.data_decisao = 'cancelada', agora()
    db.session.flush()
    return preencher(usuario_id, habilidade, *situacao)
