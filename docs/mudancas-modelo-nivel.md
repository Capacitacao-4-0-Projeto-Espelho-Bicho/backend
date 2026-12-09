# Modelo de nível: o que mudou no back-end

Branches `feat/nivel-rf` e `feat/nivel-escolha` (que parte dela), 09/12/2026. O lado do front está em
`frontend/docs/mudancas-modelo-nivel.md`, nas branches de mesmo nome do repositório do front.

## Em uma frase

O nível usado para escolher as tarefas deixa de ser só o do nivelamento. O **modelo de nível** (random forest
`nivel_rf_v1`) é recalculado a cada interação a partir do nivelamento e do que a pessoa fez com as tarefas. Quando ele
dá outro nível, a pessoa recebe a **sugestão de mudar, com o motivo**, e escolhe entre mudar e continuar no nível
(`feat/nivel-escolha`; em `feat/nivel-rf` o nível mudava sozinho).

## Antes e depois

| | Antes | Agora |
|---|---|---|
| Nível das tarefas | Nivelamento (`progresso_usuario.nivel_atual`); 1 sem nivelamento | O nível em uso: o do nivelamento, ou o do modelo quando a pessoa aceita a sugestão. O nível do modelo é o mais difícil com P(nível >= L) de 70% ou mais |
| Quando muda | Só num novo nivelamento | Num novo nivelamento ou quando a pessoa aceita uma sugestão. O modelo é recalculado a cada interação (abrir a trilha, começar, concluir, recusar, pular, refazer, desfazer) e, quando dá outro nível, sugere mudar |
| Sem nivelamento | Nível 1 | O modelo estima (hoje dá 2) |
| Recusa "difícil" | Nível da vaga = nível - número de recusas "difícil" na vaga | Nível da vaga = menor entre o nível em uso e (nível mais baixo recusado como "difícil" na vaga - 1) |
| Ausência longa | Nada | Depois de 14 dias, só **sugere** recomeçar um nível abaixo. Nunca baixa sozinha |
| `recomendacao.regra_usada` | `catalogo_sql_v1` | `nivel_rf_v1` |
| `recomendacao.nota` | 0 | P(nível >= nível da tarefa), com 4 casas |

O nivelamento continua guardado como antes (`avaliacao_usuario`, `progresso_usuario`) e é uma das entradas do
modelo. Sem nenhuma tarefa no histórico, o modelo devolve o próprio nivelamento.

A regra da recusa "difícil" mudou para não descer duas vezes. A pessoa já pode ter descido por causa da recusa, e a
regra antiga tiraria mais um nível.

## Decisões (09/12/2026)

- O modelo novo **substitui** o de 07/12 (chance de concluir em cada nível).
- Limiar de **70%** sobre P(nível >= L). O nível 1 tem sempre 100%, então sempre há um nível.
- ~~O nível mostrado no app passa a ser o do modelo.~~ Trocado na `feat/nivel-escolha`: quando o modelo dá outro
  nível, o app mostra uma janela, como a de abrir uma tarefa, com o motivo e duas saídas: mudar de nível ou continuar
  no mesmo.
- Ausência nunca baixa o nível; o app só sugere um nível mais leve, para incentivar a pessoa a voltar.
- Treinado só com dados simulados por enquanto.

Escolhas minhas, fáceis de trocar (constantes no topo de `app/services/nivel_estimado.py` e
`app/services/nivel_motivo.py`):

- sugestão de volta depois de **14 dias** (`DIAS_PARA_SUGERIR_VOLTA`);
- uma sugestão do modelo só aparece depois de **3 tarefas** concluídas, recusadas ou puladas desde que o nível foi
  definido (`DECISOES_ENTRE_SUGESTOES`). "Definido" é o nivelamento ou uma resposta a uma sugestão. Assim, quem
  responde não recebe a mesma pergunta logo em seguida;
- um nivelamento novo define o nível em uso sem sugestão;
- o motivo só cita um grupo de entradas que mude a chance em pelo menos **2 pontos** (`EFEITO_MINIMO`). Sem nenhum,
  vale uma frase geral.

## Mudança de nível por escolha (`feat/nivel-escolha`)

**Onde fica o nível em uso.** Na linha mais recente de `estimativa_nivel` (`nivel_vigente`). Se houver um nivelamento
mais novo que ela, vale o do nivelamento. "Mais novo" quer dizer concluído depois da linha, ou com outro nível que o
nivelamento gravado nela. Sem linha nem nivelamento, vale o nível do modelo. As linhas de estimativa repetem o nível
em uso; só uma resposta aceita ou um nivelamento o troca.

**Quando há sugestão** (`sugestao_mudanca`):

1. o nível do modelo é diferente do nível em uso;
2. não há sugestão de volta esperando resposta (as duas nunca aparecem juntas);
3. desde que o nível foi definido, a pessoa concluiu, recusou ou pulou pelo menos 3 tarefas.

Quem recusa recebe a sugestão de novo depois de mais 3 tarefas, se o modelo ainda der outro nível. A sugestão é o nível
do modelo, mesmo que fique a dois níveis do atual (na simulação pela API, 4 recusas "difícil" no nível 3 sugerem o 1).

**O motivo** (`app/services/nivel_motivo.py`). As entradas são divididas em grupos: desistências, conclusões, notas,
nível das tarefas concluídas e tempo do perfil. Para cada grupo, as entradas voltam ao que eram na última estimativa
em que o modelo dava o nível em uso, ou, sem ela, ao de quem não tem histórico, e o modelo estima de novo. O grupo que
mais desfaz a mudança vira a frase, com os valores de agora. Numa descida, a chance olhada é a do nível em uso; numa
subida, a do nível sugerido. Um grupo que mudou no sentido contrário (por exemplo, nota que subiu numa descida) não
vira motivo. Exemplos pela API, com o modelo de verdade:

| Situação | Sugestão | Motivo |
|---|---|---|
| Nível 3, 3 recusas "difícil" | Nível 2 | "Você recusou ou pulou três tarefas nos últimos 14 dias." |
| Nível 3, 3 tarefas puladas | Nível 2 | "Você recusou ou pulou três tarefas nos últimos 14 dias." |
| Nível 1, 3 conclusões com nota máxima | Nível 3 | "Sua nota média nas últimas tarefas concluídas foi 100%." |
| Nível 3, 3 conclusões com nota máxima | Nível 4 | "Sua nota média nas últimas tarefas concluídas foi 100%." |
| Nível 3, 5 conclusões com nota mínima | nenhuma | (o modelo continua no 3) |

**A volta depois de uma ausência** continua como antes, com uma diferença. Aceita, ela passa a ser o nível em uso e
não expira sozinha depois de 3 conclusões. Depois de 3 tarefas, se o modelo der o nível de antes, a pessoa recebe a
sugestão de voltar a ele.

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
| `tests/test_nivel_estimado.py` | Testes do modelo, das entradas, do motivo e da API |
| `docs/mudancas-modelo-nivel.md` | Este documento |

Na `feat/nivel-escolha`:

| Arquivo | O que faz |
|---|---|
| `db/migrations/010_mudanca_nivel.sql` | Aceita `gatilho = 'mudanca'` e `origem` `mudanca_aceita` / `mudanca_recusada`, e cria a coluna `motivo`. Pode rodar de novo |
| `app/services/nivel_motivo.py` | O motivo de uma sugestão do modelo, em uma frase |
| `app/docs/responder_mudanca.yml` | Swagger da rota `.../nivel/mudanca` |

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

Na `feat/nivel-escolha`:

- **`app/services/nivel_estimado.py`**: o nível em uso passa a ser guardado (`nivel_definido`) em vez de seguir o
  modelo. Novos: `sugestao_mudanca` e `motivo` em `Estimativa`, `responder_mudanca()`, `referencia()` e o campo
  `sugestao_mudanca` no `resumo()`. Sai `nivel_da_volta()` e `CONCLUSOES_COM_VOLTA`: a volta aceita fica até a
  pessoa aceitar outra sugestão.
- **`app/services/recomendador.py`**: nova função `responder_mudanca()`. Concluir, recusar, pular, refazer e desfazer
  devolvem também `nivel_atual`, `sugestao_retorno` e `sugestao_mudanca` (`preencher_com_nivel`).
- **`app/routes/recomendacoes.py`**: rota `POST /usuarios/me/competencias/<id>/nivel/mudanca`.
- **`app/models/estimativa_nivel.py`, `db/init.sql`**: a coluna `motivo` e as restrições da migração 010, com nome.
- **Swagger**: `competencias_escolhidas.yml` (`origem` e `sugestao_mudanca`), `recomendar_tarefas.yml`,
  `consultar_recomendacoes.yml`, `decidir_recomendacao.yml`, `refazer_recomendacoes.yml`, `desfazer_refazer.yml` e
  `responder_retorno.yml`.
- **`tests/test_recomendacoes.py`**: um teste compara a sub-trilha sem os campos do nível (`so_subtrilha`).

## Tabela `capacitacao.estimativa_nivel`

Uma linha por estimativa feita numa interação, ou por resposta a uma sugestão (de volta ou de mudança). A mais recente
guarda o nível em uso. Também é a base para treinar o modelo com dados reais no futuro.

| Coluna | Conteúdo |
|---|---|
| `gatilho` | `abertura`, `inicio`, `conclusao`, `recusa`, `pulo`, `refazer`, `desfazer`, `retorno` ou `mudanca` |
| `origem` | `modelo`; `retorno_aceito` / `retorno_recusado` quando `gatilho = 'retorno'`; `mudanca_aceita` / `mudanca_recusada` quando `gatilho = 'mudanca'` |
| `nivel_nivelamento`, `nivel_modelo`, `nivel_vigente`, `nivel_anterior` | Níveis de 1 a 4. `nivel_vigente` é o que o app usa depois da linha; só muda por um nivelamento ou uma sugestão aceita |
| `chance_pelo_menos` | P(nível >= 1..4), com 4 casas |
| `entradas` | As 13 entradas usadas |
| `modelo_versao` | `nivel_rf_v1` |
| `motivo` | Nas respostas a uma sugestão de mudança, a frase que a pessoa viu |

Quando grava:

- **Começar, concluir, recusar e pular** gravam sempre. Repetir a mesma decisão não grava de novo.
- **Abrir a trilha (POST), refazer e desfazer** só gravam se o nível ou as chances mudaram desde a última linha.
- **Os GETs nunca gravam**, nem o de recomendações nem o de competências escolhidas.
- **Com o nível de teste** (`?nivel=` ou `nivel` no corpo, só com `FLASK_DEBUG`), nada é gravado, e `origem` sai `teste`.

## API

**`GET /api/usuarios/me/competencias`**, **`GET` e `POST /api/usuarios/me/competencias/{id}/recomendacoes`** trazem:

```json
"nivel_atual": {"id": 3, "nome": "Intermediário", "origem": "mantido", "chance_pelo_menos": [1.0, 0.77, 0.45, 0.04]},
"sugestao_retorno": null,
"sugestao_mudanca": {"nivel": {"id": 2, "nome": "Básico"}, "direcao": "descer",
                     "motivo": "Você recusou ou pulou três tarefas nos últimos 14 dias."}
```

- `origem` é `modelo` (o nível em uso é o do modelo), `mantido` (é outro: a pessoa continuou no nível, aceitou a
  volta, ou a sugestão ainda espera as 3 tarefas) ou `teste` (nível forçado). Na `feat/nivel-rf` havia `retorno` no
  lugar de `mantido`.
- `sugestao_retorno` é `{"nivel": {"id", "nome"}}` quando há sugestão de volta sem resposta.
- `sugestao_mudanca` é `{"nivel": {"id", "nome"}, "direcao": "descer" | "subir", "motivo"}` quando o modelo sugere
  mudar e a pessoa ainda não respondeu.
- `nivelamento.nivel` continua sendo o resultado do nivelamento.

**Respostas de uma sub-trilha** (concluir, recusar, pular, refazer, desfazer) mantêm o formato antigo. O campo `nivel`
é o nível em uso depois da ação. Na `feat/nivel-escolha`, elas também trazem `nivel_atual`, `sugestao_retorno` e
`sugestao_mudanca`: a ação pode ter feito o modelo sugerir outro nível.

**`POST /api/usuarios/me/competencias/{id}/nivel/retorno`** (nova), corpo `{"aceitar": true | false}`:

- `true`: o nível sugerido passa a ser o nível em uso, e as tarefas ainda não começadas são trocadas. Depois de 3
  tarefas, o modelo pode sugerir voltar ao nível de antes. (Na `feat/nivel-rf`, ela valia até 3 tarefas concluídas
  e o nível voltava sozinho.)
- `false`: nada muda. A sugestão só volta depois de outra ausência.
- **200** o mesmo que o POST das recomendações · **400** `aceitar` ausente ou não booleano · **404** competência não
  escolhida · **409** não há sugestão pendente.

**`POST /api/usuarios/me/competencias/{id}/nivel/mudanca`** (`feat/nivel-escolha`), corpo
`{"aceitar": true | false, "para": 2}`:

- `true`: o nível sugerido passa a ser o nível em uso, e as tarefas ainda não começadas são trocadas.
- `false`: o nível continua. A sugestão pode voltar depois de mais 3 tarefas.
- `para` (opcional) é o nível que a pessoa viu. Se a sugestão mudou desde então, nada é gravado (409).
- A linha gravada guarda o motivo mostrado.
- **200** o mesmo que o POST das recomendações · **400** `aceitar` não booleano ou `para` fora de 1 a 4 · **404**
  competência não escolhida · **409** não há sugestão pendente, ou ela mudou.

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
- **Na `feat/nivel-escolha`**: 90 testes, com as mesmas 8 falhas de `main` e as mesmas mensagens. Testes novos ou
  reescritos:
  - o motivo: descida por desistências, subida por nota, conclusões recentes, mudança no sentido contrário e frase
    geral (modelos de mentira, sem banco);
  - recusas "difícil" sugerem descer, o nível em uso fica, e aceitar desce, troca as tarefas e grava o motivo;
  - conclusões boas sugerem subir, e recusar mantém;
  - com um modelo fixo: a sugestão espera 3 decisões, volta 3 decisões depois de recusada, e um nivelamento novo
    define o nível; `aceitar` inválido dá 400, `para` diferente dá 409 e não grava nada;
  - a volta aceita fica, e depois de 3 conclusões o modelo sugere subir;
  - as migrações 009 e 010 rodam duas vezes, também num banco criado com o `init.sql` anterior.
- **Mesmas entradas que no treino.** `verificar_sql_nivel.py` (no protótipo) carrega 60 pessoas simuladas num
  PostgreSQL descartável, gravadas como o app grava. Confere que `nivel_entradas.py` dá as mesmas entradas que o
  treino: 5.841 interações, 75.933 valores, nenhuma diferença.
- **Rodado em localhost** com o front, em 09/12/2026.

## Para rodar localmente

```bash
python scripts/atualizar_banco_local.py   # aplica as migrações, inclusive a 009 e a 010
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
SELECT criado_em, gatilho, origem, nivel_modelo, nivel_vigente, chance_pelo_menos, motivo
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
- **Estabilidade.** O nível do modelo muda em 4,2% das interações. Na `feat/nivel-escolha`, isso vira uma sugestão,
  e a espera de 3 tarefas entre uma resposta e a sugestão seguinte limita quantas vezes a pessoa é perguntada.
- **Sugestões de dois níveis.** A sugestão é o nível do modelo, mesmo a dois níveis do atual. Se preferirem descer
  ou subir um nível por vez, basta limitar `sugestao_mudanca` a nivel ± 1 em `estimar()`.
- **O motivo descreve o modelo, não a regra da recusa.** "Recusou ou pulou" junta recusas e pulos, porque o modelo
  não usa o motivo da recusa.
- **Ainda não feito:** atualizar a seção 0 de `docs/recomendacao-tarefas.md` para o modelo novo.
