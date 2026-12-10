# Random forest: como funciona hoje

Modelo de nível `nivel_rf_v1`, branch `feat/nivel-escolha`, 09/12/2026. Os detalhes estão em
`mudancas-modelo-nivel.md`.

## O que faz

Estima o nível real da pessoa (1 a 4) em cada competência, a partir do nivelamento e do que ela faz com as tarefas.
Substitui o modelo de 07/12, que dava a chance de concluir cada tarefa.

## Quando roda

A cada interação: abrir a trilha, ou começar, concluir, recusar, pular, refazer ou desfazer uma tarefa. As estimativas
ficam em `capacitacao.estimativa_nivel`.

## Entradas (13)

São da pessoa na competência e incluem a interação que disparou a estimativa (`app/services/nivel_entradas.py`):

- nivelamento e tempo disponível do perfil (15, 30 ou 60 min);
- histórico: tarefas vistas e concluídas, taxa de conclusão, tempo médio, nota média e nível da última concluída;
- recusas e pulos nos últimos 14 dias;
- nas últimas 5 tarefas vistas e nas últimas 5 concluídas: nível médio, taxa de conclusão e nota média.

A ausência não é entrada: ficar sem acessar nunca baixa o nível. A lista completa, com fonte no banco e exemplo, está
no protótipo, em `random-forest-capacitacao-main/dados/entradas_modelo_nivel.csv`.

## Saída

- O modelo dá a chance de a pessoa estar **pelo menos** em cada nível. O nível 1 tem sempre 100%.
- O nível do modelo é o mais difícil com chance de **70% ou mais**.
- Sem tarefas no histórico, o modelo devolve o nivelamento. Sem nivelamento, ele estima (hoje dá 2).

## Como o nível muda

- O **nível em uso** escolhe as tarefas. É o do nivelamento, ou o do modelo quando a pessoa aceita a sugestão.
- Quando o modelo dá outro nível, o app mostra uma janela com o motivo, e a pessoa escolhe entre mudar e continuar.
  A janela só aparece depois de 3 tarefas concluídas, recusadas ou puladas desde a última definição do nível.
- O motivo vem do grupo de entradas que mais explica a mudança. Exemplo: "Você recusou ou pulou três tarefas nos
  últimos 14 dias."
- Um novo nivelamento troca o nível sem perguntar.
- Depois de 14 dias sem acesso, o app só **sugere** recomeçar um nível abaixo.

## Treino

- Treinado só com dados simulados: 1.000 pessoas em 120 dias, no protótipo `random-forest-capacitacao-main/`, fora do
  git. O rótulo é o nível real da simulação.
- 100 árvores, com mediana para os campos vazios e calibração de Platt.
- O modelo é exportado em JSON (`app/data/nivel/modelo_nivel_v1.json`) e lido em Python puro
  (`app/services/nivel_modelo.py`), sem scikit-learn em produção.
- Acerta 77,5% em pessoas que o modelo não viu, contra 58,2% usando só o nivelamento.

## Limitações

- Não há dados reais com o nível real, então o modelo ainda não foi testado com pessoas de verdade.
- A calibração erra até 23 pontos em algumas faixas de chance; a meta era 5.
- Notas baixas em tarefas concluídas não baixam o nível.
- Os valores de 14 dias, 3 tarefas e do motivo são provisórios; a equipe ainda não os confirmou.
