-- Mudança de nível por escolha da pessoa. O modelo de nível não troca mais o nível em uso sozinho: quando o
-- nível do modelo é outro, a pessoa recebe a sugestão, com o motivo, e aceita ou continua no nível.
-- Cada resposta é uma linha com gatilho 'mudanca' e origem 'mudanca_aceita' ou 'mudanca_recusada';
-- `motivo` guarda a frase que a pessoa viu. Pode ser executada novamente.
ALTER TABLE capacitacao.estimativa_nivel ADD COLUMN IF NOT EXISTS motivo TEXT;

ALTER TABLE capacitacao.estimativa_nivel
    DROP CONSTRAINT IF EXISTS estimativa_nivel_gatilho_check,
    DROP CONSTRAINT IF EXISTS estimativa_nivel_origem_check,
    DROP CONSTRAINT IF EXISTS estimativa_nivel_check,
    ADD CONSTRAINT estimativa_nivel_gatilho_check CHECK (gatilho IN (
        'abertura', 'inicio', 'conclusao', 'recusa', 'pulo', 'refazer', 'desfazer', 'retorno', 'mudanca')),
    ADD CONSTRAINT estimativa_nivel_origem_check CHECK (origem IN (
        'modelo', 'retorno_aceito', 'retorno_recusado', 'mudanca_aceita', 'mudanca_recusada')),
    ADD CONSTRAINT estimativa_nivel_check CHECK ((origem = 'modelo') = (gatilho NOT IN ('retorno', 'mudanca')));
