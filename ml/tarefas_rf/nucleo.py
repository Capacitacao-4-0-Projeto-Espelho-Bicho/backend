# -*- coding: utf-8 -*-
"""Peças do teste "um random forest escolhe a tarefa certa da sub-trilha?".

Usado por `treinar.py`. Pensado para ser copiado para o back-end depois:
`carregar_tarefas`, `criar_modelo` e `ranquear` não dependem do resto.

Decisões (usuário, 01/12/2026):
- a tarefa recomendada tem o nível da pessoa (nível L);
- só o TEMPO entra na personalização (ambiente, recursos e interlocutores ficam de fora).
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

# Faixas de tempo do arquivo de tarefas (as mesmas do modelo antigo, não as do cadastro do app).
TEMPO_ORDEM = {"5 a 15 min": 1, "15 a 30 min": 2, "30 a 60 min": 3}
TEMPO_VALOR = {1: "ate_15_min", 2: "15_a_30_min", 3: "30_a_60_min"}

NUMERICAS_CRU = ["nivel_usuario", "tempo_usuario", "nivel_tarefa", "tempo_tarefa"]
NUMERICAS_DIF = NUMERICAS_CRU + ["dif_nivel", "dif_tempo"]
CATEGORICAS = ["cod_habilidade", "tipo_tarefa"]

# ---------------------------------------------------------------------------
# A regra que gera os resultados simulados. SÃO SUPOSIÇÕES, não dados:
# ajuste aqui para testar outras políticas.
# ---------------------------------------------------------------------------
# Nível: o alvo é o nível da pessoa. Peso pela distância de nível.
PESO_NIVEL = np.array([1.0, 0.35, 0.10, 0.03])
# Tempo: tarefa mais longa que o tempo da pessoa não cabe (limite duro);
# mais curta cabe, mas serve pior quanto mais curta.
PESO_TEMPO_NAO_CABE = 0.05
PESO_TEMPO_MAIS_CURTA = np.array([1.0, 0.6, 0.4])  # índice = quantas faixas abaixo
# Mesmo no encaixe perfeito a pessoa nem sempre conclui (e no pior encaixe às vezes conclui).
P_MIN, P_AMPLITUDE = 0.05, 0.90


def aderencia(nivel_u, tempo_u, nivel_t, tempo_t, deslocamento=0):
    """Quão bem a tarefa serve à pessoa, de 0 a 1 (1 = nível e tempo certos).

    `deslocamento` só existe para o cenário "a realidade difere da regra": com -1, a tarefa
    que mais serve é a do nível abaixo do da pessoa. A regra combinada (nível L) é 0.
    """
    alvo = np.clip(np.asarray(nivel_u) + deslocamento, 1, 4)
    s_nivel = PESO_NIVEL[np.abs(np.asarray(nivel_t) - alvo)]
    d = np.asarray(tempo_t) - np.asarray(tempo_u)
    s_tempo = np.where(d > 0, PESO_TEMPO_NAO_CABE, PESO_TEMPO_MAIS_CURTA[np.clip(-d, 0, 2)])
    return s_nivel * s_tempo


def prob_concluir(nivel_u, tempo_u, nivel_t, tempo_t, deslocamento=0):
    """Chance de a pessoa concluir a tarefa e achá-la útil (o que o modelo tenta prever)."""
    return P_MIN + P_AMPLITUDE * aderencia(nivel_u, tempo_u, nivel_t, tempo_t, deslocamento)


# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------
def carregar_tarefas(caminho):
    """Uma linha por tarefa (o CSV tem uma linha por questão)."""
    q = pd.read_csv(Path(caminho), sep=";", encoding="utf-8-sig")
    t = (
        q.groupby("id_tarefa", sort=False)
        .agg(
            cod_habilidade=("cod_habilidade", "first"),
            habilidade=("habilidade", "first"),
            titulo=("titulo", "first"),
            tipo_tarefa=("tipo_tarefa", "first"),
            nivel_tarefa=("nivel", "first"),
            tempo_txt=("tempo_disponivel", "first"),
            n_questoes=("num_questao", "count"),
            pontuacao_max=("pontuacao_max_tarefa", "first"),
        )
        .reset_index()
    )
    t["tempo_tarefa"] = t["tempo_txt"].map(TEMPO_ORDEM)
    if t["tempo_tarefa"].isna().any():
        raise ValueError(f"Faixa de tempo desconhecida: {sorted(t.loc[t.tempo_tarefa.isna(), 'tempo_txt'].unique())}")
    return t


def adicionar_dif(df):
    """Diferença entre a tarefa e a pessoa: o que a regra realmente usa."""
    df["dif_nivel"] = df["nivel_tarefa"] - df["nivel_usuario"]
    df["dif_tempo"] = df["tempo_tarefa"] - df["tempo_usuario"]
    return df


def todos_os_pares(tarefas, deslocamento=0):
    """Toda pessoa possível (4 níveis x 3 tempos) com toda tarefa, e a verdade simulada."""
    pessoas = pd.DataFrame(
        [(n, t) for n in range(1, 5) for t in range(1, 4)], columns=["nivel_usuario", "tempo_usuario"]
    )
    tab = pessoas.merge(tarefas, how="cross")
    tab = adicionar_dif(tab)
    # situação = o que o app decide de cada vez: uma pessoa abrindo uma sub-trilha
    tab["situacao"] = (
        tab["nivel_usuario"].astype(str) + "-" + tab["tempo_usuario"].astype(str) + "-" + tab["cod_habilidade"]
    )
    tab["p_verdadeira"] = prob_concluir(
        tab.nivel_usuario, tab.tempo_usuario, tab.nivel_tarefa, tab.tempo_tarefa, deslocamento
    )
    return tab


def simular(tarefas, n, rng, deslocamento=0):
    """n tarefas mostradas ao acaso a pessoas sorteadas; cada uma conclui ou não.

    O sorteio da tarefa é a fase de exploração: enquanto não há modelo bom, mostrar tarefas
    variadas é o que gera dados que ensinam alguma coisa (rotina real: gravar `recomendacao`
    e o resultado em `execucao`/`feedback_atividade`).
    """
    d = tarefas.iloc[rng.integers(0, len(tarefas), n)].reset_index(drop=True)
    d["nivel_usuario"] = rng.integers(1, 5, n)
    d["tempo_usuario"] = rng.integers(1, 4, n)
    d = adicionar_dif(d)
    p = prob_concluir(d.nivel_usuario, d.tempo_usuario, d.nivel_tarefa, d.tempo_tarefa, deslocamento)
    d["concluiu"] = (rng.random(n) < p).astype(int)
    return d


# ---------------------------------------------------------------------------
# Modelo
# ---------------------------------------------------------------------------
def vocabulario(tarefas):
    """Valores válidos das colunas categóricas, tirados do catálogo de tarefas (não da amostra de treino).

    Assim um tipo de tarefa raro que não caiu no treino continua válido, e um valor que não
    existe no catálogo continua dando erro.
    """
    return [sorted(tarefas[c].unique()) for c in CATEGORICAS]


def criar_modelo(com_dif=True, min_samples_leaf=5, n_estimators=200, seed=0, oob=False, vocab="auto"):
    """Pipeline completo: recebe as colunas cruas e já codifica (nada de get_dummies à mão)."""
    numericas = NUMERICAS_DIF if com_dif else NUMERICAS_CRU
    pre = ColumnTransformer(
        [
            ("num", "passthrough", numericas),
            # handle_unknown="error": valor fora da lista dá erro em vez de virar zeros calados
            ("cat", OneHotEncoder(categories=vocab, handle_unknown="error"), CATEGORICAS),
        ]
    )
    rf = RandomForestClassifier(
        n_estimators=n_estimators, min_samples_leaf=min_samples_leaf, random_state=seed, n_jobs=-1,
        oob_score=oob,
    )
    return Pipeline([("pre", pre), ("rf", rf)])


FOLHAS = (1, 5, 20, 50)


def ajustar(dados, com_dif=True, seed=0, folhas=FOLHAS, vocab="auto"):
    """Treina com cada tamanho mínimo de folha e fica com o de menor erro "fora da amostra".

    Usa só os dados de treino (o erro out-of-bag de cada árvore nas linhas que ela não viu),
    como será com dados reais: não existe a "resposta verdadeira" para ajustar contra.
    Devolve (modelo, min_samples_leaf escolhido).
    """
    from sklearn.metrics import log_loss

    X, y = dados[colunas(com_dif)], dados["concluiu"]
    melhor = None
    for msl in folhas:
        m = criar_modelo(com_dif, msl, seed=seed, oob=True, vocab=vocab).fit(X, y)
        proba = np.clip(m.named_steps["rf"].oob_decision_function_[:, 1], 1e-6, 1 - 1e-6)
        erro = log_loss(y, proba)
        if melhor is None or erro < melhor[0]:
            melhor = (erro, msl, m)
    return melhor[2], melhor[1]


def colunas(com_dif=True):
    return (NUMERICAS_DIF if com_dif else NUMERICAS_CRU) + CATEGORICAS


def nota(modelo, df, com_dif=True):
    """Probabilidade prevista de a pessoa concluir/achar útil cada tarefa."""
    return modelo.predict_proba(df[colunas(com_dif)])[:, 1]


def ranquear(modelo, tarefas, nivel, tempo, cod_habilidade, com_dif=True):
    """O que o back-end vai chamar: tarefas da sub-trilha, da mais à menos indicada.

    `nivel` 1-4; `tempo` 1-3 (use TEMPO_ORDEM / TEMPO_VALOR para converter).
    """
    c = tarefas[tarefas["cod_habilidade"] == cod_habilidade].copy()
    if c.empty:
        raise ValueError(f"Sub-trilha desconhecida: {cod_habilidade!r}")
    if nivel not in (1, 2, 3, 4) or tempo not in TEMPO_VALOR:
        raise ValueError(f"Nível (1-4) ou tempo (1-3) inválido: {nivel!r}, {tempo!r}")
    c["nivel_usuario"], c["tempo_usuario"] = nivel, tempo
    c = adicionar_dif(c)
    c["nota"] = nota(modelo, c, com_dif)
    return c.sort_values("nota", ascending=False)[["id_tarefa", "titulo", "nivel_tarefa", "tempo_tarefa", "nota"]]


# ---------------------------------------------------------------------------
# Avaliação
# ---------------------------------------------------------------------------
def avaliar(tab, notas):
    """Para cada situação, o modelo escolhe a tarefa de maior nota. Compara com o melhor possível."""
    d = tab.assign(nota=np.asarray(notas))
    escolha = d.loc[d.groupby("situacao")["nota"].idxmax()].set_index("situacao")
    g = d.groupby("situacao")["p_verdadeira"]
    exata = (
        d.assign(e=(d.nivel_tarefa == d.nivel_usuario) & (d.tempo_tarefa == d.tempo_usuario))
        .groupby("situacao")["e"]
        .any()
    )
    r = pd.DataFrame(
        {"escolhida": escolha["p_verdadeira"], "melhor": g.max(), "media": g.mean(), "exata": exata}
    )
    # chance de acertar escolhendo ao acaso = parcela das candidatas que empatam no melhor
    no_melhor = d["p_verdadeira"] >= d.groupby("situacao")["p_verdadeira"].transform("max") - 1e-9
    r["acaso"] = no_melhor.groupby(d["situacao"]).mean()
    r["acerto"] = r["escolhida"] >= r["melhor"] - 1e-9
    r["perda"] = r["melhor"] - r["escolhida"]
    r["perda_acaso"] = r["melhor"] - r["media"]
    return r


def resumo(r):
    com, sem = r[r.exata], r[~r.exata]
    return {
        "situacoes": int(len(r)),
        "acerto": float(r.acerto.mean()),
        "acerto_ao_acaso": float(r.acaso.mean()),
        "acerto_com_tarefa_exata": float(com.acerto.mean()) if len(com) else None,
        "acerto_sem_tarefa_exata": float(sem.acerto.mean()) if len(sem) else None,
        "perda": float(r.perda.mean()),
        "perda_ao_acaso": float(r.perda_acaso.mean()),
    }
