CREATE SCHEMA IF NOT EXISTS engajamento;

CREATE TABLE IF NOT EXISTS engajamento.evento_usuario (
    usuario_id INTEGER NOT NULL REFERENCES capacitacao.usuario(id) ON DELETE CASCADE,
    evento_id UUID NOT NULL,
    nome_evento TEXT NOT NULL CHECK (btrim(nome_evento) <> ''),
    competencia_id INTEGER REFERENCES capacitacao.competencia(id),
    nivel_origem SMALLINT CHECK (nivel_origem BETWEEN 1 AND 4),
    ocorrido_em TIMESTAMPTZ NOT NULL,
    recebido_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    dados JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(dados) = 'object'),
    PRIMARY KEY (usuario_id, evento_id),
    CHECK (nivel_origem IS NULL OR competencia_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS evento_usuario_historico_idx
    ON engajamento.evento_usuario (usuario_id, ocorrido_em DESC);
