-- Tarefas recomendadas: cada tarefa dada a uma pessoa fica em recomendacao.
-- Só acrescenta colunas e afrouxa restrições; pode ser executada novamente.
ALTER TABLE capacitacao.atividade ADD COLUMN IF NOT EXISTS codigo VARCHAR(30);
CREATE UNIQUE INDEX IF NOT EXISTS uq_atividade_codigo ON capacitacao.atividade (codigo);

-- Sem nivelamento a pessoa começa no nível 1, então não há avaliação de origem.
ALTER TABLE capacitacao.recomendacao ALTER COLUMN avaliacao_id DROP NOT NULL;
ALTER TABLE capacitacao.recomendacao
    ADD COLUMN IF NOT EXISTS habilidade_id INT,
    ADD COLUMN IF NOT EXISTS rodada INT,
    ADD COLUMN IF NOT EXISTS ordem INT,
    ADD COLUMN IF NOT EXISTS nivel_usado INT,
    ADD COLUMN IF NOT EXISTS tempo_usado INT,
    ADD COLUMN IF NOT EXISTS nota NUMERIC(5,4);
ALTER TABLE capacitacao.recomendacao DROP CONSTRAINT IF EXISTS recomendacao_status_check;
ALTER TABLE capacitacao.recomendacao ADD CONSTRAINT recomendacao_status_check
    CHECK (status IN ('gerada','aceita','recusada','em_andamento','concluida','cancelada','pulada'));
ALTER TABLE capacitacao.recomendacao DROP CONSTRAINT IF EXISTS fk_recomendacao_habilidade;
ALTER TABLE capacitacao.recomendacao ADD CONSTRAINT fk_recomendacao_habilidade
    FOREIGN KEY (habilidade_id, competencia_id) REFERENCES capacitacao.habilidade(id, competencia_id);
ALTER TABLE capacitacao.recomendacao DROP CONSTRAINT IF EXISTS chk_recomendacao_vaga;
ALTER TABLE capacitacao.recomendacao ADD CONSTRAINT chk_recomendacao_vaga CHECK (
    num_nulls(habilidade_id, rodada, ordem, nivel_usado, tempo_usado, nota) IN (0, 6)
    AND (rodada IS NULL OR usuario_trilha_id IS NULL));

-- Uma mesma tarefa pode voltar em outra rodada; a regra antiga vale para as demais.
DROP INDEX IF EXISTS capacitacao.uq_recomendacao_avulsa;
CREATE UNIQUE INDEX uq_recomendacao_avulsa
    ON capacitacao.recomendacao (usuario_id, atividade_id, avaliacao_id)
    WHERE usuario_trilha_id IS NULL AND rodada IS NULL;
-- Cada vaga tem no máximo uma tarefa valendo.
CREATE UNIQUE INDEX IF NOT EXISTS uq_recomendacao_vaga
    ON capacitacao.recomendacao (usuario_id, habilidade_id, rodada, ordem)
    WHERE rodada IS NOT NULL AND status NOT IN ('recusada', 'cancelada');
