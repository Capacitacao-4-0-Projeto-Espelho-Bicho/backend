"""O nível em uso de cada pessoa em cada competência e as sugestões de mudá-lo.

O modelo (random forest nivel_rf_v1, ver nivel_modelo.py) dá a chance de a pessoa estar pelo menos em cada
nível; o nível do modelo é o mais difícil com chance de 70% ou mais. As entradas são o nivelamento, o tempo do
perfil e o que ela fez com as tarefas (nivel_entradas.py). O modelo é recalculado a cada interação.

O nível em uso só muda por escolha da pessoa (decisão de 09/12/2026):
  * o nivelamento concluído define o nível em uso;
  * quando o nível do modelo é outro, a pessoa recebe a sugestão de mudar (sugestao_mudanca), com o motivo
    (nivel_motivo.py), e aceita ou continua no nível. A sugestão só aparece depois de
    DECISOES_ENTRE_SUGESTOES tarefas concluídas, recusadas ou puladas desde que o nível foi definido (pelo
    nivelamento ou por uma resposta), para não perguntar de novo logo depois de uma resposta;
  * ausência nunca baixa o nível. Quem volta depois de DIAS_PARA_SUGERIR_VOLTA dias sem nada na competência
    recebe a sugestão de recomeçar um nível abaixo (sugestao_retorno). Enquanto ela espera resposta, não há
    sugestão do modelo.
O nível em uso fica em estimativa_nivel.nivel_vigente, na linha mais recente; um nivelamento concluído depois
dela vale no lugar. Sem linha nem nivelamento, vale o nível do modelo.

Cada estimativa feita por uma interação fica em estimativa_nivel (também é o registro para treinar com
dados reais), e cada resposta a uma sugestão também. Abrir as tarefas só grava quando algo mudou; decisões
gravam sempre.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import sqlalchemy as sa

from app.extensions import db
from app.models import EstimativaNivel, Nivel
from app.services import nivel_entradas, nivel_motivo
from app.services.nivel_modelo import ModeloNivel

ARQUIVO_MODELO = Path(__file__).resolve().parent.parent / 'data' / 'nivel' / 'modelo_nivel_v1.json'
DIAS_PARA_SUGERIR_VOLTA = 14
DECISOES_ENTRE_SUGESTOES = 3
GATILHOS_QUE_SEMPRE_GRAVAM = ('inicio', 'conclusao', 'recusa', 'pulo')
GATILHOS_DE_RESPOSTA = ('retorno', 'mudanca')  # linhas que gravam uma resposta da pessoa a uma sugestão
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

# Tarefas concluídas, recusadas ou puladas depois de `desde` (sem `desde`, todas).
CONSULTA_DECISOES = sa.text("""
    SELECT count(*) FROM capacitacao.recomendacao
    WHERE usuario_id = :usuario_id AND competencia_id = :competencia_id AND rodada IS NOT NULL
      AND status IN ('concluida', 'recusada', 'pulada')
      AND (CAST(:desde AS timestamp) IS NULL OR data_decisao > :desde)
      AND (CAST(:agora AS timestamp) IS NULL OR data_decisao <= :agora)
""")

# O último nivelamento concluído (o mesmo de nivel_entradas.CONSULTA_PESSOA), com a data.
CONSULTA_NIVELAMENTO = sa.text("""
    SELECT nivel_id, data_conclusao FROM capacitacao.avaliacao_usuario
    WHERE usuario_id = :usuario_id AND competencia_id = :competencia_id
      AND tipo = 'nivelamento' AND status = 'concluida' AND nivel_id IS NOT NULL
      AND (CAST(:agora AS timestamp) IS NULL OR data_conclusao <= :agora)
    ORDER BY data_conclusao DESC NULLS LAST, id DESC LIMIT 1
""")


@lru_cache(maxsize=1)
def modelo():
    return ModeloNivel.carregar(ARQUIVO_MODELO)


def agora_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass
class Estimativa:
    nivel: int  # o nível em uso
    origem: str  # 'modelo' (o nível em uso é o do modelo) ou 'mantido' (é outro: ver resumo)
    nivel_modelo: int
    chances: list  # P(nível >= 1..4), calibrada
    entradas: dict
    sugestao_retorno: 'int | None'  # nível sugerido depois de uma ausência, ainda sem resposta
    sugestao_mudanca: 'int | None' = None  # o nível do modelo, sugerido à pessoa e ainda sem resposta
    motivo: 'str | None' = None  # por que sugerir sugestao_mudanca (nivel_motivo.py)

    def chance(self, nivel):
        return self.chances[nivel - 1]


def _ultima(usuario_id, competencia_id, agora=None, *condicoes):
    consulta = db.select(EstimativaNivel).where(
        EstimativaNivel.usuario_id == usuario_id, EstimativaNivel.competencia_id == competencia_id, *condicoes)
    if agora is not None:
        consulta = consulta.where(EstimativaNivel.criado_em <= agora)
    return db.session.scalar(consulta.order_by(EstimativaNivel.criado_em.desc(), EstimativaNivel.id.desc()).limit(1))


def _conclusoes_desde(usuario_id, competencia_id, desde, agora=None):
    return db.session.scalar(CONSULTA_CONCLUSOES, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'desde': desde, 'agora': agora})


def _decisoes_desde(usuario_id, competencia_id, desde, agora=None):
    return db.session.scalar(CONSULTA_DECISOES, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'desde': desde, 'agora': agora})


def nivel_definido(usuario_id, competencia_id, agora=None):
    """(nível em uso antes do modelo desta chamada, quando a pessoa o definiu). O nível é o da linha mais
    recente de estimativa_nivel, ou o do nivelamento se ele é mais novo que ela: concluído depois dela, ou
    com outro nível que o nivelamento gravado nela (vale também para nivelamento sem data). A data é a do
    nivelamento ou da última resposta a uma sugestão, a mais recente. Sem linha nem nivelamento, o nível é
    None (vale o do modelo); sem nivelamento nem resposta, a data é None."""
    nivelamento = db.session.execute(CONSULTA_NIVELAMENTO, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'agora': agora}).first()
    nivelado_em = nivelamento.data_conclusao if nivelamento else None
    resposta = _ultima(usuario_id, competencia_id, agora, EstimativaNivel.gatilho.in_(GATILHOS_DE_RESPOSTA))
    desde = max((d for d in (nivelado_em, resposta.criado_em if resposta else None) if d), default=None)
    ultima = _ultima(usuario_id, competencia_id, agora)
    if nivelamento and (ultima is None or nivelamento.nivel_id != ultima.nivel_nivelamento
                        or (nivelado_em is not None and nivelado_em > ultima.criado_em)):
        return nivelamento.nivel_id, desde
    return (ultima.nivel_vigente if ultima else None), desde


def referencia(usuario_id, competencia_id, entradas, agora=None):
    """As entradas da última estimativa em que o modelo dava o nível em uso; sem ela, as de quem não tem
    histórico. É com elas que nivel_motivo compara as de agora."""
    linha = _ultima(usuario_id, competencia_id, agora, EstimativaNivel.nivel_modelo == EstimativaNivel.nivel_vigente)
    return linha.entradas if linha else nivel_motivo.sem_historico(entradas)


def inicio_da_volta(usuario_id, competencia_id, agora=None):
    """Quando a pessoa voltou depois de DIAS_PARA_SUGERIR_VOLTA dias sem nada na competência; None se não voltou.
    Se o último sinal já tem esse tempo, ela está voltando agora."""
    janela = timedelta(days=DIAS_PARA_SUGERIR_VOLTA)
    linha = db.session.execute(CONSULTA_ATIVIDADE, {
        'usuario_id': usuario_id, 'competencia_id': competencia_id, 'agora': agora, 'janela': janela}).one()
    momento = agora or agora_utc()
    if linha.ultima is None:
        return None  # primeiro acesso não é volta
    if momento - linha.ultima >= janela:
        return momento
    return linha.volta


def sugestao_pendente(usuario_id, competencia_id, nivel, agora=None):
    """O nível a sugerir (um abaixo do atual) se a pessoa voltou de uma ausência e ainda não respondeu nem
    concluiu tarefa desde a volta."""
    if nivel <= 1:
        return None
    volta = inicio_da_volta(usuario_id, competencia_id, agora)
    if volta is None:
        return None
    resposta = _ultima(usuario_id, competencia_id, agora, EstimativaNivel.gatilho == 'retorno')
    if resposta is not None and resposta.criado_em >= volta - TOLERANCIA_RELOGIO:
        return None
    if _conclusoes_desde(usuario_id, competencia_id, volta - TOLERANCIA_RELOGIO, agora):
        return None
    return nivel - 1


def estimar(usuario_id, competencia_id, agora=None):
    """O nível em uso agora e as sugestões pendentes, sem gravar nada."""
    entradas = nivel_entradas.ler(usuario_id, competencia_id, agora)
    nivel_modelo, chances = modelo().estimar(entradas)
    definido, desde = nivel_definido(usuario_id, competencia_id, agora)
    nivel = definido or nivel_modelo
    retorno = sugestao_pendente(usuario_id, competencia_id, nivel, agora)
    mudanca = motivo = None
    if (nivel_modelo != nivel and retorno is None
            and _decisoes_desde(usuario_id, competencia_id, desde, agora) >= DECISOES_ENTRE_SUGESTOES):
        mudanca = nivel_modelo
        motivo = nivel_motivo.motivo(modelo(), entradas, referencia(usuario_id, competencia_id, entradas, agora),
                                     nivel, nivel_modelo)
    return Estimativa(nivel=nivel, origem='modelo' if nivel == nivel_modelo else 'mantido',
                      nivel_modelo=nivel_modelo, chances=chances, entradas=entradas,
                      sugestao_retorno=retorno, sugestao_mudanca=mudanca, motivo=motivo)


def _linha(usuario_id, competencia_id, gatilho, origem, nivel_vigente, estimativa, anterior, motivo=None):
    return EstimativaNivel(
        usuario_id=usuario_id, competencia_id=competencia_id, criado_em=agora_utc(), gatilho=gatilho, origem=origem,
        nivel_nivelamento=estimativa.entradas['nivel_inicial'], nivel_modelo=estimativa.nivel_modelo,
        nivel_vigente=nivel_vigente, nivel_anterior=anterior.nivel_vigente if anterior else None,
        chance_pelo_menos=[round(c, CASAS) for c in estimativa.chances], entradas=estimativa.entradas,
        modelo_versao=modelo().versao, motivo=motivo,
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


def _responder(usuario_id, competencia_id, gatilho, origem, nivel, estimativa, motivo=None):
    linha = _linha(usuario_id, competencia_id, gatilho, origem, nivel, estimativa,
                   _ultima(usuario_id, competencia_id), motivo)
    db.session.add(linha)
    db.session.flush()
    return linha


def responder_volta(usuario_id, competencia_id, aceitar, estimativa):
    """Grava a resposta à sugestão de volta. Quem chama confere que há sugestão."""
    return _responder(usuario_id, competencia_id, 'retorno', 'retorno_aceito' if aceitar else 'retorno_recusado',
                      estimativa.sugestao_retorno if aceitar else estimativa.nivel, estimativa)


def responder_mudanca(usuario_id, competencia_id, aceitar, estimativa):
    """Grava a resposta à sugestão do modelo, com o motivo que a pessoa viu. Quem chama confere que há
    sugestão."""
    return _responder(usuario_id, competencia_id, 'mudanca', 'mudanca_aceita' if aceitar else 'mudanca_recusada',
                      estimativa.sugestao_mudanca if aceitar else estimativa.nivel, estimativa, estimativa.motivo)


def nome_do_nivel(nivel):
    registro = db.session.get(Nivel, nivel)  # o id dos níveis é a ordem, de 1 a 4
    return registro.nome if registro else None


def _nivel(nivel):
    return {'id': nivel, 'nome': nome_do_nivel(nivel)}


def resumo(estimativa, nivel_forcado=None):
    """O nível para a API: {nivel_atual: {id, nome, origem, chance_pelo_menos}, sugestao_retorno,
    sugestao_mudanca}. Com o nível de teste, não há sugestões."""
    nivel = nivel_forcado or estimativa.nivel
    retorno = None if nivel_forcado else estimativa.sugestao_retorno
    mudanca = None if nivel_forcado else estimativa.sugestao_mudanca
    return {
        'nivel_atual': {
            **_nivel(nivel), 'origem': 'teste' if nivel_forcado else estimativa.origem,
            'chance_pelo_menos': [round(c, CASAS) for c in estimativa.chances],
        },
        'sugestao_retorno': {'nivel': _nivel(retorno)} if retorno else None,
        'sugestao_mudanca': {
            'nivel': _nivel(mudanca), 'direcao': 'descer' if mudanca < nivel else 'subir',
            'motivo': estimativa.motivo,
        } if mudanca else None,
    }
