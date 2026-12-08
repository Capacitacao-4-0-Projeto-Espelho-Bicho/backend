"""Escolhe e grava as tarefas de cada sub-trilha (habilidade) para cada pessoa.

O catálogo de atividades e suas questões vêm do banco. O ranking exportado
continua disponível para os experimentos offline.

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
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache, wraps
from pathlib import Path

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    Atividade, AtividadeAlternativa, AtividadeQuestao, Execucao, ExecucaoQuestao, FeedbackAtividade,
    Habilidade, PerfilUsuario, ProgressoUsuario, Recomendacao, RespostaAtividade, UsuarioCompetencia,
)
from app.services.atividade_service import DadosInvalidos, inteiro
from app.services.nivelamento_service import bloquear_usuario

DADOS = Path(__file__).resolve().parent.parent / 'data' / 'criatividade'
QUANTIDADE = 3
REGRA_SELECAO = 'catalogo_sql_v1'
LIMITE_MINUTOS = {1: 15, 2: 45, 3: 60}
# Os códigos do CSV de Criatividade usam uma ordem diferente do catálogo SQL.
HABILIDADES_CRIATIVIDADE = {13: 1, 11: 2, 12: 3, 16: 4, 14: 5, 15: 6}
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


def historico(usuario_id, habilidade_id):
    return db.session.scalars(db.select(Recomendacao).where(
        Recomendacao.usuario_id == usuario_id, Recomendacao.habilidade_id == habilidade_id,
        Recomendacao.rodada.is_not(None),
    ).order_by(Recomendacao.id)).all()


def rodada_atual(linhas):
    # uma rodada desfeita só tem canceladas e deixa de contar
    return max((r.rodada for r in linhas if r.status != 'cancelada'), default=0)


@dataclass
class Plano:
    """O que `preencher` faria numa sub-trilha. `planejar` monta sem gravar nada."""
    habilidade: Habilidade
    progresso: 'ProgressoUsuario | None'
    nivel: int
    tempo: int
    rodada: int
    linhas: list
    vagas: dict  # ordem -> Recomendacao que fica (sem as vencidas)
    ajustes: dict  # ordem -> (nível, tempo, motivos das recusas): a situação que a vaga deve ter
    vencidas: list = field(default_factory=list)  # tarefas abertas de outro nível ou tempo
    novas: dict = field(default_factory=dict)  # ordem -> id da atividade que entraria

    @property
    def desatualizado(self):
        return bool(self.vencidas or self.novas)


def planejar(usuario_id, habilidade, tempo, nivel_forcado=None, nova_rodada=False):
    """Lê o histórico e escolhe as tarefas que faltam na rodada atual, sem gravar nada.

    `nivel_usado` e `tempo_usado` são a situação usada para escolher a tarefa da vaga (nível e
    faixa de tempo da pessoa, um a menos por recusa "dificil" ou "tempo" naquela vaga). Uma tarefa
    aberta cuja situação não é mais a atual vence e dá lugar a outra."""
    progresso = db.session.get(ProgressoUsuario, (usuario_id, habilidade.competencia_id))
    nivel = nivel_forcado or (progresso.nivel_atual if progresso else 1)
    linhas = historico(usuario_id, habilidade.id)
    if nova_rodada or not rodada_atual(linhas):
        rodada = max((r.rodada for r in linhas), default=0) + 1
    else:
        rodada = rodada_atual(linhas)

    da_rodada = [r for r in linhas if r.rodada == rodada]
    vistas = {r.atividade_id for r in linhas
              if r.rodada != rodada and r.status in ('concluida', 'pulada', 'recusada')}
    recusadas = [r for r in da_rodada if r.status == 'recusada']
    plano = Plano(habilidade, progresso, nivel, tempo, rodada, linhas,
                  {r.ordem: r for r in da_rodada if r.status not in ('recusada', 'cancelada')}, {})

    for ordem in range(1, QUANTIDADE + 1):
        motivos = [r.motivo_recusa for r in recusadas if r.ordem == ordem]
        plano.ajustes[ordem] = (limitar(nivel - motivos.count('dificil'), 4),
                                limitar(tempo - motivos.count('tempo'), 3), motivos)
        aberta = plano.vagas.get(ordem)
        if aberta and aberta.status == 'gerada' and (aberta.nivel_usado, aberta.tempo_usado) != plano.ajustes[ordem][:2]:
            plano.vencidas.append(plano.vagas.pop(ordem))

    excluidas = {r.atividade_id for r in (*plano.vagas.values(), *recusadas)}
    for ordem in range(1, QUANTIDADE + 1):
        if ordem in plano.vagas:
            continue
        n, t, _ = plano.ajustes[ordem]
        candidata = db.session.scalar(
            db.select(Atividade.id)
            .where(
                Atividade.competencia_id == habilidade.competencia_id,
                Atividade.habilidade_id == habilidade.id,
                Atividade.dificuldade == n,
                Atividade.id.not_in(excluidas),
                Atividade.questoes.any(),
            )
            .order_by(
                Atividade.duracao_min > LIMITE_MINUTOS[t],
                Atividade.id.in_(vistas),
                Atividade.duracao_min, Atividade.id,
            ).limit(1)
        )
        if candidata is not None:
            plano.novas[ordem] = candidata
            excluidas.add(candidata)
    return plano


def montar(plano):
    """A sub-trilha com as tarefas que estão nas vagas do plano."""
    habilidade, vagas = plano.habilidade, plano.vagas
    atividades = {
        atividade.id: atividade for atividade in db.session.scalars(
            db.select(Atividade)
            .where(Atividade.id.in_({r.atividade_id for r in vagas.values()}))
            .options(selectinload(Atividade.questoes).selectinload(AtividadeQuestao.alternativas))
        )
    } if vagas else {}
    return {
        'habilidade_id': habilidade.id, 'habilidade_nome': habilidade.nome,
        'nivel': plano.nivel, 'tempo': plano.tempo, 'rodada': plano.rodada if vagas or plano.linhas else 0,
        'tarefas': [
            serializar(vagas[o], atividades[vagas[o].atividade_id], habilidade, plano.ajustes[o][2],
                       plano.nivel, plano.tempo)
            for o in sorted(vagas)
        ],
    }


def preencher(usuario_id, habilidade, tempo, nivel_forcado=None, nova_rodada=False):
    """Garante as vagas da rodada atual e devolve a sub-trilha. Quem chama faz o commit."""
    plano = planejar(usuario_id, habilidade, tempo, nivel_forcado, nova_rodada)
    for r in plano.vencidas:
        r.status, r.data_decisao = 'cancelada', agora()
    db.session.flush()  # libera as vagas antes de gravar as novas

    progresso = plano.progresso
    for ordem, atividade_id in plano.novas.items():
        n, t, _ = plano.ajustes[ordem]
        nova = Recomendacao(
            usuario_id=usuario_id, atividade_id=atividade_id, competencia_id=habilidade.competencia_id,
            avaliacao_id=progresso.avaliacao_id if progresso else None, regra_usada=REGRA_SELECAO, status='gerada',
            habilidade_id=habilidade.id, rodada=plano.rodada, ordem=ordem, nivel_usado=n, tempo_usado=t,
            nota=Decimal('0'),
        )
        db.session.add(nova)
        plano.vagas[ordem] = nova
    db.session.flush()
    return montar(plano)


def serializar(rec, atividade, habilidade, motivos, nivel, tempo):
    prefixo = 'CRI' if habilidade.competencia_id == 3 else f'C{habilidade.competencia_id}'
    numero_habilidade = HABILIDADES_CRIATIVIDADE.get(habilidade.id, habilidade.ordem)
    codigo = atividade.codigo or f'{prefixo}-H{numero_habilidade}-T{atividade.id:010d}'
    descricao = (atividade.descricao or '').splitlines()
    tipo = next((linha.removeprefix('Tipo: ').strip() for linha in descricao if linha.startswith('Tipo: ')),
                'Atividade')
    texto = '\n'.join(linha for linha in descricao if not linha.startswith(
        ('Código de origem: ', 'Tipo: ', 'Tempo disponível: ')
    )).strip()
    objetivo, _, instrucao = texto.partition('\n\n')
    if not instrucao and atividade.questoes:
        instrucao = atividade.questoes[0].instrucoes or ''
    faixa_tarefa = next((faixa for faixa, limite in LIMITE_MINUTOS.items()
                         if atividade.duracao_min <= limite), 3)
    partes = []
    if motivos and rec.status == 'gerada':
        partes.append('Escolhemos outra tarefa para você.')
        if 'tempo' in motivos and faixa_tarefa < tempo:
            partes.append('Esta é mais curta.')
        if 'dificil' in motivos and atividade.dificuldade < nivel:
            partes.append('Esta é um pouco mais fácil.')
    return {
        'id': rec.id, 'ordem': rec.ordem, 'status': rec.status, 'regra': rec.regra_usada,
        'nota': float(rec.nota), 'nivel': rec.nivel_usado, 'tempo': rec.tempo_usado,
        'ajustada': ' '.join(partes) or None,
        'data_inicio': rec.data_inicio.replace(tzinfo=timezone.utc).isoformat() if rec.data_inicio else None,
        'tarefa': {
            'atividade_id': atividade.id, 'codigo': codigo, 'nivel': atividade.dificuldade,
            'tempo': faixa_tarefa, 'duracao_min': atividade.duracao_min, 'tipo': tipo,
            'titulo': atividade.nome, 'objetivo': objetivo, 'instrucao': instrucao,
            'questoes': [
                {'ordem': q.ordem, 'enunciado': q.enunciado, 'alternativas': [
                    {'ordem': a.ordem, 'letra': chr(64 + i) if i <= 26 else str(i), 'texto': a.texto}
                    for i, a in enumerate(q.alternativas, 1)
                ]}
                for q in atividade.questoes
            ],
        },
    }


def gravar(func):
    """Confirma tudo no fim ou desfaz tudo."""
    @wraps(func)
    def wrapper(usuario_id, *args, **kwargs):
        try:
            bloquear_usuario(usuario_id)  # serializa chamadas concorrentes da mesma pessoa
            resultado = func(usuario_id, *args, **kwargs)
            db.session.commit()
            return resultado
        except Exception:
            db.session.rollback()
            raise
    return wrapper


@gravar
def selecionar_tarefas(usuario_id, competencia_id, nivel_usuario=None, *, tempo=None):
    if nivel_usuario is not None and inteiro(nivel_usuario, 'nivel_usuario') > 4:
        raise DadosInvalidos('nivel_usuario deve ser de 1 a 4.')
    exigir_competencia(usuario_id, competencia_id)
    situacao = resolver_tempo(usuario_id, (tempo, nivel_usuario))
    habilidades = db.session.scalars(db.select(Habilidade).where(
        Habilidade.competencia_id == competencia_id).order_by(Habilidade.ordem)).all()
    subs = [preencher(usuario_id, h, *situacao) for h in habilidades]
    return {'competencia_id': competencia_id, 'tempo': situacao[0], 'habilidades': subs}


def consultar_tarefas(usuario_id, competencia_id, nivel_usuario=None):
    """As tarefas já gravadas da rodada atual de cada sub-trilha, sem gravar nada.

    `desatualizada` diz se `selecionar_tarefas` mudaria algo agora: sub-trilha sem tarefas, vaga
    vazia que tem candidata ou tarefa aberta de outro nível ou tempo (o nivelamento ou o perfil
    mudou). Nesse caso as tarefas vencidas não vêm na resposta e o cliente deve chamar o POST."""
    if nivel_usuario is not None and inteiro(nivel_usuario, 'nivel_usuario') > 4:
        raise DadosInvalidos('nivel_usuario deve ser de 1 a 4.')
    exigir_competencia(usuario_id, competencia_id)
    tempo, nivel = resolver_tempo(usuario_id, (None, nivel_usuario))  # sem tempo no corpo, só lê o perfil
    habilidades = db.session.scalars(db.select(Habilidade).where(
        Habilidade.competencia_id == competencia_id).order_by(Habilidade.ordem)).all()
    planos = [planejar(usuario_id, h, tempo, nivel) for h in habilidades]
    return {'competencia_id': competencia_id, 'tempo': tempo,
            'desatualizada': any(p.desatualizado for p in planos),
            'habilidades': [montar(p) for p in planos]}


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


def salvar_resultado(rec, escolhidas, utilidade):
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
        data_inicio=rec.data_inicio, data_conclusao=fim, pontuacao_total=total,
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
    if status not in ('em_andamento', 'concluida', 'recusada', 'pulada'):
        raise DadosInvalidos('Informe status: em_andamento, concluida, recusada ou pulada.')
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
    if rec.status != status:
        if rec.status not in ('gerada', 'aceita', 'em_andamento'):
            raise Conflito('Esta tarefa já foi decidida.')
        rec.status = status
        if status == 'em_andamento':
            rec.data_inicio = rec.data_inicio or agora()
        else:
            rec.data_decisao = agora()
            rec.motivo_recusa = motivo.strip() or None if motivo else None
            if resultado:
                escolhidas, utilidade, duracao = resultado
                rec.data_inicio = rec.data_inicio or rec.data_decisao - timedelta(seconds=duracao)
                salvar_resultado(rec, escolhidas, utilidade)
    elif status == 'em_andamento' and rec.data_inicio is None:
        rec.data_inicio = agora()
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
