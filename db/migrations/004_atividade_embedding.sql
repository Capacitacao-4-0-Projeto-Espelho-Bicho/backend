CREATE TABLE IF NOT EXISTS capacitacao.atividade_embedding (
    codigo_origem TEXT NOT NULL CHECK (btrim(codigo_origem) <> ''),
    versao_fonte TEXT NOT NULL CHECK (btrim(versao_fonte) <> ''),
    atividade_id INT REFERENCES capacitacao.atividade(id) ON DELETE SET NULL,
    resumo_tarefa TEXT NOT NULL CHECK (btrim(resumo_tarefa) <> ''),
    embeddings DOUBLE PRECISION[] NOT NULL,
    PRIMARY KEY (codigo_origem, versao_fonte),
    CONSTRAINT chk_atividade_embedding_dimensao CHECK (
        array_ndims(embeddings) = 1 AND cardinality(embeddings) = 768
        AND array_position(embeddings, NULL) IS NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_atividade_embedding_atividade
    ON capacitacao.atividade_embedding (atividade_id);
