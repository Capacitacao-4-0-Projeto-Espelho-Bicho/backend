# Banco e modelos

A aplicação usa explicitamente o schema `capacitacao` nos 25 modelos SQLAlchemy.
`db/init.sql` é a fonte da instalação inicial, incluindo índices, dados de referência
 e o trigger de histórico. Não use `db.create_all()` para substituir a instalação:
 o trigger e os dados de referência são definidos no SQL.

## Instalação nova

O Docker Compose monta `db/init.sql` na inicialização do PostgreSQL. Isso só é
executado automaticamente quando o volume de dados está vazio.

## Atualização do banco local existente

Com o PostgreSQL em execução e as variáveis `POSTGRES_*` no `.env`:

```bash
venv/bin/python scripts/atualizar_banco_local.py
```

O script aceita apenas host local, instala o SQL em uma transação e copia as
contas de `public.usuario`, mantendo IDs e hashes de senha. Normaliza os emails
e copia os perfis antigos, tanto de colunas em `usuario` como de `perfil_usuario`.
Uma falha reverte toda a instalação. Se `capacitacao` já existir, aplica as migrações incrementais de
`db/migrations` na mesma transação, preservando os dados. As migrações atuais
são idempotentes e podem ser executadas novamente.

As tabelas antigas permanecem intactas em `public`. Conteúdo antigo de atividades,
recomendações e execuções não é convertido: a nova estrutura exige habilidade,
nível e avaliação de origem. Esse conteúdo precisa de um mapeamento específico
antes de ser transferido. O catálogo novo vem da carga inicial do SQL.

A autenticação usa `senha_hash`, recusa contas inativas e registra
`ultimo_login_em` em um login válido. Cadastro e login normalizam o email.
Os contratos de `/api/auth/register` e `/api/auth/login` continuam recebendo `senha`.

## Verificação

```bash
venv/bin/python test_models.py
venv/bin/python scripts/testar_banco_local.py
```

O segundo comando exige permissão para criar uma base no PostgreSQL local.
Ele cria uma base descartável, executa `init.sql`, roda os testes de integração
e remove a base ao terminar. As tabelas do banco da aplicação não são usadas.
Também é possível executar os testes contra uma base descartável já instalada:

```bash
TEST_DATABASE_URL='postgresql+psycopg2://usuario:senha@localhost/base_testes' venv/bin/python -m unittest discover -s tests -v
```

## Perfis e atividades

As contas novas e existentes recebem o papel `usuario`. O cadastro público não
permite escolher privilégios. O campo `papel` aceita `usuario`, `gestor` e `admin`.

| Operação | usuario | gestor | admin |
|---|---|---|---|
| Listar e consultar atividades | Sim | Sim | Sim |
| Ver pontuações e justificativas das alternativas | Não | Sim | Sim |
| Cadastrar atividades completas | Não | Sim | Sim |
| Alterar papéis de usuários pela API | Não | Não | Sim |

Depois de aplicar a atualização do banco, use o terminal do servidor para
promover uma conta existente e estabelecer o primeiro administrador:

```bash
venv/bin/flask --app run definir-perfil seu-email@example.com admin
```

O comando exige acesso ao ambiente do servidor e usa a conexão da aplicação
(`DATABASE_URL`, quando definida, tem prioridade). Nenhuma conta é promovida
automaticamente. Para testes locais, confira a configuração antes de executar.

Com um token de admin, também é possível usar
`PATCH /api/usuarios/<id>/papel` com `{"papel": "gestor"}`. As permissões destas
rotas são lidas do banco a cada chamada, sem confiar em papéis antigos no token.

As rotas `POST /api/atividades`, `GET /api/atividades` e
`GET /api/atividades/<id>` estão documentadas no Swagger em `/dev`, incluindo
um exemplo completo para criação. A listagem aceita os filtros opcionais
`competencia_id`, `habilidade_id` e `dificuldade`.

O cadastro exige ao menos uma questão e duas alternativas por questão,
pontuação explícita entre 0 e 99999.99 com até duas casas decimais, e ordens
positivas e únicas em cada conjunto. A habilidade deve pertencer à competência,
e a dificuldade deve existir no catálogo de níveis. O contexto omitido usa
`qualquer`. Qualquer falha reverte atividade, questões e alternativas juntas.

## Questões de nivelamento

`POST /api/tarefas` permite que gestor e admin cadastrem uma questão de
nivelamento e suas alternativas na mesma transação. A rota exige JWT e está
no grupo **Nivelamento** do Swagger `/dev`, com exemplo completo.

Campos obrigatórios: `habilidade_id`, `nivel_id`, `enunciado`, `ordem` e
`alternativas`. Cada alternativa exige `texto`, `ordem` e `pontuacao`.
A competência é determinada pela habilidade; habilidade e nível devem existir.
São aceitas de duas a cinco alternativas, com ordens únicas entre 1 e 5,
pontuações de 0 a 99999.99 e até duas casas decimais. A ordem da questão é
positiva; não é exigida exclusividade entre questões, pois o schema não define
esse agrupamento. `instrucoes` e `justificativa` são opcionais;
`tempo_estimado_min` é positivo e usa 15 quando omitido.

A resposta `201` inclui a questão, as alternativas ordenadas e seus IDs,
pontuações e justificativas, para conferência editorial. Dados inválidos retornam
`400`; conflito de integridade retorna `409`. Ambos preservam a atomicidade:
nenhuma parte da questão fica gravada. Usuários comuns recebem `403`.

Essa rota alimenta `tarefa`/`alternativa`, usadas no nivelamento, e não
`atividade`/`atividade_questao`, usadas nas atividades de desenvolvimento.
Não exige migração: as tabelas já fazem parte de `init.sql`. O fluxo de resposta e conclusão está descrito na próxima seção.

## Competências escolhidas e início de nivelamento

Todas as rotas abaixo exigem JWT e uma conta ativa (`usuario`, `gestor` ou
`admin`), e operam exclusivamente sobre o usuário identificado pelo token.
Estão documentadas no grupo **Meu nivelamento** do Swagger `/dev`.

1. `PUT /api/usuarios/me/competencias` recebe `{"competencia_ids": [5, 10]}`.
   A lista representa a seleção completa: IDs inexistentes, inválidos ou
   repetidos retornam `400` sem mudar a seleção. `[]` desativa todas as escolhas.
   Itens removidos ficam inativos; avaliações e resultados anteriores permanecem.
2. `GET /api/usuarios/me/competencias` lista as escolhas ativas com nome,
   descrição e `nivelamento`: `status`, `avaliacao_id` e `nivel`.
   O status é `pendente`, `em_andamento` ou `concluida`. Sem avaliação, ou
   após cancelamento, `avaliacao_id` e `nivel` são nulos. Uma avaliação concluída
   pode retornar o nível obtido em `nivel` (`id` e `nome`).
3. `POST /api/usuarios/me/competencias/<id>/nivelamento` não exige corpo.
   Inicia uma avaliação (`201`) ou retoma a aberta (`200`), retornando
   `avaliacao_id`, `competencia_id`, `status` e `questoes` com alternativas.
   Pontuações, justificativas e nível atribuído à questão não são expostos.

Cada tentativa nova inclui uma questão por habilidade da competência. O serviço
escolhe a primeira questão completa pela ordem cadastrada, usando o ID como
desempate. Todas as habilidades precisam ter uma questão com pelo menos duas
alternativas. O conjunto e o máximo de pontos por questão ficam registrados em
`avaliacao_tarefa`. A retomada usa a seleção gravada, inclusive para avaliações
abertas antes dessa regra.

Competência não selecionada ou inativa retorna `404`. Sem questões completas,
com máximo total zero, com nivelamento já concluído ou com reavaliação em
andamento, retorna `409`. Cada questão precisa de pelo menos duas alternativas.
O máximo de cada questão é a maior pontuação de suas alternativas; o total
precisa ser positivo. Qualquer falha reverte a criação completa da avaliação.
Seleção e início usam o mesmo bloqueio por usuário para coordenar chamadas
concorrentes, além do índice que impede duas avaliações abertas por competência.

Para salvar uma escolha, use
`PUT /api/usuarios/me/nivelamentos/{avaliacao_id}/questoes/{tarefa_id}/resposta`
com `{"alternativa_id": 1}`, usando os IDs retornados ao abrir a avaliação.
A resposta pode ser alterada enquanto a avaliação estiver aberta. A retomada
inclui `alternativa_escolhida_id` nas questões já respondidas.

Depois de responder tudo, chame
`POST /api/usuarios/me/nivelamentos/{avaliacao_id}/concluir` sem corpo.
O servidor soma os pontos salvos, divide pelo máximo da tentativa, arredonda
o percentual a duas casas e aplica a faixa cadastrada no nível. O resultado
e o progresso são gravados na mesma transação. A conclusão pode ser repetida
para consultar o resultado. A reavaliação ainda não tem rota.

## Roteiro manual por perfil

Veja [os fluxos completos de usuário, gestor e admin](../docs/fluxos-testes.md),
com preparação, exemplos de JSON, permissões, isolamento e resultados esperados.

## Trilhas de desenvolvimento

`trilha` guarda uma versão da transição entre níveis consecutivos de uma
competência. Os campos `nivel_origem_ordem` e `nivel_destino_ordem` referenciam
a ordem do catálogo de níveis. Cadastre a versão como rascunho, adicione em
`trilha_atividade` as atividades da mesma competência e ordens distintas, e
publique com `UPDATE capacitacao.trilha SET publicada = true WHERE id = ...`.
A publicação congela a versão e a lista ordenada de atividades. Para mudar
essa lista, cadastre outra versão. As questões continuam no catálogo de
atividades e o fluxo deve registrar o conjunto em `execucao_questao`.

`usuario_trilha` guarda uma tentativa de uma versão publicada. A recomendação
de cada atividade aponta para essa tentativa, e suas execuções e respostas
usam as tabelas já existentes. A primeira questão sem resposta, na ordem da
trilha e da atividade, determina a retomada. Ainda faltam os endpoints para
criar a tentativa e suas execuções, receber respostas e aplicar a regra de
promoção. Concluir uma tentativa no banco não altera automaticamente o nível.

### Aplicar e testar

No banco existente, aplique apenas `db/migrations/002_trilhas.sql` dentro
de uma transação. O instalador local já carrega as migrações em uma transação.
No editor SQL do Neon, coloque `BEGIN;` antes do conteúdo da migração e
`COMMIT;` depois. O script `recriar_neon.sql` é destinado à recriação total dos
schemas e remove os dados existentes.

Com o `psql` e uma URL para o banco de testes:

```bash
psql -X --single-transaction -v ON_ERROR_STOP=1 "$DATABASE_URL" -f db/migrations/002_trilhas.sql
psql -X -v ON_ERROR_STOP=1 "$DATABASE_URL" -f scripts/testar_trilhas.sql
venv/bin/python test_models.py
```

No Neon, também é possível colar e executar todo o conteúdo de
`scripts/testar_trilhas.sql` de uma vez, depois da migração. O resultado esperado
é o aviso de sucesso de publicação, tentativa única, resposta e retomada na
segunda questão. O `ROLLBACK` remove os registros criados pelo teste. Como em
qualquer inserção revertida no PostgreSQL, as sequências de IDs podem avançar.


## Remoção dos questionários gerais

Em bancos existentes, aplique `db/migrations/003_remover_questionarios.sql`
em uma transação. A migração remove as cinco tabelas de questionários gerais e
seus dados. A opção `RESTRICT` faz a migração falhar se houver dependências
externas. No Neon, execute o conteúdo entre `BEGIN;` e `COMMIT;`.


## Embeddings de atividades

Em bancos existentes, aplique `db/migrations/004_atividade_embedding.sql`.
Depois de aplicar a migração e carregar `output/sql/criatividade_atividades.sql`,
execute `output/sql/criatividade_embeddings.sql`. A carga registra 60 vetores
de 768 componentes, um por código e versão da fonte. Ela pode ser repetida
para vincular atividades importadas depois. Os seis códigos do lote de
nivelamento ficam sem vínculo com `atividade`. `versao_fonte` identifica
o arquivo de origem. O CSV não identifica o modelo que gerou os vetores.

Para conferir a carga:

```sql
SELECT count(*) AS vetores, count(atividade_id) AS vinculados
FROM capacitacao.atividade_embedding
WHERE versao_fonte = 'v2_tarefas_embeddings';
```

Com o catálogo de criatividade carregado, o esperado é 60 vetores e 54
vínculos.

## Início das práticas e ordem das competências

Em um banco local existente, aplique a migração
[008_inicio_pratica_e_prioridade.sql](migrations/008_inicio_pratica_e_prioridade.sql).
Os scripts de instalação nova já incluem as colunas. A migração recupera os
horários de início que já estavam em `execucao`. A seleção anterior à migração
mantém a ordem por ID até o próximo PUT, pois a ordem original não era gravada.

No Swagger em `/dev`, autorize com o token da sua conta de teste e siga este fluxo.

1. Envie `{"competencia_ids":[3,1,2]}` no PUT de competências. Confira que
   o PUT e o GET retornam as três na mesma ordem.
2. Em uma competência com práticas, gere as recomendações com o POST e guarde
   o `id` de uma tarefa. Faça o PATCH da recomendação com
   `{"status":"em_andamento"}`. O backend registra o início no horário do servidor.
3. Faça login de novo na mesma conta e consulte o GET de recomendações.
   Confirme o mesmo ID, status e `data_inicio` em UTC. Um segundo PATCH de início
   usa a mesma data. Ao concluir, a execução reaproveita essa data.
4. Para testar o nivelamento de Pensamento Crítico, execute
   [a carga local de perguntas](seeds/nivelamento_pensamento_critico.sql),
   selecione a competência 1 e chame seu POST de nivelamento. Um banco com
   o catálogo padrão deve retornar seis questões, uma por habilidade.
   Revise o conteúdo e a pontuação antes de usar a carga em produção.

Use [auditar_catalogo.sql](../scripts/auditar_catalogo.sql) para verificar a
cobertura. O relatório lista a questão de nivelamento que seria usada e a
quantidade de práticas elegíveis por habilidade e por dificuldade. Zero
significa que não há prática para aquela combinação. De um a dois, há
tarefas disponíveis, mas o catálogo ainda não preenche as três vagas.
