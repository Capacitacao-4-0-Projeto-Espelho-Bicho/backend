-- Remove os formulários gerais e seus dados. Dependências externas impedem a remoção.
DROP TABLE IF EXISTS capacitacao.resposta_questionario RESTRICT;
DROP TABLE IF EXISTS capacitacao.avaliacao_questionario RESTRICT;
DROP TABLE IF EXISTS capacitacao.opcao_pergunta RESTRICT;
DROP TABLE IF EXISTS capacitacao.pergunta RESTRICT;
DROP TABLE IF EXISTS capacitacao.questionario RESTRICT;
