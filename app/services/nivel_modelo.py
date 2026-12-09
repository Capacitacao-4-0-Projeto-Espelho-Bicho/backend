"""Avalia o modelo de nível exportado (app/data/nivel/modelo_nivel_v1.json) só com a biblioteca padrão.

Cópia de random-forest-capacitacao-main/avaliador_nivel.py, onde o modelo é treinado e exportado
(nivel_rf.py exportar). Ao trocar o modelo, copie os dois juntos. Sem scikit-learn, numpy nem joblib em
produção (memória do Render e nenhum pickle carregado). Faz a mesma conta que nivel_rf.prever, na mesma
ordem, para dar o mesmo número (verificar_nivel.py confere a diferença em todas as linhas de teste):
  1. vazios viram a mediana do treino, mais uma coluna 0/1 por entrada que teve vazio no treino;
  2. cada árvore compara em float32, como o scikit-learn (x <= limiar vai para a esquerda);
  3. média das árvores = P(nível = L); soma do nível 4 para baixo = P(nível >= L);
  4. calibração de Platt de P(>= 2), P(>= 3) e P(>= 4): 1 / (1 + exp(-(a * logit(p) + b)));
  5. a chance nunca sobe de um nível para o seguinte; nível = o mais difícil com chance >= limiar.
"""
import json
import math
import struct
from array import array
from pathlib import Path


def _float32(valor):
    return struct.unpack("f", struct.pack("f", valor))[0]


def _platt(p, a, b, eps):
    p = min(max(p, eps), 1 - eps)
    return 1.0 / (1.0 + math.exp(-(a * math.log(p / (1 - p)) + b)))


class ModeloNivel:
    def __init__(self, conteudo):
        self.versao = conteudo["versao"]
        self.entradas = tuple(conteudo["entradas"])
        self.niveis = tuple(conteudo["niveis"])
        self.limiar = conteudo["limiar"]
        self.medianas = conteudo["medianas"]
        self.indicadores = conteudo["indicadores"]
        if len(self.medianas) != len(self.entradas) or self.niveis != (1, 2, 3, 4):
            raise ValueError("Modelo de nível com formato inesperado.")
        self.arvores = []
        for arvore in conteudo["arvores"]:
            folhas = {}
            for no, contagens in enumerate(arvore["contagens"]):
                if contagens is not None:
                    total = sum(contagens)
                    folhas[no] = tuple(c / total for c in contagens)
            self.arvores.append((array("i", arvore["coluna"]), array("d", arvore["limiar"]),
                                 array("i", arvore["esquerda"]), array("i", arvore["direita"]), folhas))
        self.eps = conteudo["eps"]
        self.calibracao = [(c["a"], c["b"]) for c in conteudo["calibracao"]]

    @classmethod
    def carregar(cls, caminho):
        return cls(json.loads(Path(caminho).read_text(encoding="utf-8")))

    def linha(self, dados):
        """As entradas (dicionário com todas as chaves; vazio = None) já imputadas, em float32."""
        valores = [dados[campo] for campo in self.entradas]
        x = [mediana if v is None else float(v) for v, mediana in zip(valores, self.medianas)]
        x += [1.0 if valores[i] is None else 0.0 for i in self.indicadores]
        return [_float32(v) for v in x]

    def probabilidades(self, dados):
        """P(nível = L) para L = 1 a 4: a média das árvores."""
        x = self.linha(dados)
        soma = [0.0] * len(self.niveis)
        for coluna, limiar, esquerda, direita, folhas in self.arvores:
            no = 0
            while esquerda[no] != -1:
                no = esquerda[no] if x[coluna[no]] <= limiar[no] else direita[no]
            for k, p in enumerate(folhas[no]):
                soma[k] += p
        return [s / len(self.arvores) for s in soma]

    def chance_pelo_menos(self, dados):
        """P(nível >= L) calibrada para L = 1 a 4; a do nível 1 é sempre 1."""
        p = self.probabilidades(dados)
        acumulada, total = [0.0] * len(p), 0.0
        for k in range(len(p) - 1, -1, -1):
            total += p[k]
            acumulada[k] = min(max(total, 0.0), 1.0)
        chances = [1.0]
        for k, (a, b) in enumerate(self.calibracao, start=1):
            chances.append(min(chances[-1], _platt(acumulada[k], a, b, self.eps)))
        return chances

    def estimar(self, dados, limiar=None):
        """(nível, chances): o nível mais difícil com P(nível >= L) >= limiar; o nível 1 sempre passa."""
        limiar = self.limiar if limiar is None else limiar
        chances = self.chance_pelo_menos(dados)
        nivel = max(n for n, c in zip(self.niveis, chances) if n == 1 or c >= limiar)
        return nivel, chances
