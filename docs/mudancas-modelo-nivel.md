# Modelo de nível: o que mudou no back-end

Branch `feat/nivel-rf`, 09/12/2026. O lado do front está em `frontend/docs/mudancas-modelo-nivel.md`, na branch de
mesmo nome do repositório do front.

## Em uma frase

O nível usado para escolher as tarefas deixa de ser só o do nivelamento. Agora é o do **modelo de nível** (random
forest `nivel_rf_v1`), recalculado a cada interação a partir do nivelamento e do que a pessoa fez com as tarefas.

## Antes e depois

| | Antes | Agora |
|---|---|---|
| Nível das tarefas | Nivelamento (`progresso_usuario.nivel_atual`); 1 sem nivelamento | O do modelo: o nível mais difícil com P(nível >= L) de 70% ou mais |
| Quando muda | Só num novo nivelamento | A cada interação: abrir a trilha, começar, concluir, recusar, pular, refazer, desfazer |
| Sem nivelamento | Nível 1 | O modelo estima (hoje dá 2) |
| Recusa "difícil" | Nível da vaga = nível - número de recusas "difícil" na vaga | Nível da vaga = menor entre o nível do modelo e (nível mais baixo recusado como "difícil" na vaga - 1) |
| Ausência longa | Nada | Depois de 14 dias, só **sugere** recomeçar um nível abaixo. Nunca baixa sozinha |
| `recomendacao.regra_usada` | `catalogo_sql_v1` | `nivel_rf_v1` |
| `recomendacao.nota` | 0 | P(nível >= nível da tarefa), com 4 casas |

O nivelamento continua guardado como antes (`avaliacao_usuario`, `progresso_usuario`) e é uma das entradas do
modelo. Sem nenhuma tarefa no histórico, o modelo devolve o próprio nivelamento.

A regra da recusa "difícil" mudou para não descer duas vezes. O modelo já pode ter descido por causa da recusa, e a
regra antiga tiraria mais um nível.

## Decisões (09/12/2026)

- O modelo novo **substitui** o de 07/12 (chance de concluir em cada nível).
- Limiar de **70%** sobre P(nível >= L). O nível 1 tem sempre 100%, então sempre há um nível.
- O nível mostrado no app passa a ser o do modelo.
- Ausência nunca baixa o nível; o app só sugere um nível mais leve, para incentivar a pessoa a voltar.
- Treinado só com dados simulados por enquanto.

Escolhas minhas, fáceis de trocar (constantes no topo de `app/services/nivel_estimado.py`): sugestão depois de
**14 dias** (`DIAS_PARA_SUGERIR_VOLTA`) e, se aceita, ela vale até **3 tarefas concluídas** (`CONCLUSOES_COM_VOLTA`).

## De onde vem o modelo

O treino fica no protótipo `random-forest-capacitacao-main/`, fora do git. O `README.md` de lá tem todos os
resultados. Em resumo:

- `simular.py` simula 1.000 pessoas por 120 dias e grava uma linha por interação, com as entradas naquele instante e o
  nível real (a capacidade oculta da simulação, de 1 a 4).
- `nivel_rf.py treinar` ajusta: mediana com indicador de vazio, `RandomForestClassifier` de 4 classes (100 árvores,
  folha mínima 30, até 512 folhas), P(nível = L) somada em P(nível >= L) e calibração de Platt por nível.
- `nivel_rf.py exportar` grava o modelo em JSON (2,7 MB, 102.300 nós). O back-end lê esse JSON com Python puro:
  sem scikit-learn, numpy ou pickle em produção. Carregar leva cerca de 0,1 s, e cada estimativa cerca de 0,1 ms.

**As 13 entradas** (lista `ENTRADAS` em `app/services/nivel_entradas.py`), da pessoa na competência:

- `nivel_inicial` (o nivelamento) e `tempo_disponivel_min` (15, 30 ou 60, do perfil);
- `vistas_anteriores`, `concluidas_anteriores`, `taxa_conclusao_anterior`;
- `tempo_medio_anterior_min`, `pontuacao_media_anterior_pct`, `ultimo_nivel_concluido`;
- `desistencias_14d` (recusadas e puladas nos últimos 14 dias);
- nas últimas 5 vistas: `nivel_medio_vistas_recentes`, `taxa_conclusao_recente`;
- nas últimas 5 concluídas: `nivel_medio_concluidas_recentes`, `pontuacao_media_recente`.

Dias de acesso e dias sem acesso ficaram de fora de propósito: com eles, uma ausência de 21 dias baixava o nível de
algumas pessoas, contra a decisão acima.

**Resultados na simulação** (parcela dos momentos com o nível real certo):

| Teste | Modelo | Só o nivelamento |
|---|---|---|
| Pessoas que o modelo não viu | 77,5% | 58,2% |
| Datas posteriores (dia 90 em diante) | 83,7% | 55,0% |
| Pessoas novas em datas posteriores | 74,4% | 52,5% |
| Pessoas sem nivelamento | 66,7% | 12,4% |

O nível do modelo muda em 4,2% das interações seguidas. O avaliador em Python puro dá o mesmo resultado que o
scikit-learn (maior diferença 2,2e-16 em 104.117 linhas).

**Para trocar o modelo:** depois de `nivel_rf.py exportar`, copie os dois arquivos juntos: `saida/modelo_nivel_v1.json`
para `app/data/nivel/` e `avaliador_nivel.py` para `app/services/nivel_modelo.py`. Se as entradas mudarem, rode
`verificar_sql_nivel.py` (abaixo).

## Arquivos novos

| Arquivo | O que faz |
|---|---|
| `db/migrations/009_estimativa_nivel.sql` | Cria a tabela `capacitacao.estimativa_nivel`. Pode rodar de novo. É 009 porque `db/README.md` cita uma 008 que não está no git |
| `app/models/estimativa_nivel.py` | Modelo SQLAlchemy da tabela, registrado em `app/models/__init__.py` |
| `app/data/nivel/modelo_nivel_v1.json` | O modelo exportado |
| `app/services/nivel_modelo.py` | `ModeloNivel`: lê o JSON e estima (cópia de `avaliador_nivel.py` do protótipo) |
| `app/services/nivel_entradas.py` | Lê do banco as 13 entradas de uma pessoa numa competência (`ler`) |
| `app/services/nivel_estimado.py` | O nível em uso, a sugestão de volta, a gravação das estimativas e o resumo para a API |
| `app/docs/responder_retorno.yml` | Swagger da rota nova |
| `tests/test_nivel_estimado.py` | 11 testes do modelo, das entradas e da API |
| `docs/mudancas-modelo-nivel.md` | Este documento |

## Arquivos alterados

- **`app/services/recomendador.py`**
  - `nivel_em_uso()` pega o nível do modelo e, numa interação, grava a estimativa.
  - `planejar()` e `preencher()` recebem o nível e as chances, em vez de ler `progresso_usuario`.
  - Nova regra da recusa "difícil" por vaga (tabela acima).
  - `REGRA_SELECAO = 'nivel_rf_v1'`; a `nota` da tarefa é a chance do nível dela.
  - Quando o nível muda, as tarefas `gerada` da sub-trilha vencem e dão lugar a outras. As já começadas não mudam.
  - Nova função `responder_retorno()`.
- **`app/routes/recomendacoes.py`**: rota `POST /usuarios/me/competencias/<id>/nivel/retorno`.
- **`app/services/nivelamento_service.py`**: `listar_escolhidas()` acrescenta `nivel_atual` e `sugestao_retorno`.
- **`app/docs/competencias_escolhidas.yml`, `recomendar_tarefas.yml`, `consultar_recomendacoes.yml`**: os campos novos.
- **`db/init.sql`**: a mesma tabela da migração 009, antes do `COMMIT;` final.
- **`tests/test_recomendacoes.py`**: troca o modelo por um que devolve o nivelamento (`ModeloDoNivelamento`). Esses
  testes tratam de vagas, recusas e rodadas e não devem depender do modelo de verdade.

## Tabela `capacitacao.estimativa_nivel`

Uma linha por estimativa feita numa interação, ou por resposta à sugestão de volta. Serve de registro do nível em uso
e de base para treinar o modelo com dados reais no futuro.

| Coluna | Conteúdo |
|---|---|
| `gatilho` | `abertura`, `inicio`, `conclusao`, `recusa`, `pulo`, `refazer`, `desfazer` ou `retorno` |
| `origem` | `modelo`; ou `retorno_aceito` / `retorno_recusado` quando `gatilho = 'retorno'` |
| `nivel_nivelamento`, `nivel_modelo`, `nivel_vigente`, `nivel_anterior` | Níveis de 1 a 4. `nivel_vigente` é o que o app usa depois da linha |
| `chance_pelo_menos` | P(nível >= 1..4), com 4 casas |
| `entradas` | As 13 entradas usadas |
| `modelo_versao` | `nivel_rf_v1` |

Quando grava:

- **Começar, concluir, recusar e pular** gravam sempre. Repetir a mesma decisão não grava de novo.
- **Abrir a trilha (POST), refazer e desfazer** só gravam se o nível ou as chances mudaram desde a última linha.
- **Os GETs nunca gravam**, nem o de recomendações nem o de competências escolhidas.
- **Com o nível de teste** (`?nivel=` ou `nivel` no corpo, só com `FLASK_DEBUG`), nada é gravado, e `origem` sai `teste`.

## API

**`GET /api/usuarios/me/competencias`**, **`GET` e `POST /api/usuarios/me/competencias/{id}/recomendacoes`** trazem:

```json
"nivel_atual": {"id": 2, "nome": "Básico", "origem": "modelo", "chance_pelo_menos": [1.0, 0.89, 0.65, 0.23]},
"sugestao_retorno": null
```

- `origem` é `modelo`, `retorno` (vale uma sugestão de volta aceita) ou `teste` (nível forçado).
- `sugestao_retorno` é `{"nivel": {"id", "nome"}}` quando há sugestão sem resposta.
- `nivelamento.nivel` continua sendo o resultado do nivelamento.

**Respostas de uma sub-trilha** (concluir, recusar, pular, refazer, desfazer) mantêm o formato antigo. O campo `nivel`
passa a ser o nível em uso depois da ação.

**`POST /api/usuarios/me/competencias/{id}/nivel/retorno`** (nova), corpo `{"aceitar": true | false}`:

- `true`: o nível sugerido vale até 3 tarefas concluídas, ou até o modelo dar um nível ainda mais baixo. As tarefas
  ainda não começadas são trocadas.
- `false`: nada muda. A sugestão só volta depois de outra ausência.
- **200** o mesmo que o POST das recomendações · **400** `aceitar` ausente ou não booleano · **404** competência não
  escolhida · **409** não há sugestão pendente.

## Sugestão de volta

Aparece quando:

1. o nível em uso é maior que 1;
2. a pessoa passou **14 dias ou mais** sem nada na competência: eventos do app, tarefas recomendadas ou nivelamento;
3. ela ainda não respondeu à sugestão nem concluiu tarefa desde a volta.

Parte das datas vem do relógio do banco e parte do relógio do app. Por isso, a comparação com a volta tem 10 minutos
de tolerância (`TOLERANCIA_RELOGIO`).

## Como foi testado

- **Testes do back-end.** Banco descartável com `init.sql`, as migrações e as duas colunas que faltam (ver abaixo).
  83 testes: os 11 novos passam. Falham 8 testes, os mesmos 8 que já falham em `main` sem estas mudanças, com as
  mesmas mensagens.
- **Os testes novos** (`tests/test_nivel_estimado.py`):
  - o avaliador dá o mesmo que o scikit-learn em 3 perfis;
  - sem histórico, volta o nivelamento; sem nivelamento, vale o modelo;
  - um exemplo das entradas calculado à mão;
  - GET não grava, e abrir só grava quando algo muda;
  - recusas "difícil" descem o nível, e as tarefas seguem;
  - conclusões boas sobem o nível;
  - repetir a decisão não grava de novo;
  - a ausência sugere sem baixar, e recusar mantém;
  - aceitar desce até 3 conclusões;
  - a migração 009 pode rodar duas vezes.
- **Mesmas entradas que no treino.** `verificar_sql_nivel.py` (no protótipo) carrega 60 pessoas simuladas num
  PostgreSQL descartável, gravadas como o app grava. Confere que `nivel_entradas.py` dá as mesmas entradas que o
  treino: 5.841 interações, 75.933 valores, nenhuma diferença.
- **Rodado em localhost** com o front, em 09/12/2026.

## Para rodar localmente

```bash
python scripts/atualizar_banco_local.py   # aplica as migrações, inclusive a 009
python run.py
```

Duas coisas que já faltam em `main` e não são deste trabalho:

- **Migração 008.** O código usa `recomendacao.data_inicio` e `usuario_competencia.prioridade`, mas nenhum arquivo do
  git cria essas colunas. A 008 citada em `db/README.md` não foi enviada. Sem elas, `GET /me/competencias` dá 500, e o
  front vai direto para a Home sem trilha. Enquanto a 008 não chega, rode no banco **local**:
  ```sql
  ALTER TABLE capacitacao.recomendacao ADD COLUMN IF NOT EXISTS data_inicio TIMESTAMP;
  ALTER TABLE capacitacao.usuario_competencia ADD COLUMN IF NOT EXISTS prioridade INT
      CONSTRAINT chk_usuario_competencia_prioridade CHECK (prioridade > 0);
  ```
- **Questões de nivelamento.** Nenhum arquivo do git tem questões de nivelamento. A carga
  `db/seeds/nivelamento_pensamento_critico.sql`, citada em `db/README.md`, também não está no git. Sem questões, o
  nivelamento não abre.

Para ver as estimativas gravadas:

```sql
SELECT criado_em, gatilho, origem, nivel_modelo, nivel_vigente, chance_pelo_menos
FROM capacitacao.estimativa_nivel ORDER BY id DESC LIMIT 20;
```

## Limites e pontos a revisar

- **Só dados simulados.** O rótulo do treino (o nível real) só existe na simulação. Para treinar com dados reais, é
  preciso outro rótulo, por exemplo reavaliações periódicas, e isso ainda não foi decidido. `estimativa_nivel` já
  guarda as entradas de cada estimativa para isso.
- **Nota baixa com conclusão não baixa o nível.** Em testes pela API, uma pessoa no nível 3 que concluiu 4 tarefas
  com nota baixa ficou no 3, e uma no nível 4 que concluiu 5 ficou no 4. Já 4 recusas "difícil" levaram do 3 ao 1, e
  5 tarefas puladas, do 3 ao 2. O modelo baixa quem recusa, pula ou não conclui, não quem só demora ou conclui mal.
  Isso vem das regras da simulação.
- **Sobe rápido.** Duas conclusões boas no nível 3 levaram ao 4; no nível 1, conclusões boas levaram ao 3.
- **Sem nivelamento, começa no 2** (antes, 1).
- **Calibração.** Na simulação, a chance difere da observada em até 23 pontos em algumas faixas; a meta era ~5. Com
  1.000 pessoas simuladas, o acaso sozinho já move ±10 a 18 pontos. Detalhes no README do protótipo.
- **Estabilidade.** 4,2% das interações mudam o nível, e cada mudança troca as tarefas não começadas. Se incomodar,
  dá para exigir o nível novo em duas estimativas seguidas.
- **Ainda não feito:** atualizar a seção 0 de `docs/recomendacao-tarefas.md` para o modelo novo. A branch ainda não
  foi enviada ao GitHub.
