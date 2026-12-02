# Teste: um random forest escolhe a tarefa certa da sub-trilha?

Experimento para a competência **Criatividade** (60 tarefas em `dados/tarefas_criatividade.csv`).
Decisões de 01/12/2026: a tarefa recomendada tem o **nível da pessoa (nível L)** e só o **tempo**
personaliza (ambiente, recursos e interlocutores ficam de fora por enquanto).

## Resultado em uma frase

O modelo aprende a regra "nível L e tempo que cabe": acerta 98% das escolhas com 3.000 resultados
simulados e 100% com 10.000, e 93% nas tarefas que nunca viu. **Os resultados são simulados**
(ainda não há resultados reais de pessoas), então isto não diz se a regra é boa. Com só nível e tempo
e uma tarefa por combinação, uma tabela de consulta escolheria igual; o modelo só ganha se a
realidade fugir da regra ou quando houver mais tarefas e atributos. Detalhes e gráficos:
`saida/resultado.json` e a página gerada a partir dele.

## Como rodar

```bash
python -m venv venv && venv/bin/pip install "scikit-learn==1.6.1" pandas joblib
venv/bin/python ml/tarefas_rf/treinar.py            # cerca de 2 minutos
venv/bin/python ml/tarefas_rf/treinar.py --rapido   # só para conferir que roda (~20 s)
```

`scikit-learn==1.6.1` é a versão dos modelos antigos (`decision_tree_model.joblib`,
`random_forest_model.joblib`), então um único `requirements.txt` serve a todos. O treino é
reproduzível (sementes fixas).

## Arquivos

| Arquivo | O que é |
|---|---|
| `nucleo.py` | Regra simulada, simulação, modelo (Pipeline), ajuste e avaliação. `carregar_tarefas`, `criar_modelo`, `ajustar` e `ranquear` não dependem do resto e podem ir para o back-end. |
| `treinar.py` | Roda o teste inteiro e grava `saida/`. |
| `dados/tarefas_criatividade.csv` | As 60 tarefas (uma linha por questão). |
| `saida/resultado.json` | Números do teste e o ranking das 72 situações (6 sub-trilhas × 4 níveis × 3 tempos). |
| `saida/modelo_tarefas_rf.joblib` | O modelo final (Pipeline: codificação + 200 árvores, 1,8 MB). |

## O que é o modelo

- **O que prevê:** a chance de a pessoa **concluir a tarefa e achá-la útil** (a avaliação "Esta tarefa
  foi útil para desenvolver esta habilidade", no fim de cada tarefa). Escolher é pegar a tarefa da
  sub-trilha com a maior chance.
- **Entradas:** nível e tempo da pessoa; sub-trilha, nível, tempo e tipo da tarefa; e a **diferença**
  de nível e de tempo entre tarefa e pessoa. Sem as diferenças, o modelo precisa de cerca de 3 vezes
  mais dados.
- **Codificação:** `OneHotEncoder(handle_unknown="error")` com os valores tirados do catálogo de
  tarefas. Valor que não existe no catálogo dá erro. O modelo antigo respondia em silêncio (tudo zero
  virava a classe 3).
- **Tamanho da folha:** escolhido a cada treino pelo erro *out-of-bag*, só com os dados de treino.
  Com dados reais não existe "resposta verdadeira" para ajustar contra.

## A regra simulada (suposições, não dados)

Em `nucleo.py`, no topo. A chance de concluir é `0,05 + 0,90 × aderência`:

- **Nível:** nível igual ao da pessoa pesa 1,0; um nível de diferença, 0,35; dois, 0,10; três, 0,03.
- **Tempo:** tarefa que **não cabe** (mais longa que o tempo da pessoa) pesa 0,05, como limite duro.
  Tarefa mais curta cabe, mas serve pior: uma faixa abaixo 0,6, duas faixas 0,4.

Consequência nas 13 combinações sem tarefa exata: o modelo escolhe o mesmo nível com o maior tempo
que cabe, ou desce um nível quando nada do nível certo cabe no tempo. Trocar os pesos muda isso.

## Como trocar a simulação por dados reais

1. Gravar cada recomendação e o resultado: `recomendacao` (qual tarefa foi mostrada, `regra_usada`),
   `execucao` (concluiu) e `feedback_atividade` (nota de 1 a 5; "útil" = 4 ou mais). Hoje não há rotas
   para isso.
2. No começo, mostrar tarefas variadas (fase de exploração, como `simular`); um modelo treinado só
   com o que uma regra escolheu não aprende nada sobre as tarefas que a regra não escolheu.
3. Substituir `simular(...)` por uma consulta ao banco com as mesmas colunas e rodar `ajustar`.

## Para ligar no back-end

- Valores de tempo: `TEMPO_VALOR` (`ate_15_min`, `15_a_30_min`, `30_a_60_min`) são os do modelo antigo,
  **não** os do cadastro do app (`ate_15_min`, `15_a_45_min`, `mais_45_min`; ver `src/constants/perfil.js`).
  É preciso alinhar o cadastro (e o CHECK de `perfil_usuario`) ou converter com perda.
- Sub-trilha: o CSV usa H1 a H6; no banco (competência 3) as habilidades são, por nome:
  H1 → 13, H2 → 11, H3 → 12, H4 → 16, H5 → 14, H6 → 15. A ordem do banco (`ordem`) é H2, H3, H1, H5, H6, H4.
- Provavelmente 6 das 60 tarefas são as questões de nivelamento (README do back-end: 54 atividades +
  6 do lote de nivelamento). Se for isso, elas não devem ser recomendadas como prática.
- `ranquear(modelo, tarefas, nivel, tempo, cod_habilidade)` devolve as tarefas da sub-trilha da mais à
  menos indicada, com a nota de cada uma.
