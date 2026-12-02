# -*- coding: utf-8 -*-
"""Roda o teste completo e grava os resultados em `saida/`.

    python treinar.py                # alguns minutos
    python treinar.py --rapido       # só para conferir que roda

Requer scikit-learn==1.6.1 (a versão dos modelos antigos), pandas e joblib.

Saídas:
  saida/resultado.json            números do teste e o ranking de cada situação
  saida/modelo_tarefas_rf.joblib  o modelo final (Pipeline: codificação + random forest)

IMPORTANTE: não há resultados reais de tarefas ainda. Os "resultados" aqui são simulados por
uma regra (ver `nucleo.py`). O teste mostra se o random forest aprende e aplica a regra, e
quantos exemplos ele precisa; NÃO mostra se a regra é pedagogicamente boa.
"""
import argparse
import json
import time
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

import nucleo as n

AQUI = Path(__file__).parent
NOME = {False: "so_cru", True: "com_diferencas"}


def media_dp(valores):
    v = np.asarray(valores, dtype=float)
    return float(v.mean()), float(v.std())


def treinar(tarefas, tamanho, com_dif, semente, deslocamento=0):
    rng = np.random.default_rng(semente)
    d = n.simular(tarefas, tamanho, rng, deslocamento)
    return n.ajustar(d, com_dif, seed=semente, vocab=n.vocabulario(tarefas))


def curva(tarefas, tab, tamanhos, sementes):
    """Quantos exemplos o modelo precisa. Compara com e sem as colunas de diferença."""
    saida = []
    for com_dif in (False, True):
        for tamanho in tamanhos:
            rs, folhas = [], []
            for s in range(sementes):
                m, msl = treinar(tarefas, tamanho, com_dif, s)
                rs.append(n.resumo(n.avaliar(tab, n.nota(m, tab, com_dif))))
                folhas.append(msl)
            a, a_dp = media_dp([r["acerto"] for r in rs])
            p, p_dp = media_dp([r["perda"] for r in rs])
            sem, _ = media_dp([r["acerto_sem_tarefa_exata"] for r in rs])
            saida.append({
                "variante": NOME[com_dif], "n": tamanho, "acerto": a, "acerto_dp": a_dp,
                "perda": p, "perda_dp": p_dp, "acerto_sem_tarefa_exata": sem,
                "acerto_ao_acaso": rs[0]["acerto_ao_acaso"], "perda_ao_acaso": rs[0]["perda_ao_acaso"],
                "folha_escolhida": Counter(folhas).most_common(1)[0][0],
            })
            print(f"  {NOME[com_dif]:<15} n={tamanho:<6} acerto {a:.1%} ±{a_dp:.1%}  perda {p:.4f}"
                  f"  folha={saida[-1]['folha_escolhida']}")
    return saida


def tarefas_novas(tarefas, tab, tamanho, repeticoes):
    """Tira 30% das tarefas do treino e vê se o modelo ordena bem as que nunca viu."""
    saida = {}
    for com_dif in (False, True):
        rng = np.random.default_rng(123)
        rs, corr = [], []
        for rep in range(repeticoes):
            fora = set(rng.choice(tarefas.id_tarefa, size=len(tarefas) * 3 // 10, replace=False))
            treino = n.simular(tarefas[~tarefas.id_tarefa.isin(fora)], tamanho, rng)
            m, _ = n.ajustar(treino, com_dif, seed=rep, vocab=n.vocabulario(tarefas))
            t = tab[tab.id_tarefa.isin(fora)]
            t = t[t.groupby("situacao")["id_tarefa"].transform("size") >= 2].reset_index(drop=True)
            notas = n.nota(m, t, com_dif)
            rs.append(n.resumo(n.avaliar(t, notas)))
            corr.append(pd.Series(notas).corr(t["p_verdadeira"], method="spearman"))
        saida[NOME[com_dif]] = {
            "acerto": media_dp([r["acerto"] for r in rs])[0],
            "acerto_ao_acaso": media_dp([r["acerto_ao_acaso"] for r in rs])[0],
            "perda": media_dp([r["perda"] for r in rs])[0],
            "perda_ao_acaso": media_dp([r["perda_ao_acaso"] for r in rs])[0],
            "spearman": media_dp(corr)[0],
        }
        x = saida[NOME[com_dif]]
        print(f"  {NOME[com_dif]:<15} acerto {x['acerto']:.1%} (acaso {x['acerto_ao_acaso']:.1%})"
              f"  perda {x['perda']:.4f} (acaso {x['perda_ao_acaso']:.4f})  spearman {x['spearman']:.2f}")
    return saida


def realidade_diferente(tarefas, tamanhos, sementes, deslocamento=-1):
    """E se as pessoas, na prática, se dessem melhor com a tarefa do nível abaixo?

    A regra fixa (nível L) continua escolhendo o nível L. O random forest aprende com o que
    de fato acontece. Este é o caso em que ele pode ganhar de uma regra escrita à mão.
    """
    tab_real = n.todos_os_pares(tarefas, deslocamento)
    tab_regra = n.todos_os_pares(tarefas, 0)
    regra = n.resumo(n.avaliar(tab_real, tab_regra["p_verdadeira"].values))
    saida = {"deslocamento": deslocamento, "regra_fixa": regra, "random_forest": []}
    print(f"  regra fixa (nível L) contra essa realidade: acerto {regra['acerto']:.1%}  perda {regra['perda']:.4f}")
    for tamanho in tamanhos:
        rs = []
        for s in range(sementes):
            m, _ = treinar(tarefas, tamanho, True, s, deslocamento)
            rs.append(n.resumo(n.avaliar(tab_real, n.nota(m, tab_real, True))))
        a, a_dp = media_dp([r["acerto"] for r in rs])
        p, _ = media_dp([r["perda"] for r in rs])
        saida["random_forest"].append({"n": tamanho, "acerto": a, "acerto_dp": a_dp, "perda": p})
        print(f"  random forest n={tamanho:<6} acerto {a:.1%} ±{a_dp:.1%}  perda {p:.4f}")
    return saida


def importancias(modelo):
    nomes = modelo.named_steps["pre"].get_feature_names_out()
    imp = modelo.named_steps["rf"].feature_importances_
    soma = {}
    for nome, v in zip(nomes, imp):
        base = nome.split("__", 1)[1]
        for cat in n.CATEGORICAS:
            if base.startswith(cat + "_"):
                base = cat
        soma[base] = soma.get(base, 0.0) + float(v)
    return dict(sorted(soma.items(), key=lambda kv: -kv[1]))


def situacoes(tab, notas):
    d = tab.assign(p_rf=notas)
    saida = []
    for (nv, tp, hab), g in d.groupby(["nivel_usuario", "tempo_usuario", "cod_habilidade"], sort=True):
        g = g.sort_values("p_rf", ascending=False)
        tem_exata = bool(((g.nivel_tarefa == nv) & (g.tempo_tarefa == tp)).any())
        saida.append({
            "nivel": int(nv), "tempo": int(tp), "hab": hab, "tem_exata": tem_exata,
            "ranking": [
                {"id": r.id_tarefa, "p_rf": round(float(r.p_rf), 4), "p_ver": round(float(r.p_verdadeira), 4)}
                for r in g.itertuples()
            ],
            "melhor_real": g.sort_values("p_verdadeira", ascending=False).iloc[0]["id_tarefa"],
        })
    return saida


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tarefas", default=AQUI / "dados" / "tarefas_criatividade.csv")
    ap.add_argument("--saida", default=AQUI / "saida")
    ap.add_argument("--rapido", action="store_true")
    a = ap.parse_args()
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)

    sementes = 2 if a.rapido else 5
    tamanhos = [100, 1000, 10000] if a.rapido else [100, 300, 1000, 3000, 10000, 30000]
    repet = 3 if a.rapido else 20
    t0 = time.time()

    tarefas = n.carregar_tarefas(a.tarefas)
    tab = n.todos_os_pares(tarefas)
    sem_exata = int((~tab.groupby("situacao").apply(
        lambda g: bool(((g.nivel_tarefa == g.nivel_usuario) & (g.tempo_tarefa == g.tempo_usuario)).any()),
        include_groups=False)).sum())
    print(f"{len(tarefas)} tarefas | {tab.situacao.nunique()} situações (nível x tempo x sub-trilha) | "
          f"sem tarefa exata em {sem_exata}")

    print("\n1) Curva de aprendizado: quantos exemplos o modelo precisa (avalia nas 72 situações)")
    cur = curva(tarefas, tab, tamanhos, sementes)

    print("\n2) Tarefas que o modelo nunca viu (30% fora do treino, 3000 exemplos)")
    novas = tarefas_novas(tarefas, tab, 3000, repet)

    print("\n3) E se a realidade difere da regra? (pessoas se dão melhor com o nível abaixo)")
    real = realidade_diferente(tarefas, [300, 1000, 3000, 10000], sementes)

    print("\n4) Modelo final (10000 exemplos, com diferenças)")
    final, msl = treinar(tarefas, 10000, True, 0)
    notas = n.nota(final, tab, True)
    r = n.avaliar(tab, notas)
    res_final = n.resumo(r)
    imp = importancias(final)
    print("  ", {k: round(v, 3) if isinstance(v, float) else v for k, v in res_final.items()}, f"folha={msl}")
    print("   importâncias:", {k: round(v, 3) for k, v in imp.items()})
    for s, linha in r[~r.acerto].iterrows():
        print(f"   escolheu diferente do melhor em {s}: perda {linha.perda:.3f} (tinha tarefa exata: {linha.exata})")

    # o oob_decision_function_ guarda uma linha por exemplo de treino: não precisa ir no arquivo
    final.named_steps["rf"].oob_decision_function_ = None
    joblib.dump(final, saida / "modelo_tarefas_rf.joblib", compress=3)
    resultado = {
        "sklearn": sklearn.__version__,
        "regra": {
            "peso_nivel": n.PESO_NIVEL.tolist(), "peso_tempo_nao_cabe": n.PESO_TEMPO_NAO_CABE,
            "peso_tempo_mais_curta": n.PESO_TEMPO_MAIS_CURTA.tolist(), "p_min": n.P_MIN, "p_amplitude": n.P_AMPLITUDE,
        },
        "tarefas": [
            {"id": t.id_tarefa, "hab": t.cod_habilidade, "titulo": t.titulo, "tipo": t.tipo_tarefa,
             "nivel": int(t.nivel_tarefa), "tempo": int(t.tempo_tarefa)}
            for t in tarefas.itertuples()
        ],
        "habilidades": {h: g.habilidade.iloc[0] for h, g in tarefas.groupby("cod_habilidade")},
        "curva": cur, "tarefas_novas": novas, "realidade_diferente": real,
        "final": {"n": 10000, "folha": msl, "resumo": res_final, "importancias": imp},
        "situacoes": situacoes(tab, notas),
    }
    (saida / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    tam = (saida / "modelo_tarefas_rf.joblib").stat().st_size / 1e6
    print(f"\nGravado em {saida} (modelo {tam:.1f} MB). Levou {time.time() - t0:.0f} s.")


if __name__ == "__main__":
    main()
