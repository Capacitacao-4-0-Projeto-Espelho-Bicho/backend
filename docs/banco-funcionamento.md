# Funcionamento do banco de capacitação

A aplicação implementa cadastro, login, catálogo, seleção de competências, abertura e retomada do nivelamento e cadastro e consulta de atividades. O esquema também prevê o envio de respostas, o cálculo do nível, as recomendações e a execução das atividades. Esses fluxos ainda não têm rotas no backend atual.

O [diagrama ER](banco-er.md) cobre as 24 tabelas do schema `capacitacao`. A referência estrutural é [recriar_neon.sql](../output/sql/recriar_neon.sql), que tem a mesma instalação de [db/init.sql](../db/init.sql). O script do Neon começa removendo os schemas `public` e `capacitacao` com `CASCADE`, eliminando também as contas e dados existentes nesses schemas. Ele repõe apenas o catálogo inicial. A versão efetivamente implantada e a população das tabelas não foram verificadas neste levantamento.

## 1. Cadastro, login e perfil

- `POST /api/auth/register` recebe nome, e-mail, senha e os quatro campos de contexto. O serviço normaliza o e-mail, gera o hash da senha e cria `usuario` e `perfil_usuario` na mesma transação. Contas públicas recebem papel `usuario`. O banco garante a unicidade do e-mail normalizado e limita o perfil a um por conta. [Serviço de autenticação](../app/services/auth_service.py)
- `POST /api/auth/login` valida a senha e a situação da conta, atualiza `ultimo_login_em` e devolve um JWT. Nas rotas protegidas por papel, o backend lê a conta atual do banco. Um admin pode mudar o papel em `PATCH /api/usuarios/{id}/papel`. [Autorização](../app/services/autorizacao.py) · [Rota de papéis](../app/routes/usuarios.py)
- `perfil_usuario` guarda ambiente, tempo, recursos e interlocutores. Em uma atualização que altere algum desses quatro campos, o trigger grava os valores anteriores em `historico_perfil` e atualiza o timestamp do perfil. O cadastro inicial não gera histórico. O backend atual ainda não oferece uma rota de edição de perfil. [Trigger do perfil](../output/sql/recriar_neon.sql)

## 2. Catálogo e escolha de competências

O catálogo inicial tem 10 competências, 46 habilidades e quatro níveis. Uma competência pode ter várias habilidades. A ordem de cada habilidade é única dentro de sua competência. As rotas `GET /api/competencias`, `GET /api/competencias/{id}/habilidades` e `GET /api/niveis` consultam esse catálogo. [Dados iniciais](../output/sql/recriar_neon.sql) · [Rotas do catálogo](../app/routes/catalogo.py)

| Nível | Faixa percentual cadastrada |
|---|---|
| Iniciante | 0,00 a 25,00 |
| Básico | 25,01 a 50,00 |
| Intermediário | 50,01 a 75,00 |
| Avançado | 75,01 a 100,00 |

Em `PUT /api/usuarios/me/competencias`, o usuário envia a lista completa de IDs selecionados. A tabela `usuario_competencia` liga conta e competência com chave primária composta. Remover um item da lista muda `ativa` para falso. Recolocá-lo reativa o vínculo existente. Dessa forma, avaliações anteriores continuam ligadas à mesma escolha. `GET /api/usuarios/me/competencias` lista as escolhas ativas e o status do último nivelamento por competência. Sem tentativa, ou com última tentativa cancelada, a API mostra `pendente`. Esse estado é calculado na leitura. [Serviço de nivelamento](../app/services/nivelamento_service.py#L27)

## 3. Nivelamento de uma competência

1. Gestor ou admin cadastra questões em `POST /api/tarefas`. Cada linha de `tarefa` é uma questão vinculada a uma habilidade e a um nível editorial. Cada linha de `alternativa` guarda texto, ordem e pontos. A API editorial exige duas a cinco alternativas. [Cadastro de questões](../app/services/tarefa_service.py)
2. `POST /api/usuarios/me/competencias/{id}/nivelamento` só abre uma avaliação para competência escolhida e ativa. O serviço bloqueia a linha do usuário para coordenar chamadas concorrentes com a seleção de competências. Um índice parcial garante no máximo uma avaliação em andamento por usuário e competência. [Abertura da tentativa](../app/services/nivelamento_service.py#L115) · [Índice de avaliação aberta](../output/sql/recriar_neon.sql)
3. Em uma tentativa nova, o backend seleciona uma questão por habilidade, escolhendo a primeira com pelo menos duas alternativas pela ordem cadastrada, com ID como desempate. O início retorna `409` se alguma habilidade estiver sem questão completa ou se a soma dos máximos for zero. Com o lote de criatividade, uma tentativa nova retorna seis questões, uma para cada habilidade. [Seleção atual](../app/services/nivelamento_service.py#L139)
4. O backend cria `avaliacao_usuario` com status `em_andamento` e grava em `avaliacao_tarefa` cada questão escolhida e seu máximo, calculado pela alternativa de maior pontuação. O máximo total é a soma desses valores. A criação é atômica. Na retomada, o backend recupera os mesmos IDs e lê os enunciados e alternativas do cadastro atual. Assim, a composição e os máximos ficam registrados, mas o texto das questões e as opções não são copiados para a tentativa. A API do usuário mostra as questões e opções sem pontuações ou justificativas. [Serialização e persistência](../app/services/nivelamento_service.py#L90)
5. O fluxo atual termina na entrega das questões. O banco já tem `resposta_tarefa` para a alternativa marcada e os pontos obtidos e `progresso_usuario` para o resultado vigente por competência. Ainda faltam as rotas de resposta e conclusão e a lógica que calcula o percentual, aplica as faixas de `nivel` e atualiza o progresso. Se existir uma tentativa concluída no banco, o serviço impede um novo nivelamento inicial. [Tabelas de respostas e progresso](../output/sql/recriar_neon.sql)

## 4. Atividades de desenvolvimento

Gestor ou admin envia uma atividade completa em `POST /api/atividades`. A tabela `atividade` guarda dados gerais, competência, habilidade, nível de dificuldade, duração e contexto. `atividade_questao` guarda as questões ordenadas, e `atividade_alternativa` guarda opções e pontuações. A FK composta impede que uma atividade associe uma habilidade de outra competência. Uma falha em qualquer parte do cadastro reverte a atividade inteira. [Serviço de atividades](../app/services/atividade_service.py) · [Vínculo habilidade e competência](../output/sql/recriar_neon.sql)

As rotas `GET /api/atividades` e `GET /api/atividades/{id}` disponibilizam o catálogo a usuários autenticados. A lista aceita filtros de competência, habilidade e dificuldade. O detalhe inclui as questões e opções. Apenas gestor e admin recebem pontos e justificativas das opções. Essas consultas são de catálogo e podem funcionar independentemente de o usuário ter concluído o nivelamento. [Rotas de atividades](../app/routes/atividades.py)

### Fluxo de recomendação e entrega previsto no banco

- `recomendacao` liga uma atividade, um usuário e a avaliação de origem. Chaves compostas garantem que avaliação, usuário, competência e atividade sejam compatíveis. A tabela prevê estados como gerada, aceita, recusada e concluída. A escolha da atividade e a transição de estados dependem da aplicação.
- `execucao` guarda a tentativa de uma atividade recomendada, com status, datas e campos de pontuação. O banco permite no máximo uma execução por recomendação.
- `execucao_questao` registra o conjunto de questões e os máximos de pontos da execução. `resposta_atividade` registra uma opção por questão da execução e exige que a opção pertença àquela questão.
- `feedback_atividade` aceita uma nota de 1 a 5 e um comentário opcional. A restrição de unicidade permite um feedback por execução. A exigência de concluir a atividade antes de avaliar precisaria ser aplicada no fluxo da API.

Essas cinco tabelas ainda não sustentam endpoints de recomendação, início, resposta, conclusão ou feedback no backend atual. [Esquema de recomendação e execução](../output/sql/recriar_neon.sql)

## 5. Trilhas de desenvolvimento

`trilha` define a versão de uma transição entre níveis consecutivos de uma competência. `trilha_atividade` guarda a lista ordenada de atividades dessa versão. A publicação congela a versão e a ordem das atividades. `usuario_trilha` guarda a tentativa de um usuário em uma versão publicada, com no máximo uma tentativa em andamento por competência. A recomendação liga cada atividade da trilha à tentativa do usuário. A execução e as respostas da atividade permitem encontrar a primeira questão pendente. Os endpoints para carregar a trilha, registrar respostas e aplicar a promoção ainda precisam ser implementados. [Migração de trilhas](../db/migrations/002_trilhas.sql)

## 6. Auditoria de uso das 24 tabelas

| Situação | Tabelas | Parecer |
|---|---|---|
| Cadastro e autenticação | `usuario`, `perfil_usuario` | Em uso no cadastro. `usuario` também é usado no login, autorização e alteração de papéis. |
| Catálogo | `competencia`, `habilidade`, `nivel` | Em uso nas consultas e validações de cadastro. |
| Nivelamento | `usuario_competencia`, `tarefa`, `alternativa`, `avaliacao_usuario`, `avaliacao_tarefa` | Em uso no cadastro editorial, escolha de competências e abertura ou retomada de tentativas. |
| Atividades | `atividade`, `atividade_questao`, `atividade_alternativa` | Em uso no cadastro e nas consultas do catálogo de atividades. |
| Histórico de perfil | `historico_perfil` | Tem uso pelo trigger do PostgreSQL quando o contexto do perfil muda. A API atual não lê esse histórico. |
| Conclusão do nivelamento | `resposta_tarefa`, `progresso_usuario` | Sem fluxo ativo na API. Têm função direta no envio de respostas e na consulta do nível vigente por competência. |
| Recomendações, entregas e avaliação de atividades | `recomendacao`, `execucao`, `execucao_questao`, `resposta_atividade`, `feedback_atividade` | Sem fluxo ativo na API. São necessárias para implementar as etapas de recomendação e entrega conforme o desenho atual. |
| Trilhas de desenvolvimento | `trilha`, `trilha_atividade`, `usuario_trilha` | Estrutura para versionar atividades, manter a ordem e acompanhar a tentativa. O fluxo na API ainda não está ativo. |

Os formulários genéricos foram retirados do esquema de instalação. Em um banco existente, a [migração de remoção](../db/migrations/003_remover_questionarios.sql) apaga as cinco tabelas e seus dados. O cadastro continua gravando o contexto em `perfil_usuario`.

`progresso_usuario` guarda o resultado vigente por competência, enquanto `avaliacao_usuario` mantém as tentativas.
