# Diagrama entidade relacionamento do banco

Schema `capacitacao`. As três vistas mostram as 24 tabelas. Entidades compartilhadas reaparecem como referências. As relações mostram as colunas de origem das chaves estrangeiras. Quando uma FK composta reforça uma relação simples, o diagrama mostra apenas a composta. PK e FK marcam chaves primárias e estrangeiras. `||` indica exatamente um, `o|` indica zero ou um e `o{` indica zero ou muitos.

### Cadastro, perfil e nivelamento

```mermaid
erDiagram
    usuario {
        integer id PK
        varchar nome
        varchar email
        timestamp data_cadastro
        text senha_hash
        boolean ativo
        varchar papel
        timestamp ultimo_login_em
    }
    perfil_usuario {
        integer id PK
        integer usuario_id FK
        varchar ambiente
        varchar tempo
        varchar recursos
        varchar interlocutores
        varchar origem_atualizacao
        timestamp atualizado_em
    }
    historico_perfil {
        integer id PK
        integer usuario_id FK
        varchar ambiente
        varchar tempo
        varchar recursos
        varchar interlocutores
        varchar origem
        text motivo
        timestamp data_registro
    }
    competencia {
        integer id PK
        varchar nome
        text descricao
        timestamp data_criado
    }
    habilidade {
        integer id PK
        integer competencia_id FK
        varchar nome
        text descricao
        integer ordem
        timestamp data_criado
    }
    nivel {
        integer id PK
        varchar nome
        text descricao
        integer ordem
        numeric pontuacao_minima
        numeric pontuacao_maxima
    }
    usuario_competencia {
        integer usuario_id PK, FK
        integer competencia_id PK, FK
        timestamp selecionada_em
        boolean ativa
    }
    tarefa {
        integer id PK
        integer habilidade_id FK
        integer nivel_id FK
        text enunciado
        text instrucoes
        integer ordem
        integer tempo_estimado_min
        timestamp data_criado
    }
    alternativa {
        integer id PK
        integer tarefa_id FK
        text texto
        integer ordem
        numeric pontuacao
        text justificativa
        timestamp data_criado
    }
    avaliacao_usuario {
        integer id PK
        integer usuario_id FK
        integer competencia_id FK
        varchar tipo
        varchar status
        timestamp data_inicio
        timestamp data_conclusao
        numeric pontuacao_total
        numeric pontuacao_maxima
        numeric percentual_pontuacao
        integer nivel_id FK
    }
    avaliacao_tarefa {
        integer avaliacao_id PK, FK
        integer tarefa_id PK, FK
        numeric pontuacao_maxima
    }
    resposta_tarefa {
        integer id PK
        integer avaliacao_id FK
        integer tarefa_id FK
        integer alternativa_id FK
        numeric pontuacao_obtida
        integer tempo_gasto_seg
        timestamp data_resposta
    }
    progresso_usuario {
        integer usuario_id PK, FK
        integer competencia_id PK, FK
        integer avaliacao_id FK
        integer nivel_atual FK
        numeric pontuacao_total
        numeric pontuacao_maxima
        integer total_tarefas
        numeric percentual_pontuacao
        timestamp data_ultima_avaliacao
    }
    alternativa ||..o{ resposta_tarefa : "alternativa_id+tarefa_id"
    avaliacao_tarefa ||..o| resposta_tarefa : "avaliacao_id+tarefa_id"
    avaliacao_usuario ||--o{ avaliacao_tarefa : "avaliacao_id"
    avaliacao_usuario ||..o| progresso_usuario : "avaliacao_id+competencia_id+usuario_id"
    competencia ||..o{ habilidade : "competencia_id"
    competencia ||--o{ usuario_competencia : "competencia_id"
    habilidade ||..o{ tarefa : "habilidade_id"
    nivel o|..o{ avaliacao_usuario : "nivel_id"
    nivel ||..o{ progresso_usuario : "nivel_atual"
    nivel ||..o{ tarefa : "nivel_id"
    tarefa ||..o{ alternativa : "tarefa_id"
    tarefa ||--o{ avaliacao_tarefa : "tarefa_id"
    usuario ||..o{ historico_perfil : "usuario_id"
    usuario ||..o| perfil_usuario : "usuario_id"
    usuario ||--o{ usuario_competencia : "usuario_id"
    usuario_competencia ||..o{ avaliacao_usuario : "competencia_id+usuario_id"
```

### Atividades, recomendações e execução

```mermaid
erDiagram
    atividade {
        integer id PK
        varchar nome
        integer competencia_id FK
        integer habilidade_id FK
        integer dificuldade FK
        integer duracao_min
        varchar ambiente
        varchar tempo
        varchar recursos
        varchar interlocutores
        text descricao
        timestamp data_criado
    }
    atividade_questao {
        integer id PK
        integer atividade_id FK
        text enunciado
        text instrucoes
        integer ordem
    }
    atividade_alternativa {
        integer id PK
        integer questao_id FK
        text texto
        integer ordem
        numeric pontuacao
        text justificativa
    }
    execucao {
        integer id PK
        integer recomendacao_id FK
        integer atividade_id FK
        varchar status
        timestamp data_inicio
        timestamp data_conclusao
        numeric pontuacao_total
        numeric pontuacao_maxima
        numeric percentual_pontuacao
    }
    execucao_questao {
        integer execucao_id PK, FK
        integer atividade_id FK
        integer questao_id PK, FK
        numeric pontuacao_maxima
    }
    resposta_atividade {
        integer id PK
        integer execucao_id FK
        integer questao_id FK
        integer alternativa_id FK
        numeric pontuacao_obtida
        integer tempo_gasto_seg
        timestamp data_resposta
    }
    feedback_atividade {
        integer id PK
        integer execucao_id FK
        smallint avaliacao_likert
        text comentario
        timestamp data_registro
    }
    competencia ["competencia (referência)"]
    habilidade ["habilidade (referência)"]
    nivel ["nivel (referência)"]
    recomendacao ["recomendacao (referência)"]
    atividade ||..o{ atividade_questao : "atividade_id"
    atividade ||..o{ execucao : "atividade_id"
    atividade_alternativa ||..o{ resposta_atividade : "alternativa_id+questao_id"
    atividade_questao ||..o{ atividade_alternativa : "questao_id"
    atividade_questao ||..o{ execucao_questao : "atividade_id+questao_id"
    competencia ||..o{ atividade : "competencia_id"
    execucao ||..o{ execucao_questao : "atividade_id+execucao_id"
    execucao ||..o| feedback_atividade : "execucao_id"
    execucao_questao ||..o| resposta_atividade : "execucao_id+questao_id"
    habilidade ||..o{ atividade : "competencia_id+habilidade_id"
    nivel ||..o{ atividade : "dificuldade"
    recomendacao ||..o| execucao : "atividade_id+recomendacao_id"
```

### Trilhas de desenvolvimento

```mermaid
erDiagram
    trilha {
        integer id PK
        integer competencia_id FK
        integer nivel_origem_ordem FK
        integer nivel_destino_ordem FK
        integer versao
        boolean publicada
    }
    trilha_atividade {
        integer trilha_id PK, FK
        integer atividade_id PK, FK
        integer competencia_id FK
        integer ordem
    }
    usuario_trilha {
        integer id PK
        integer usuario_id FK
        integer competencia_id FK
        integer trilha_id FK
        boolean publicada FK
        varchar status
        timestamp data_inicio
        timestamp data_conclusao
    }
    recomendacao {
        integer id PK
        integer usuario_id FK
        integer atividade_id FK
        integer avaliacao_id FK
        timestamp data_gerada
        varchar regra_usada
        varchar status
        text motivo_recusa
        timestamp data_decisao
        integer competencia_id FK
        integer usuario_trilha_id FK
        integer trilha_id FK
    }
    atividade ["atividade (referência)"]
    avaliacao_usuario ["avaliacao_usuario (referência)"]
    competencia ["competencia (referência)"]
    nivel ["nivel (referência)"]
    usuario ["usuario (referência)"]
    usuario_competencia ["usuario_competencia (referência)"]
    atividade ||..o{ recomendacao : "atividade_id+competencia_id"
    atividade ||..o{ trilha_atividade : "atividade_id+competencia_id"
    avaliacao_usuario ||..o{ recomendacao : "avaliacao_id+competencia_id+usuario_id"
    competencia ||..o{ trilha : "competencia_id"
    nivel ||..o{ trilha : "nivel_destino_ordem / nivel_origem_ordem"
    trilha ||..o{ trilha_atividade : "competencia_id+trilha_id"
    trilha ||..o{ usuario_trilha : "competencia_id+trilha_id / publicada+trilha_id"
    trilha_atividade o|..o{ recomendacao : "atividade_id+trilha_id"
    usuario ||..o{ recomendacao : "usuario_id"
    usuario_competencia ||..o{ usuario_trilha : "competencia_id+usuario_id"
    usuario_trilha o|..o{ recomendacao : "competencia_id+trilha_id+usuario_id+usuario_trilha_id"
```

Uma recomendação pode ser avulsa ou vincular a execução de uma atividade a uma tentativa de trilha. Em recomendações de trilha, as chaves compostas garantem que a atividade faz parte da versão e que a tentativa pertence ao mesmo usuário e à mesma competência.

Veja também [funcionamento e auditoria das tabelas](banco-funcionamento.md).
