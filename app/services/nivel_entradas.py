"""As 13 entradas do modelo de nível de uma pessoa numa competência, lidas do banco.

As definições são as de random-forest-capacitacao-main/caracteristicas.py (`pessoa_nivel`), com que o
modelo foi treinado; verificar_sql_nivel.py, na mesma pasta, confere que as duas dão o mesmo resultado.
O banco só fornece as linhas; a conta é feita aqui, em Python, do mesmo jeito.

  * histórico = tarefas do recomendador (`recomendacao.rodada` preenchida) da mesma pessoa e competência,
    tudo até `agora`, inclusive. Tarefa cancelada pelo sistema (o nível ou o tempo mudou) não conta: senão
    cada troca de nível contaria como desistência e puxaria o nível para baixo de novo;
  * vista = o primeiro sinal de que a pessoa abriu a tarefa: oferta_visualizada (ou etapa_iniciada com
    recomendacao_id), início, recusa, pulo ou conclusão. Na simulação toda tarefa é vista antes da decisão;
  * nivelamento = o último concluído até `agora` (o mesmo de progresso_usuario.nivel_atual);
  * tempo do perfil em 15, 30 ou 60 minutos (sem perfil: 30). historico_perfil guarda o valor anterior a
    cada mudança, então o perfil de um instante passado também sai certo;
  * tempo gasto = fim - início da execução; zero conta como "não enviado";
  * desistências = tarefas recusadas ou puladas nos últimos 14 dias;
  * recentes = as últimas 5 vistas e as últimas 5 concluídas.
Os carimbos sem fuso do banco estão em UTC (padrão do Neon). Com `agora` (testes, verificar_sql_nivel.py),
nada depois dele conta. Sem `agora` (produção), tudo o que está no banco conta: parte dos carimbos vem do
relógio do banco e parte do relógio do app, e um corte exato poderia perder o que acabou de ser gravado.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

from app.extensions import db

RECENTES = 5
JANELA_DESISTENCIAS = timedelta(days=14)
MINUTOS_DO_PERFIL = {'ate_15_min': 15, '15_a_45_min': 30, 'mais_45_min': 60}
MINUTOS_SEM_PERFIL = 30
EVENTOS_DE_VISTA = ('oferta_visualizada', 'etapa_iniciada')
ENTRADAS = (
    'nivel_inicial', 'tempo_disponivel_min',
    'vistas_anteriores', 'concluidas_anteriores', 'taxa_conclusao_anterior',
    'tempo_medio_anterior_min', 'pontuacao_media_anterior_pct', 'ultimo_nivel_concluido',
    'desistencias_14d',
    'nivel_medio_vistas_recentes', 'taxa_conclusao_recente',
    'nivel_medio_concluidas_recentes', 'pontuacao_media_recente',
)

CONSULTA_TAREFAS = sa.text("""
    SELECT r.id, a.dificuldade, r.status, r.data_inicio, r.data_decisao,
           e.data_inicio AS execucao_inicio, e.data_conclusao, e.percentual_pontuacao,
           (SELECT min(LEAST(v.ocorrido_em, v.recebido_em)) AT TIME ZONE 'UTC'
            FROM engajamento.evento_usuario v
            WHERE v.usuario_id = r.usuario_id AND v.nome_evento IN :eventos_de_vista
              AND v.dados->>'recomendacao_id' = r.id::text
              AND (CAST(:agora AS timestamp) IS NULL
                   OR LEAST(v.ocorrido_em, v.recebido_em) AT TIME ZONE 'UTC' <= :agora)) AS visualizada_em
    FROM capacitacao.recomendacao r
    JOIN capacitacao.atividade a ON a.id = r.atividade_id
    LEFT JOIN capacitacao.execucao e ON e.recomendacao_id = r.id AND e.status = 'concluida'
    WHERE r.usuario_id = :usuario_id AND r.competencia_id = :competencia_id AND r.rodada IS NOT NULL
      AND (CAST(:agora AS timestamp) IS NULL OR r.data_gerada <= :agora)
      AND NOT (r.status = 'cancelada' AND (CAST(:agora AS timestamp) IS NULL OR r.data_decisao <= :agora))
""").bindparams(sa.bindparam('eventos_de_vista', expanding=True))

CONSULTA_PESSOA = sa.text("""
    SELECT
        (SELECT au.nivel_id FROM capacitacao.avaliacao_usuario au
         WHERE au.usuario_id = :usuario_id AND au.competencia_id = :competencia_id
           AND au.tipo = 'nivelamento' AND au.status = 'concluida' AND au.nivel_id IS NOT NULL
           AND (CAST(:agora AS timestamp) IS NULL OR au.data_conclusao <= :agora)
         ORDER BY au.data_conclusao DESC NULLS LAST, au.id DESC LIMIT 1) AS nivel_inicial,
        COALESCE(
            (SELECT hp.tempo FROM capacitacao.historico_perfil hp
             WHERE hp.usuario_id = :usuario_id AND hp.data_registro > :agora
             ORDER BY hp.data_registro, hp.id LIMIT 1),
            (SELECT p.tempo FROM capacitacao.perfil_usuario p WHERE p.usuario_id = :usuario_id)) AS tempo
""")


@dataclass(frozen=True)
class Tarefa:
    """Uma tarefa do histórico como era em `agora`."""
    id: int
    dificuldade: int
    vista_em: datetime | None
    concluida_em: datetime | None
    duracao_seg: float | None
    pontuacao_pct: float | None
    desistida_em: datetime | None  # recusada ou pulada


def _media(valores):
    return sum(valores) / len(valores) if valores else None


def _ate(momento, agora):
    return momento if momento is not None and (agora is None or momento <= agora) else None


def tarefa_em(linha, agora=None):
    """A linha do banco como a pessoa a tinha em `agora` (o que veio depois não conta; None = tudo)."""
    concluida_em = _ate(linha.data_conclusao, agora) if linha.status == 'concluida' else None
    decidida_em = _ate(linha.data_decisao, agora)
    sinais = [linha.visualizada_em, _ate(linha.data_inicio, agora), concluida_em]
    if linha.status in ('concluida', 'recusada', 'pulada'):
        sinais.append(decidida_em)
    sinais = [s for s in sinais if s is not None]
    duracao = None
    if concluida_em is not None and linha.execucao_inicio is not None:
        duracao = (concluida_em - linha.execucao_inicio).total_seconds() or None
    return Tarefa(
        id=linha.id, dificuldade=linha.dificuldade, vista_em=min(sinais) if sinais else None,
        concluida_em=concluida_em, duracao_seg=duracao,
        pontuacao_pct=(float(linha.percentual_pontuacao)
                       if concluida_em is not None and linha.percentual_pontuacao is not None else None),
        desistida_em=decidida_em if linha.status in ('recusada', 'pulada') else None,
    )


def calcular(tarefas, nivel_inicial, tempo_perfil, agora):
    """As entradas a partir das tarefas já cortadas em `agora` (mesma conta de pessoa_nivel)."""
    vistas = sorted((t for t in tarefas if t.vista_em is not None), key=lambda t: (t.vista_em, t.id))
    conclusoes = sorted((t for t in tarefas if t.concluida_em is not None), key=lambda t: (t.concluida_em, t.id))
    inicio = agora - JANELA_DESISTENCIAS
    vistas_recentes = vistas[-RECENTES:]
    recentes = conclusoes[-RECENTES:]
    return {
        'nivel_inicial': nivel_inicial,
        'tempo_disponivel_min': MINUTOS_DO_PERFIL.get(tempo_perfil, MINUTOS_SEM_PERFIL),
        'vistas_anteriores': len(vistas),
        'concluidas_anteriores': len(conclusoes),
        'taxa_conclusao_anterior': len(conclusoes) / len(vistas) if vistas else None,
        'tempo_medio_anterior_min': _media([t.duracao_seg / 60 for t in conclusoes if t.duracao_seg]),
        'pontuacao_media_anterior_pct': _media([t.pontuacao_pct for t in conclusoes if t.pontuacao_pct is not None]),
        'ultimo_nivel_concluido': conclusoes[-1].dificuldade if conclusoes else None,
        'desistencias_14d': sum(1 for t in tarefas if t.desistida_em is not None and t.desistida_em >= inicio),
        'nivel_medio_vistas_recentes': _media([t.dificuldade for t in vistas_recentes]),
        'taxa_conclusao_recente': (sum(t.concluida_em is not None for t in vistas_recentes) / len(vistas_recentes)
                                   if vistas_recentes else None),
        'nivel_medio_concluidas_recentes': _media([t.dificuldade for t in recentes]),
        'pontuacao_media_recente': _media([t.pontuacao_pct for t in recentes if t.pontuacao_pct is not None]),
    }


def ler(usuario_id, competencia_id, agora=None):
    """As entradas do modelo para a pessoa na competência. `agora` (datetime UTC sem fuso) corta o histórico
    num instante passado; sem ele vale tudo o que está no banco e a janela de 14 dias termina agora."""
    db.session.flush()  # a interação que disparou a estimativa precisa estar no histórico
    parametros = {'usuario_id': usuario_id, 'competencia_id': competencia_id, 'agora': agora}
    pessoa = db.session.execute(CONSULTA_PESSOA, parametros).one()
    linhas = db.session.execute(CONSULTA_TAREFAS, {**parametros, 'eventos_de_vista': EVENTOS_DE_VISTA}).all()
    referencia = agora or datetime.now(timezone.utc).replace(tzinfo=None)
    return calcular([tarefa_em(linha, agora) for linha in linhas], pessoa.nivel_inicial, pessoa.tempo, referencia)
