"""Por que o modelo de nível sugere outro nível: uma frase curta, para a pessoa decidir se muda.

O motivo é a parte do histórico que mais pesou na mudança. Para cada grupo de entradas (desistências,
conclusões, notas, nível das tarefas concluídas e tempo do perfil), as entradas do grupo voltam ao que eram
na referência e o modelo estima de novo. O grupo que mais desfaz a mudança é o motivo. A referência é a
última estimativa em que o modelo dava o nível em uso (nivel_estimado.referencia); sem ela, a mesma pessoa
sem histórico.

Numa descida, a chance olhada é a do nível em uso, que caiu abaixo do limiar; numa subida, a do nível
sugerido, que passou dele. A frase conta o que a pessoa fez, com os valores de agora. Um grupo cuja mudança
não combina com a direção (por exemplo, menos desistências numa descida) não vira motivo: a floresta pode
ter dessas voltas, e a frase ficaria sem sentido. Sem grupo que explique, vale uma frase geral.

O nivelamento não é um grupo: um nivelamento novo define o nível em uso sem sugestão.
"""
from app.services.nivel_entradas import ENTRADAS, RECENTES

GRUPOS = {
    'desistencias': ('desistencias_14d',),
    'conclusoes': ('taxa_conclusao_recente', 'nivel_medio_vistas_recentes', 'vistas_anteriores',
                   'concluidas_anteriores', 'taxa_conclusao_anterior'),
    'notas': ('pontuacao_media_recente', 'pontuacao_media_anterior_pct'),
    'nivel_concluidas': ('nivel_medio_concluidas_recentes', 'ultimo_nivel_concluido'),
    'tempo': ('tempo_disponivel_min',),
}
# Abaixo disso, o grupo mexe pouco na chance: a frase geral diz mais do que um motivo fraco.
EFEITO_MINIMO = 0.02
# Sem referência, uma nota média abaixo disso conta como baixa (descida) e a partir dela como boa (subida).
NOTA_DE_CORTE = 70
TEMPO_DO_PERFIL = {15: 'até 15 minutos', 30: '15 a 45 minutos', 60: 'mais de 45 minutos'}
NUMEROS = {0: 'nenhuma', 1: 'uma', 2: 'duas', 3: 'três', 4: 'quatro', 5: 'cinco'}


def sem_historico(entradas):
    """As entradas da mesma pessoa (nivelamento e tempo) sem nenhuma tarefa no histórico."""
    vazias = {campo: None for campo in ENTRADAS}
    vazias.update(vistas_anteriores=0, concluidas_anteriores=0, desistencias_14d=0,
                  nivel_inicial=entradas.get('nivel_inicial'), tempo_disponivel_min=entradas.get('tempo_disponivel_min'))
    return vazias


def _arredondar(x):
    return int(x + 0.5)


def _tarefas(n):
    return f"{NUMEROS.get(n, n)} {'tarefa' if n == 1 else 'tarefas'}"


def _comparar(atual, base, descer, sem_base):
    """atual < base numa descida, atual > base numa subida; sem base, compara com `sem_base`."""
    referencia = sem_base if base is None else base
    return atual < referencia if descer else atual > referencia


def frase(grupo, descer, atual, base, nivel):
    """A frase do grupo, ou None se a mudança do grupo não combina com a direção."""
    if grupo == 'desistencias':
        n, antes = atual['desistencias_14d'] or 0, base.get('desistencias_14d') or 0
        if descer and n > antes:
            return f'Você recusou ou pulou {_tarefas(n)} nos últimos 14 dias.'
        if not descer and n < antes:
            return ('Você não recusou nem pulou tarefas nos últimos 14 dias.' if n == 0
                    else 'Você recusou ou pulou menos tarefas nos últimos 14 dias.')
    elif grupo == 'conclusoes':
        vistas, taxa = min(atual['vistas_anteriores'] or 0, RECENTES), atual['taxa_conclusao_recente']
        if not vistas or taxa is None:
            return None
        feitas = _arredondar(taxa * vistas)
        if descer and (feitas == vistas or not _comparar(taxa, base.get('taxa_conclusao_recente'), True, 1)):
            return None
        if not descer and (feitas == 0 or not _comparar(taxa, base.get('taxa_conclusao_recente'), False, 0)):
            return None
        if vistas == 1:
            return f"Você {'concluiu' if feitas else 'não concluiu'} a última tarefa que abriu."
        return (f'Das últimas {vistas} tarefas que você abriu, '
                f"{'não concluiu nenhuma' if feitas == 0 else f'concluiu {NUMEROS.get(feitas, feitas)}'}.")
    elif grupo == 'notas':
        nota = atual['pontuacao_media_recente']
        if nota is not None and _comparar(nota, base.get('pontuacao_media_recente'), descer, NOTA_DE_CORTE):
            return f'Sua nota média nas últimas tarefas concluídas foi {_arredondar(nota)}%.'
    elif grupo == 'nivel_concluidas':
        media = atual['nivel_medio_concluidas_recentes']
        if media is None:
            return None
        n = _arredondar(media)
        if not descer and n >= nivel:
            return f'Você tem concluído tarefas de nível {n}.'
        if descer and n < nivel:
            return f'As últimas tarefas que você concluiu foram de nível {n}.'
    elif grupo == 'tempo':
        tempo, antes = atual['tempo_disponivel_min'], base.get('tempo_disponivel_min')
        if antes is not None and tempo != antes and tempo in TEMPO_DO_PERFIL:
            return f'Você mudou o seu tempo disponível para {TEMPO_DO_PERFIL[tempo]}.'
    return None


def frase_geral(sugerido):
    return f'Pelas suas últimas tarefas, o nível {sugerido} parece combinar mais com você agora.'


def motivo(modelo, entradas, referencia, nivel, sugerido):
    """A frase do motivo de sugerir `sugerido` a quem está em `nivel`. `modelo` tem estimar(entradas)."""
    descer = sugerido < nivel
    olhado = (nivel if descer else sugerido) - 1
    chance = modelo.estimar(entradas)[1][olhado]
    candidatos = []
    for grupo, campos in GRUPOS.items():
        if all(entradas.get(c) == referencia.get(c) for c in campos):
            continue
        outra = modelo.estimar({**entradas, **{c: referencia.get(c) for c in campos}})[1][olhado]
        efeito = outra - chance if descer else chance - outra
        texto = frase(grupo, descer, entradas, referencia, nivel) if efeito >= EFEITO_MINIMO else None
        if texto:
            candidatos.append((efeito, texto))
    return max(candidatos)[1] if candidatos else frase_geral(sugerido)
