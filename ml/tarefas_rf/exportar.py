# -*- coding: utf-8 -*-
"""Exporta o que a API usa: as tarefas de Criatividade e o ranking do random forest.

O modelo (saida/modelo_tarefas_rf.joblib) pontua cada par (pessoa, tarefa). Como as entradas
da pessoa são só nível (1-4) e tempo (1-3), há 12 perfis x 60 tarefas = 720 pares: dá para
pontuar todos aqui e a API só consultar o resultado (sem scikit-learn em produção).

    venv/bin/python -I ml/tarefas_rf/exportar.py

Grava em app/data/criatividade/:
  tarefas.json  as 60 tarefas (texto, questões e alternativas COM os pontos: a API nunca os envia)
  ranking.json  "habilidadeId|nivel|tempo" -> [[codigo, nota], ...] da mais à menos indicada

Roda uma conferência no fim: a primeira do ranking tem a mesma nota que `nucleo.ranquear` devolve
para as 72 situações (habilidade x nível x tempo). Qualquer divergência interrompe o script.
Também confere que cada habilidade do CSV tem o nome da habilidade do banco (back-end init.sql).
"""
import hashlib
import json
import sys
from pathlib import Path

import joblib
import pandas as pd
import sklearn

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent.parent
sys.path.insert(0, str(AQUI))
import nucleo  # noqa: E402

CSV = AQUI / "dados" / "tarefas_criatividade.csv"
MODELO = AQUI / "saida" / "modelo_tarefas_rf.joblib"
SAIDA = RAIZ / "app" / "data" / "criatividade"

# H1..H6 do CSV -> id da habilidade no banco (competência 3). Não seguem a mesma ordem:
# a conferência abaixo compara o nome do CSV com o do banco para pegar qualquer troca.
HABILIDADE_ID = {"H1": 13, "H2": 11, "H3": 12, "H4": 16, "H5": 14, "H6": 15}
NOME_NO_BANCO = {
    13: "assumir responsabilidades e desafios",
    11: "experimentar as próprias ideias e tomar decisões por conta própria",
    12: "planejar trabalho sem supervisão",
    16: "inventar ideias incomuns ou inteligentes sobre determinado assunto",
    14: "desenvolver formas criativas de resolver problemas",
    15: "estar aberto a novas experiências estéticas, culturais e intelectuais",
}
LETRAS = "ABCD"


def palavras(texto):
    """Palavras em minúsculas, sem pontuação, para comparar o nome do CSV com o do banco."""
    limpo = "".join(c if c.isalnum() else " " for c in texto.lower())
    return set(limpo.split())


def conferir_habilidades(q):
    for cod, hid in HABILIDADE_ID.items():
        nome_csv = q.loc[q.cod_habilidade == cod, "habilidade"].iloc[0]
        banco = palavras(NOME_NO_BANCO[hid])
        # os nomes têm pequenas diferenças ("suas próprias" x "as próprias"): exige que as
        # palavras de conteúdo do banco apareçam quase todas no CSV
        faltam = {p for p in banco if len(p) > 3} - palavras(nome_csv)
        if len(faltam) > 1:
            raise SystemExit(f"{cod} -> habilidade {hid} não bate: {nome_csv!r} sem {sorted(faltam)}")


def montar_tarefas(q):
    tarefas = {}
    for id_tarefa, g in q.groupby("id_tarefa", sort=False):
        p = g.iloc[0]
        questoes = []
        for _, r in g.sort_values("num_questao").iterrows():
            questoes.append(
                {
                    "ordem": int(r.num_questao),
                    "enunciado": r.enunciado,
                    "alternativas": [
                        {"ordem": i + 1, "letra": L, "texto": r[f"alternativa_{L}"], "pontos": int(r[f"pontos_{L}"])}
                        for i, L in enumerate(LETRAS)
                    ],
                }
            )
        tarefas[id_tarefa] = {
            "codigo": id_tarefa,
            "habilidadeId": HABILIDADE_ID[p.cod_habilidade],
            "nivel": int(p.nivel),
            "tempo": nucleo.TEMPO_ORDEM[p.tempo_disponivel],
            "tipo": p.tipo_tarefa,
            "titulo": p.titulo,
            "objetivo": p.objetivo,
            "instrucao": p.instrucao,
            "questoes": questoes,
        }
    return tarefas


def main():
    q = pd.read_csv(CSV, sep=";", encoding="utf-8-sig")
    conferir_habilidades(q)
    t = nucleo.carregar_tarefas(CSV)
    modelo = joblib.load(MODELO)
    sha = hashlib.sha256(MODELO.read_bytes()).hexdigest()[:16]

    ranking = {}
    for cod in sorted(t.cod_habilidade.unique()):
        for nivel in range(1, 5):
            for tempo in range(1, 4):
                r = nucleo.ranquear(modelo, t, nivel, tempo, cod)
                # desempate estável (a ordenação do pandas não garante a ordem entre notas iguais)
                r = r.sort_values(["nota", "id_tarefa"], ascending=[False, True])
                ranking[f"{HABILIDADE_ID[cod]}|{nivel}|{tempo}"] = [
                    [row.id_tarefa, round(float(row.nota), 4)] for row in r.itertuples()
                ]

    tarefas = montar_tarefas(q)
    if len(tarefas) != 60 or sum(len(v) for v in ranking.values()) != 72 * 10:
        raise SystemExit("esperava 60 tarefas e 72 situações x 10 tarefas")

    # conferência: a 1ª do ranking exportado tem a nota máxima de `ranquear`
    for cod in sorted(t.cod_habilidade.unique()):
        for nivel in range(1, 5):
            for tempo in range(1, 4):
                melhor = float(nucleo.ranquear(modelo, t, nivel, tempo, cod).nota.max())
                exportada = ranking[f"{HABILIDADE_ID[cod]}|{nivel}|{tempo}"][0][1]
                if abs(melhor - exportada) > 1e-4:
                    raise SystemExit(f"divergência em {cod}|{nivel}|{tempo}: {melhor} x {exportada}")

    SAIDA.mkdir(parents=True, exist_ok=True)
    meta = {
        "regra": "rf_tarefas_v1",
        "modelo": f"modelo_tarefas_rf.joblib sha256:{sha}",
        "scikit_learn": sklearn.__version__,
        "aviso": "Notas de um modelo treinado com resultados SIMULADOS (ver docs/recomendacao-tarefas.md).",
    }
    (SAIDA / "tarefas.json").write_text(
        json.dumps({"meta": meta, "tarefas": tarefas}, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    (SAIDA / "ranking.json").write_text(
        json.dumps({"meta": meta, "ranking": ranking}, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(f"ok: {len(tarefas)} tarefas, {len(ranking)} situações, modelo {sha}, sklearn {sklearn.__version__}")


if __name__ == "__main__":
    main()
