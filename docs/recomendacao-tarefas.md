# Recomendação de tarefas com random forest: o que existe e como aplicar no sistema

Referência para agentes e para a equipe. Leia antes de mexer em recomendação, nos arquivos `.joblib`
ou nas tarefas de Criatividade. As rotas da API estão em `backend-api.md` e a hierarquia
trilha → sub-trilha → tarefa em `trilhas.md` (os dois ficam na branch `feat/recom`; esta branch parte
de `release` e não os tem). Aqui, **tarefa** é a tarefa da sub-trilha, que no back-end se chama
**atividade** (`/api/atividades`). Não confunda com `POST /api/tarefas`, que são as questões do nivelamento.

Estado em 01/12/2026: o experimento foi feito e validado com **resultados simulados**. **Nada está
ligado ao app nem ao back-end.** Experimento no commit `bab7771`, branch `worktree-tarefas-rf`
(pasta `ml/tarefas_rf/`). Back-end conferido no commit `16bbbcd`.

## Estado atual: modelo e registro no back-end (01/12/2026)

As seções seguintes são o estudo original; onde divergirem, vale esta.

- **Onde está:** `ml/tarefas_rf/` (treino e export, `ml/requirements.txt`), `app/data/criatividade/` (tarefas e ranking
  exportados), `app/services/recomendador.py` (escolha e gravação), `app/routes/recomendacoes.py`.
- **Sem scikit-learn em produção:** `exportar.py` pontua os 72 casos e a API só consulta o ranking. Rode-o de novo se o modelo ou o CSV mudar.
- **Registro:** cada tarefa dada é uma linha de `recomendacao` (tarefa, nível e tempo usados, nota, regra, rodada, vaga, status,
  motivo). Linhas não são apagadas. Sem nivelamento, nível 1 e `avaliacao_id` nulo.
- **Rotas** (Swagger em `/dev`): `GET /api/usuarios/me/competencias/{id}/recomendacoes` (só lê; ver "Leitura sem gravar"),
  `POST /api/usuarios/me/competencias/{id}/recomendacoes`,
  `PATCH /api/usuarios/me/recomendacoes/{id}`, `POST /api/usuarios/me/habilidades/{id}/recomendacoes/refazer` e `.../desfazer`.
- **Instalar:** aplicar `db/migrations/006_tarefas_recomendadas.sql`, depois `flask --app run carregar-tarefas`
  (cria as 60 atividades; repetir não duplica). Sem a carga a rota devolve lista vazia e o front usa as tarefas-modelo.
- **Resultado:** concluir exige todas as respostas e a utilidade (1 a 5), gravadas na mesma transação em `execucao`,
  `execucao_questao`, `resposta_atividade` (pontos da época) e `feedback_atividade`. `data_inicio` vem da duração medida no navegador.
- **Envio que falha** (token de 15 min, rede, 5xx): o front guarda a conclusão por pessoa e reenvia antes de buscar as tarefas.
- **Tempo (02/12/2026):** vem de `perfil_usuario.tempo`, o do cadastro, convertido para as faixas do modelo
  (`ate_15_min` → 1, `15_a_45_min` → 2, `mais_45_min` → 3; quem tem 30 a 45 min fica na faixa 2). As rotas não precisam
  receber `tempo`. Quando recebem (a pessoa trocou a faixa em "Quanto tempo você tem agora?"), a faixa é gravada no perfil
  (`origem_atualizacao = 'recomendacao'`, o valor anterior vai para `historico_perfil`) e as tarefas ainda não feitas se ajustam.
  Sem perfil, vale a faixa 2 e nada é gravado. Assim a mesma conta vê as mesmas tarefas em qualquer aparelho.
- **Ainda não gravado:** a confirmação da medalha.
- **Leitura sem gravar (03/12/2026):** o `GET` da mesma rota devolve as tarefas gravadas da rodada atual no formato do POST, mais
  `desatualizada`. `planejar()` faz a parte de leitura de `preencher()` (mesma escolha e mesma regra de vencimento) e o POST só
  acrescenta a gravação, então os dois não divergem. `desatualizada` é true se o POST mudaria algo: nada gravado (primeiro acesso),
  vaga vazia que tem candidata, ou tarefa `gerada` com `nivel_usado`/`tempo_usado` diferentes do esperado para a vaga. Esses dois
  campos são a situação **usada na escolha** (nível e faixa de tempo da pessoa, menos 1 por recusa "dificil"/"tempo" na vaga), não
  o tempo que a pessoa levou (esse vai em `execucao`, pela `duracao_seg` da conclusão). O GET não trava a pessoa, não aceita `tempo`
  e não altera o perfil; `?nivel=` só vale com `FLASK_DEBUG`. O front lê pelo GET ao abrir a Home e chama o POST só se
  `desatualizada`.

## Em uma frase

Um random forest treinado para prever "a pessoa conclui a tarefa e a acha útil" escolhe a tarefa certa
da sub-trilha (nível da pessoa, tempo que cabe) com 98% de concordância com a regra usando 3.000
resultados simulados. Para aplicar, faltam as tarefas no banco, as rotas que registram o que acontece
e a decisão sobre as faixas de tempo. Antes de haver resultados reais, a própria regra serve de
recomendador.

## 1. Decisões já tomadas (usuário, 01/12/2026)

- A tarefa recomendada tem o **nível da pessoa** (nível L), não L+1.
- **Só o tempo** personaliza. Ambiente, recursos e interlocutores ficam de fora por enquanto.
- Primeiro testar nas 60 tarefas de **Criatividade** (`tarefas_criatividade.csv`), antes de integrar.

## 2. Mapa de arquivos

| Onde | O que é |
|---|---|
| `ml/tarefas_rf/README.md` | Como rodar e o que é o experimento (resumo deste documento). |
| `ml/tarefas_rf/nucleo.py` | Regra simulada, simulação, modelo (`Pipeline`), ajuste, avaliação e `ranquear`. Feito para ser copiado para o back-end. |
| `ml/tarefas_rf/treinar.py` | Roda o teste inteiro (cerca de 2 min) e grava `saida/`. `--rapido` roda em ~20 s. |
| `ml/tarefas_rf/dados/tarefas_criatividade.csv` | As 60 tarefas (cópia do arquivo do usuário). |
| `ml/tarefas_rf/saida/resultado.json` | Números do teste e o ranking das 72 situações. |
| `ml/tarefas_rf/saida/modelo_tarefas_rf.joblib` | O modelo novo (Pipeline + 200 árvores, 1,8 MB, scikit-learn 1.6.1). |
| Página dos resultados | https://claude.ai/artifact/BpUp14u4chAkSrAeDyoE7N (privada): escolha sub-trilha, nível e tempo e veja o ranking. |
| `frontend/` (raiz do checkout, **sem commit**) | Arquivos do usuário: `dataset_bom.csv`, `decision_tree.py`, `decision_tree_model.joblib`, `random_forest_model.joblib`, `tarefas_criatividade.csv`, `tarefas_criatividade.txt`. |

## 3. Os dois modelos antigos não servem para tarefas

`random_forest_model.joblib` e `decision_tree_model.joblib` (raiz do checkout) vêm do mesmo treino
(`decision_tree.py`, que apesar do nome treina um `RandomForestClassifier`) com `dataset_bom.csv`.

- **O que preveem:** `y = COMPETENCIA_ID`. As 10 classes (1 a 10) são as **competências**, não tarefas.
  O modelo responde "qual competência serve a esta pessoa". Ele recomenda uma **trilha**.
- **Entradas (19 colunas 0/1, `pd.get_dummies`):** `NÍVEL_USUARIO_1..4`, `AMBIENTE_{casa,escola,espaco_publico,trabalho}`,
  `TEMPO_{ate_15_min,15_a_30_min,30_a_60_min}`, `RECURSO_{celular,computador,nenhum,papel_e_caneta}`,
  `INTERLOCUTORES_{colega,equipe,mentor,sozinho}`. Nenhuma descreve uma tarefa ou sub-trilha.
- **Os valores não são os do app.** O cadastro e o banco usam `individual/em_aula/em_equipe/no_trabalho`,
  `ate_15_min/15_a_45_min/mais_45_min`, `nenhum/papel_ou_celular/computador`, `sozinho/com_colega/com_grupo`
  (ver `src/constants/perfil.js` e `backend-api.md`). Só `nenhum`, `computador`, `sozinho` e `ate_15_min` coincidem.
- **Falha calada:** valor desconhecido vira linha toda zero e o modelo responde mesmo assim (zeros em tudo dá classe 3).
- **O dataset parece gerado por regras, não por uso real:** 10.000 linhas = 2.500 pessoas × 4 linhas, todas as pessoas
  têm a competência 3 (Criatividade), cada pessoa tem uma competência por nível (~87%), e há pares que nunca ocorrem
  (competência 4 nunca com "sozinho"; 9 nunca com 15 a 30 min; 8 nunca com 30 a 60 min; 9 e 10 nunca com "colega").
  O modelo acerta ~90% no seu teste (divisão aleatória de 10%), contra 25% de sempre responder "3".
- **Uso possível, não implementado:** sugerir competências na tela `/competencias`. Pede trocar os valores do CSV pelos do
  app e treinar de novo, e o nível não existe antes do nivelamento (rodar para os níveis 1 a 4 e tirar a média).

## 4. As tarefas de Criatividade (`tarefas_criatividade.csv`)

Separador `;`, codificação UTF-8 **com BOM** (`encoding="utf-8-sig"`), **uma linha por questão** (199 linhas, 23 colunas):
`id_tarefa; competencia; cod_habilidade; habilidade; nivel; nivel_descricao; tempo_disponivel; titulo; tipo_tarefa; objetivo;
instrucao; num_questao; enunciado; alternativa_A..D; pontos_A..D; pontuacao_max_questao; pontuacao_max_tarefa`.
O `.txt` tem o mesmo conteúdo legível e diz que cada tarefa termina com a avaliação "Esta tarefa foi útil para
desenvolver esta habilidade" (esse é o rótulo natural, ver seção 6.5).

- **60 tarefas**, 6 habilidades (H1 a H6) × 10. Cada tarefa tem 3 questões (41) ou 4 (19) de múltipla escolha, 4 alternativas
  pontuadas de 0 a 3. Máximo da tarefa: 9 ou 12.
- **Nível 1 a 4:** 14, 16, 17 e 13 tarefas. `nivel_descricao` é "Abaixo do básico, Básico, Adequado, Avançado"; no banco os níveis
  são "Iniciante, Básico, Intermediário, Avançado". Os números 1 a 4 coincidem.
- **Tempo:** "5 a 15 min" (20), "15 a 30 min" (21), "30 a 60 min" (19).
- **Tipo:** Cenário situacional (21), Prática real + autoavaliação (19), Simulação (6), Exercício estruturado (6),
  Exercício criativo + autoavaliação (6), Reflexão guiada (2).
- **Não há** colunas de ambiente, recursos ou interlocutores.
- **O arquivo é uma grade:** das 72 combinações (6 habilidades × 4 níveis × 3 tempos), **58 têm exatamente uma tarefa,
  13 não têm nenhuma e 1 tem duas** (H5, nível 1, 5 a 15 min). Por habilidade e nível há só 2 ou 3 tarefas no total.
  Escolher por nível e tempo é, portanto, quase uma consulta a tabela.
- **Códigos das habilidades:** H1 a H6 não seguem a ordem do banco. Por nome, na competência 3:
  H1 → habilidade 13, H2 → 11, H3 → 12, H4 → 16, H5 → 14, H6 → 15. A ordem do banco (`ordem`, que também é a ordem em
  que as sub-trilhas abrem na Home) é H2, H3, H1, H5, H6, H4.
- **Provavelmente 6 das 60 são as questões de nivelamento** (README do back-end: 60 vetores, 54 vinculados a `atividade`,
  6 do "lote de nivelamento" sem vínculo). Não confirmado. Se for isso, essas 6 não devem ser recomendadas como prática.

## 5. O modelo novo

### 5.1 O que ele prevê
A chance de **a pessoa concluir a tarefa e achá-la útil**, para cada par (pessoa, tarefa). Para recomendar, pontua as
tarefas da sub-trilha e pega a de maior nota (`ranquear`). Ao contrário do modelo antigo, dá um ranking de verdade.

### 5.2 Entradas (`nucleo.colunas`)
`nivel_usuario`, `tempo_usuario` (1 a 3), `nivel_tarefa`, `tempo_tarefa` (1 a 3), `dif_nivel = nivel_tarefa − nivel_usuario`,
`dif_tempo = tempo_tarefa − tempo_usuario`, `cod_habilidade` e `tipo_tarefa` (as duas últimas em one-hot).
Tempo: 1 = "5 a 15 min", 2 = "15 a 30 min", 3 = "30 a 60 min" (`TEMPO_ORDEM`; valores de API em `TEMPO_VALOR`:
`ate_15_min`, `15_a_30_min`, `30_a_60_min`). As colunas de diferença são decisivas: sem elas o modelo precisa de ~3 vezes mais dados.

### 5.3 A regra simulada (suposições, não dados)
Ainda não há resultados reais. Cada resultado é sorteado com chance `0,05 + 0,90 × aderência` (`nucleo.aderencia`):

- Nível: igual ao da pessoa pesa 1,0; um nível de diferença 0,35; dois 0,10; três 0,03.
- Tempo: tarefa **mais longa** que o tempo da pessoa não cabe (limite duro) e pesa 0,05; uma faixa mais curta pesa 0,6; duas, 0,4.
- A aderência é o produto dos dois pesos.

Efeito nas 13 combinações sem tarefa exata: o modelo escolhe o mesmo nível com o maior tempo que cabe, ou desce um nível
quando nada do nível certo cabe no tempo (ex.: pessoa de nível 4 com 5 a 15 min recebe uma tarefa de nível 3 de 5 a 15 min).

### 5.4 Como é treinado (`treinar.py`, `nucleo.ajustar`)
`Pipeline`: `ColumnTransformer` (numéricas direto; `OneHotEncoder(categories=<catálogo>, handle_unknown="error")`) + `RandomForestClassifier`
(200 árvores). O vocabulário das colunas categóricas vem do **catálogo** (`vocabulario`), não da amostra de treino, e valor fora
do catálogo dá erro. O tamanho mínimo da folha (1, 5, 20 ou 50) é escolhido pelo erro out-of-bag **só com os dados de
treino**, como será com dados reais. Sementes fixas: o treino é reproduzível.

### 5.5 Resultados (simulados)
Acerto = parcela das 72 situações em que o modelo escolhe uma tarefa com a melhor chance segundo a regra (ao acaso: 10%).

| Resultados no treino | 100 | 300 | 1.000 | 3.000 | 10.000 | 30.000 |
|---|---|---|---|---|---|---|
| com as diferenças | 64% | 85% | 90% | **98%** | 100% | 100% |
| só nível e tempo (sem diferenças) | 16% | 41% | 59% | 79% | 94% | 100% |

- **Tarefas nunca vistas** (30% fora do treino, 3.000 resultados, 20 repetições): acerto 93% com as diferenças
  (81% sem), contra 35% ao acaso. Dá para acrescentar tarefas novas sem recomeçar do zero.
- **Se a regra estiver errada** (cenário em que as pessoas se dão melhor com o nível abaixo): a regra fixa acerta 33%; o
  modelo treinado com o que acontece chega a 85% com 300 resultados, 90% com 1.000 e 97% com 3.000.
- Importância das variáveis: `dif_nivel` 0,39, `dif_tempo` 0,25; `tipo_tarefa` e `cod_habilidade` (que a regra ignora) ~0,05 e 0,03.

### 5.6 O que o teste prova e o que não prova
- Prova: o pipeline funciona de ponta a ponta, o modelo aprende a regra, generaliza para tarefas novas e o erro de valor desconhecido funciona.
- **Não prova** que a regra seja boa pedagogicamente: os resultados vêm de pesos escritos por nós.
- Com só nível e tempo e uma tarefa por combinação, **uma tabela de consulta escolhe igual**. O modelo passa a valer a
  pena quando (a) a realidade fugir da regra, (b) houver várias tarefas por combinação e (c) houver mais atributos (ambiente,
  recursos, interlocutores).
- Pessoas reais variam mais que a simulação: os 3.000 resultados (~500 sub-trilhas concluídas, 6 tarefas cada) são um mínimo.

## 6. Como aplicar no sistema real

### 6.0 Ordem recomendada
1. Carregar as tarefas no banco e resolver as faixas de tempo (6.1 e 6.2).
2. Rotas de recomendação, execução e feedback, com a **regra** como recomendador e um pouco de exploração (6.3 e 6.4).
3. Ligar o front (6.6).
4. Juntar resultados reais, treinar o modelo com eles, comparar com a regra e só então trocar (6.5).

### 6.1 Carregar as tarefas no banco (CSV → `POST /api/atividades`)
O banco publicado não tem as atividades de Criatividade (o `db/init.sql` não traz nenhuma, e os SQLs de carga citados no README do
back-end não estão no repositório). Mapeamento de uma tarefa (agrupe as linhas do CSV por `id_tarefa`):

| Campo da atividade | Vem de |
|---|---|
| `nome` (≤ 200) | `titulo` |
| `descricao` | `objetivo` |
| `competencia_id` | 3 |
| `habilidade_id` | `cod_habilidade` pelo mapa da seção 4 (H1 → 13, H2 → 11, H3 → 12, H4 → 16, H5 → 14, H6 → 15) |
| `dificuldade` | `nivel` (1 a 4 = id do nível) |
| `tempo` (texto livre, ≤ 30 caracteres) | a faixa em valor de API (`ate_15_min`, `15_a_30_min`, `30_a_60_min`); ver 6.2 |
| `duracao_min` (obrigatório) | o CSV só tem faixas. Escolha um minuto por faixa (o formulário admin usa 15, 30 e 60). O modelo usa a faixa, não os minutos. |
| `ambiente`, `recursos`, `interlocutores` | omitir (viram `"qualquer"`) |
| `questoes[].ordem`, `enunciado`, `instrucoes` | `num_questao`, `enunciado`, `instrucao` |
| `questoes[].alternativas[]` | `ordem` 1 a 4 = A a D; `texto` = `alternativa_X`; `pontuacao` = `pontos_X` (0 a 3) |

Sem lugar no `atividade` hoje: o **código** (`CRI-H1-T01`) e o **tipo da tarefa**. O código é a chave estável da tarefa (e
provavelmente a de `atividade_embedding.codigo_origem`); sugestão: coluna `codigo` única em `atividade`. Para o tipo: coluna nova, ou
treinar sem ele (`CATEGORICAS = ["cod_habilidade"]`), o que não custa nada na simulação. Exclua do pool as 6 questões de nivelamento, se
forem as do lote. **Não grave na API do Render** para testar: use um banco local (`scripts/testar_banco_local.py` do back-end cria um descartável).

### 6.2 Entradas da pessoa e o conflito das faixas de tempo
- **Nível:** `progresso_usuario.nivel_atual` da competência (definido ao concluir o nivelamento; é o `nivelamento.nivel.id` de
  `GET /api/usuarios/me/competencias`). Sem nivelamento não há linha; `trilhas.md` trata isso como nível 1.
- **Tempo:** `perfil_usuario.tempo`, que só aceita `ate_15_min`, `15_a_45_min`, `mais_45_min`. **O modelo e as tarefas usam
  outras faixas** (5 a 15, 15 a 30, 30 a 60 min). Duas saídas:
  1. **Recomendada:** alinhar tudo às 3 faixas do modelo: `src/constants/perfil.js`, `OPCOES_TEMPO` em `src/constants/atividade.js` e o
     CHECK de `perfil_usuario` no banco publicado (não está no SQL do repositório; precisa do dono do back-end). Perfis antigos:
     `15_a_45_min` → `15_a_30_min` e `mais_45_min` → `30_a_60_min`.
  2. **Paliativo no código:** `ate_15_min` → 1, `15_a_45_min` → 2, `mais_45_min` → 3. Perde informação: quem tem 30 a 45 min é tratado como 15 a 30.

### 6.3 Back-end: serviço e rota
- **Dependências:** `scikit-learn==1.6.1`, `joblib` e **`pandas`** (o `Pipeline` recebe um `DataFrame` com colunas nomeadas). Medi ~194 MB de
  memória carregando o modelo antigo de 20 MB com pandas e scikit-learn; o plano gratuito do Render tem 512 MB, então mantenha poucos
  workers. O arquivo `.joblib` deve ir **no repositório** (o disco do Render é refeito a cada deploy). `joblib.load` executa código:
  só carregue arquivos que a equipe treinou.
- **Serviço** `app/services/recomendador.py`: copiar de `nucleo.py` `criar_modelo`, `vocabulario`, `adicionar_dif`, `nota`, `ranquear` e
  `aderencia`. `carregar_tarefas` (que lê o CSV) vira uma consulta às atividades da habilidade. Carregar o modelo uma vez, na subida.
- **Rota proposta** `POST /api/usuarios/me/habilidades/{habilidade_id}/recomendacao`:
  1. A habilidade existe e a competência dela está escolhida e ativa para a pessoa (senão 404, como no nivelamento).
  2. `avaliacao_id` = `progresso_usuario.avaliacao_id` da pessoa naquela competência. Sem nivelamento, **409** (ver restrições abaixo).
  3. Nível e tempo da pessoa (6.2). Se já existe recomendação aberta (`gerada`, `aceita` ou `em_andamento`) para a habilidade, devolve a mesma.
  4. Candidatas = atividades da habilidade, menos as já recomendadas àquela pessoa na mesma avaliação e menos as do nivelamento.
  5. Sem candidatas: 404 ou 409 "sem atividades" (o front mantém os modelos de tarefa atuais).
  6. Pontua, escolhe, grava `recomendacao` (`status='gerada'`, `competencia_id`, `avaliacao_id`, `regra_usada`) e devolve a atividade como
     `GET /api/atividades/{id}` devolveria a uma pessoa `usuario` (sem pontuações).
  7. Valor desconhecido no modelo (`ValueError`) vira 409/422 com mensagem, nunca 500.
- **Rotas que ainda faltam** (sem elas não há dado para aprender): aceitar/recusar a recomendação com motivo, iniciar execução, gravar
  respostas, concluir, feedback de 1 a 5 e `GET` de progresso. Ver "O que a API ainda não tem" em `backend-api.md`.
- **Restrições da tabela `recomendacao`** que afetam o desenho:
  - `avaliacao_id` é **NOT NULL**: só dá para recomendar a quem tem uma avaliação (nivelamento) naquela competência. O nivelamento
    ainda devolve 409 em todo banco novo (nenhuma questão cadastrada). Opções: exigir o nivelamento, ou tornar a coluna opcional.
  - O índice único `uq_recomendacao_avulsa (usuario_id, atividade_id, avaliacao_id)` impede recomendar a mesma atividade duas vezes
    na mesma avaliação (inclusive as recusadas). Refazer uma sub-trilha pede outra avaliação (a reavaliação ainda não tem rota) ou outras tarefas.
  - `trilha_atividade` é uma lista **fixa** por versão publicada; se a recomendação ficar presa a uma trilha, não há o que escolher. Use
    recomendações avulsas (sem `usuario_trilha_id`), ou uma trilha cuja lista seja um conjunto maior que o que cada pessoa faz.
  - O token JWT dura 15 minutos e não há refresh; uma tarefa de 15 a 60 minutos pode estourar o token antes de enviar as respostas.

### 6.4 Fase 1: a regra recomenda e tudo é registrado
Enquanto não há resultados reais, use `aderencia` como nota (sem scikit-learn) e grave `regra_usada = "regra_nivel_tempo_v1"`. Em uma parte das
vezes (sugestão: 20 a 30%, decisão em aberto) escolha uma candidata ao acaso e grave `regra_usada = "exploracao_v1"`. Sem exploração, o modelo
treinado depois só conhece o que a regra escolheu e não aprende nada sobre as demais tarefas. A mesma `aderencia` é o plano B se o modelo falhar.

### 6.5 Fase 2: treinar com dados reais
- **Linha de treino:** uma por `recomendacao` que chegou a uma decisão, com as entradas **da época da recomendação** (nível e tempo; o
  perfil muda e o trigger grava o passado em `historico_perfil`).
- **Rótulo sugerido:** 1 se `execucao.status = 'concluida'` e `feedback_atividade.avaliacao_likert >= 4`; 0 para tarefa recusada, cancelada ou com
  nota ≤ 3. Decida se recusa conta como 0 (o motivo "tempo" aponta uma faixa errada, não uma tarefa ruim).
- **No código:** troque `simular(...)` por uma consulta com as mesmas colunas e rode `ajustar`. O resto (Pipeline, vocabulário, avaliação) não muda.
- **Avaliar:** separar por tempo (treinar no passado, testar no futuro) e comparar com a regra **só nas linhas de exploração**, onde a escolha
  não dependeu da regra. Só troque a regra pelo modelo se ele ganhar nessas linhas.
- Esperar mais de 3.000 resultados: a simulação é mais limpa que pessoas reais.

### 6.6 Front
- Novo `src/services/recomendacoes.js` (rota acima) e, depois, execução e feedback.
- `src/data/trilhas.js`: um mapeador atividade → `etapa` (formato em `trilhas.md`). As telas leem tudo do objeto. Manter `tarefasPara` como reserva
  quando a rota responder 404 ou 409.
- Buscar a próxima recomendação ao abrir a sub-trilha e depois de cada tarefa concluída.
- Recusa (`EtapaCartao`): enviar o motivo e pedir outra recomendação em vez de oferecer o texto `reduzida`. Os motivos viram filtros:
  "tempo" → faixa menor, "difícil" → nível menor, "recursos" → sem recursos.
- Novo passo de avaliação de 1 a 5 ("Esta tarefa foi útil...") no fim da tarefa. A autoavaliação 1 a 4 atual avalia a pessoa, não a tarefa.
- `src/services/rastreio.js`: `enviar()` ainda só escreve no console; os eventos (`etapa_recusada`, `etapa_concluida`, `missao_refeita`) são
  bons sinais, mas o aprendizado deve usar os registros estruturados das rotas.
- **Descompasso de formato:** a Home assume 6 etapas fixas por sub-trilha (partida, entender, guiada, contexto, desafio, reflexão, com
  autoavaliação 1 a 4). As tarefas do CSV são **questionários de 3 a 4 questões** com nota 0 a 3, e há só **2 ou 3 por nível em cada habilidade**.
  Com nível L e 6 tarefas por sub-trilha, as últimas escolhas sairiam do nível. Decisão de produto em aberto (seção 7).

### 6.7 Como conferir
- `python ml/tarefas_rf/treinar.py --rapido` roda (~20 s). Completo: ~2 min; `saida/resultado.json` deve repetir os números da seção 5.5.
- O modelo final concorda com a regra nas 72 situações (100%). Na integração, repita essa comparação com a função `ranquear` no back-end.
- Valor de habilidade, nível ou tempo inválido deve dar erro claro (`ranquear` já valida), e tipo de tarefa novo deve falhar em vez de responder.
- Testes de rota com o banco descartável do back-end (`tests/`, `scripts/testar_banco_local.py`), com atividades carregadas do CSV.

## 7. Decisões em aberto

1. Faixas de tempo: alinhar cadastro, banco e formulário admin às do modelo, ou converter com perda (6.2).
2. Sem nivelamento: exigir antes de recomendar, ou tornar `recomendacao.avaliacao_id` opcional (6.3).
3. Tamanho da sub-trilha: o catálogo tem 10 tarefas por habilidade e 2 ou 3 por nível. Seis tarefas no nível L não existem.
4. Como as tarefas-questionário convivem com as 6 etapas atuais da Home (6.6).
5. Quanta exploração na fase 1 (6.4) e o que conta como rótulo 1 na fase 2 (6.5).
6. As 6 tarefas de nivelamento ficam fora do pool? (seção 4)
7. Coluna `codigo` e coluna de tipo em `atividade` (6.1).
8. Se a regra de nível/tempo é a certa: os pesos de `nucleo.py` são suposições.

## 8. Armadilhas

- As classes dos modelos antigos são competências. Não use `random_forest_model.joblib` para escolher tarefas.
- O arquivo `decision_tree.py` treina um random forest, e o `df_bootstrap` que ele cria nunca é usado.
- scikit-learn: os modelos foram salvos com 1.6.1. Carregar com outra versão avisa (testei com 1.9.1) e pode quebrar. Fixe a versão.
- O CSV de tarefas tem BOM e `;`. Sem `encoding="utf-8-sig"` a primeira coluna vira `﻿id_tarefa`.
- H1 a H6 não seguem a ordem do banco (seção 4). Mapeie por nome.
- "Reflexão guiada" tem só 2 tarefas: se o vocabulário vier da amostra de treino, o modelo recusa esse tipo quando ele não cai no treino.
  Por isso o vocabulário vem do catálogo.
- Não ajuste hiperparâmetros contra a "resposta verdadeira": com dados reais ela não existe. Use o erro out-of-bag (`ajustar`).
- Nunca grave dados de teste na API do Render (banco compartilhado da equipe).

## 9. Como reproduzir

```bash
python -m venv venv && venv/bin/pip install "scikit-learn==1.6.1" pandas joblib
venv/bin/python ml/tarefas_rf/treinar.py            # ~2 min; grava ml/tarefas_rf/saida/
```
Para trocar a regra, edite os pesos no topo de `ml/tarefas_rf/nucleo.py` e rode de novo. Para uma escolha, em Python:
`nucleo.ranquear(joblib.load("ml/tarefas_rf/saida/modelo_tarefas_rf.joblib"), tarefas, nivel, tempo, "H1")`.
