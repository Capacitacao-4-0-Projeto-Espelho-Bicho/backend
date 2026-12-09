"""O nível em uso de cada pessoa em cada competência, recalculado a cada interação.

O modelo (random forest nivel_rf_v1, ver nivel_modelo.py) dá a chance de a pessoa estar pelo menos em cada
nível; o nível dela é o mais difícil com chance de 70% ou mais. As entradas são o nivelamento, o tempo do
perfil e o que ela fez com as tarefas (nivel_entradas.py). O nivelamento continua guardado e é uma das
entradas: sem histórico, o modelo devolve o próprio nivelamento.

Ausência nunca baixa o nível sozinha (decisão de 09/12/2026). Quem volta depois de DIAS_PARA_SUGERIR_VOLTA
dias sem nada na competência recebe a sugestão de recomeçar um nível abaixo. Se aceitar, esse nível vale até
CONCLUSOES_COM_VOLTA tarefas concluídas, a não ser que o modelo dê um nível ainda mais baixo.

Cada estimativa feita por uma interação fica em estimativa_nivel (também é o registro para treinar com
dados reais). Abrir as tarefas só grava quando algo mudou; decisões gravam sempre.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import sqlalchemy as sa

from app.extensions import db
from app.models import EstimativaNivel, Nivel
from app.services import nivel_entradas
from app.services.nivel_modelo import ModeloNivel

ARQUIVO_MODELO = Path(__file__).resolve().parent.parent / 'data' / 'nivel' / 'modelo_nivel_v1.json'
DIAS_PARA_SUGERIR_VOLTA = 14
CONCLUSOES_COM_VOLTA = 3
GATILHOS_QUE_SEMPRE_GRAVAM = ('inicio', 'conclusao', 'recusa', 'pulo')
CASAS = 4  # das chances gravadas
# Parte dos carimbos vem do relógio do banco e parte do relógio do app: uma resposta ou conclusão gravada
# logo depois da volta pode aparecer alguns segundos antes dela.
TOLERANCIA_RELOGIO = timedelta(minutes=10)

# Tudo o que mostra que a pessoa esteve na competência. O dado mais antigo e o mais recente bastam para
# achar a última volta: um carimbo que vem DIAS_PARA_SUGERIR_VOLTA dias ou mais depois do anterior.
CONSULTA_ATIVIDADE = sa.text("""
    WITH atividade AS (
        SELECT LEAST(ocorrido_em, recebido_em) AT TIME ZONE 'UTC' AS em
        FROM engajamento.evento_usuario WHERE usuario_id = :usuario_id AND competencia_id = :competencia_id
        UNION ALL
        SELECT unnest(ARRAY[data_gerada, data_inicio,
                            CASE WHEN status <> 'cancelada' THEN data_decisao END])
        FROM capacitacao.recomendacao
        WHERE usuario_id = :usuario_id AND competencia_id = :competencia_id AND rodada IS NOT NULL
        UNION ALL
        SELECT unnest(ARRAY[data_inicio, data_conclusao])
        FROM capacitacao.avaliacao_usuario WHERE usuario_id = :usuario_id AND competencia_id = :competencia_id
    ), ordenada AS (
        SELECT em, em - lag(em) OVER (ORDER BY em) AS intervalo
        FROM atividade
        WHERE em IS NOT NULL AND (CAST(:agora AS timestamp) IS NULL OR em <= :agora)
    )
    SELECT max(em) AS ultima, max(em) FILTER (WHERE intervalo >= :janela) AS volta FROM ordenada
""")

CONSULTA_CONCLUSOES = sa.text("""
    SELECT count(*) FROM capacitacao.execucao e
    JOIN capacitacao.recomendacao r ON r.id = e.recomendacao_id
    WHERE r.usuario_id = :usuario_id AND r.competencia_id = :competencia_id AND r.rodada IS NOT NULL
      AND e.status = 'concluida' AND e.data_conclusao >= :desde
      AND (CAST(:agora AS timestamp) IS NULL OR e.data_conclusao <= :agora)
""")


@lru_cache(maxsize=1)
def modelo():
    return ModeloNivel.carregar(ARQUIVO_MODELO)


def agora_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass
class Estimativa:
    nivel: int  # o nível em uso
    origem: str  # 'modelo' ou 'retorno' (a volta aceita ainda vale e está abaixo do modelo)
    nivel_modelo: int
    chances: list  # P(nível >= 1..4), calibrada
    entradas: dict
    sugestao_retorno: 'int | None'  # nível sugerido depois de uma ausência, ainda sem resposta

    def chance(self, nivel):
        return self.chances[nivel - 1]


def _ultima(usuario_id, competencia_id, agora=None, **filtros):
    consulta = db.select(EstimativaNivel).where(
        EstimativaNivel.usuario_id == usuario_id, EstimativaNivel.competencia_id == competencia_id,
        *(getattr(EstimativaNivel, campo) == valor for campo, valor in filtros.items()),
    )
    if agora is not None:
        consulta = consulta.where(EstimativaNivel.criado_em <= agora)
    return db.session.scalar(consulta.order_by(EstimativaNivel.criado_em.desc(), EstimativaNivel.id.desc()).limit(1))


def _conclusoes_desde(usuario_id, competencia_id, desde, agora=None):
    return db.session.scalar(CONSULTA_CONCLUSOES, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'desde': desde, 'agora': agora})


def nivel_da_volta(usuario_id, competencia_id, agora=None):
    """O nível da volta aceita, enquanto valer (menos de CONCLUSOES_COM_VOLTA tarefas concluídas desde então)."""
    aceita = _ultima(usuario_id, competencia_id, agora, origem='retorno_aceito')
    if aceita is None or _conclusoes_desde(usuario_id, competencia_id, aceita.criado_em, agora) >= CONCLUSOES_COM_VOLTA:
        return None
    return aceita.nivel_vigente


def inicio_da_volta(usuario_id, competencia_id, agora=None):
    """Quando a pessoa voltou depois de DIAS_PARA_SUGERIR_VOLTA dias sem nada na competência; None se não voltou.
    Se o último sinal já tem esse tempo, ela está voltando agora."""
    janela = timedelta(days=DIAS_PARA_SUGERIR_VOLTA)
    linha = db.session.execute(CONSULTA_ATIVIDADE, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'agora': agora, 'janela': janela}).one()
    referencia = agora or agora_utc()
    if linha.ultima is None:
        return None  # primeiro acesso não é volta
    if referencia - linha.ultima >= janela:
        return referencia
    return linha.volta


def sugestao_pendente(usuario_id, competencia_id, nivel, agora=None):
    """O nível a sugerir (um abaixo do atual) se a pessoa voltou de uma ausência e ainda não respondeu nem
    concluiu tarefa desde a volta."""
    if nivel <= 1:
        return None
    volta = inicio_da_volta(usuario_id, competencia_id, agora)
    if volta is None:
        return None
    resposta = _ultima(usuario_id, competencia_id, agora, gatilho='retorno')
    if resposta is not None and resposta.criado_em >= volta - TOLERANCIA_RELOGIO:
        return None
    if _conclusoes_desde(usuario_id, competencia_id, volta - TOLERANCIA_RELOGIO, agora):
        return None
    return nivel - 1


def estimar(usuario_id, competencia_id, agora=None):
    """O nível em uso agora, sem gravar nada."""
    entradas = nivel_entradas.ler(usuario_id, competencia_id, agora)
    nivel_modelo, chances = modelo().estimar(entradas)
    volta = nivel_da_volta(usuario_id, competencia_id, agora)
    nivel, origem = (volta, 'retorno') if volta is not None and volta < nivel_modelo else (nivel_modelo, 'modelo')
    return Estimativa(nivel=nivel, origem=origem, nivel_modelo=nivel_modelo, chances=chances, entradas=entradas,
                      sugestao_retorno=sugestao_pendente(usuario_id, competencia_id, nivel, agora))


def _linha(usuario_id, competencia_id, gatilho, origem, nivel_vigente, estimativa, anterior):
    return EstimativaNivel(
        usuario_id=usuario_id, competencia_id=competencia_id, criado_em=agora_utc(), gatilho=gatilho, origem=origem,
        nivel_nivelamento=estimativa.entradas['nivel_inicial'], nivel_modelo=estimativa.nivel_modelo,
        nivel_vigente=nivel_vigente, nivel_anterior=anterior.nivel_vigente if anterior else None,
        chance_pelo_menos=[round(c, CASAS) for c in estimativa.chances], entradas=estimativa.entradas,
        modelo_versao=modelo().versao,
    )


def registrar(usuario_id, competencia_id, gatilho, estimativa):
    """Grava a estimativa feita depois de uma interação. Abrir, refazer e desfazer só gravam se o nível ou as
    chances mudaram desde a última linha."""
    anterior = _ultima(usuario_id, competencia_id)
    chances = [round(c, CASAS) for c in estimativa.chances]
    if (gatilho not in GATILHOS_QUE_SEMPRE_GRAVAM and anterior is not None
            and anterior.nivel_vigente == estimativa.nivel and anterior.chance_pelo_menos == chances):
        return None
    linha = _linha(usuario_id, competencia_id, gatilho, 'modelo', estimativa.nivel, estimativa, anterior)
    db.session.add(linha)
    db.session.flush()
    return linha


def responder_volta(usuario_id, competencia_id, aceitar, estimativa):
    """Grava a resposta à sugestão pendente. Quem chama confere que há sugestão."""
    nivel = estimativa.sugestao_retorno if aceitar else estimativa.nivel
    linha = _linha(usuario_id, competencia_id, 'retorno', 'retorno_aceito' if aceitar else 'retorno_recusado',
                   nivel, estimativa, _ultima(usuario_id, competencia_id))
    db.session.add(linha)
    db.session.flush()
    return linha


def nome_do_nivel(nivel):
    registro = db.session.get(Nivel, nivel)  # o id dos níveis é a ordem, de 1 a 4
    return registro.nome if registro else None


def resumo(estimativa, nivel_forcado=None):
    """O nível para a API: {nivel_atual: {id, nome, origem, chance_pelo_menos}, sugestao_retorno}."""
    nivel = nivel_forcado or estimativa.nivel
    sugestao = None if nivel_forcado else estimativa.sugestao_retorno
    return {
        'nivel_atual': {
            'id': nivel, 'nome': nome_do_nivel(nivel), 'origem': 'teste' if nivel_forcado else estimativa.origem,
            'chance_pelo_menos': [round(c, CASAS) for c in estimativa.chances],
        },
        'sugestao_retorno': {'nivel': {'id': sugestao, 'nome': nome_do_nivel(sugestao)}} if sugestao else None,
    }
