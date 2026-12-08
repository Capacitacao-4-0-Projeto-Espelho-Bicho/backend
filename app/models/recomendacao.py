"""Modelo do schema capacitacao, alinhado a db/init.sql."""
import sqlalchemy as sa
from app.extensions import db


class Recomendacao(db.Model):
    __tablename__ = 'recomendacao'
    id = db.Column(sa.INTEGER(), sa.Identity(always=False), primary_key=True, nullable=False)
    usuario_id = db.Column(sa.INTEGER(), nullable=False)
    atividade_id = db.Column(sa.INTEGER(), nullable=False)
    avaliacao_id = db.Column(sa.INTEGER(), nullable=True)
    data_gerada = db.Column(sa.TIMESTAMP(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP'))
    regra_usada = db.Column(sa.VARCHAR(length=100), nullable=False)
    status = db.Column(sa.VARCHAR(length=20), nullable=False, server_default=sa.text("'gerada'::character varying"))
    motivo_recusa = db.Column(sa.TEXT(), nullable=True)
    data_inicio = db.Column(sa.TIMESTAMP(), nullable=True)
    data_decisao = db.Column(sa.TIMESTAMP(), nullable=True)
    competencia_id = db.Column(sa.INTEGER(), nullable=False)
    usuario_trilha_id = db.Column(sa.INTEGER(), nullable=True)
    trilha_id = db.Column(sa.INTEGER(), nullable=True)
    # Vaga na sub-trilha e entradas do modelo (só nas tarefas do recomendador)
    habilidade_id = db.Column(sa.INTEGER(), nullable=True)
    rodada = db.Column(sa.INTEGER(), nullable=True)
    ordem = db.Column(sa.INTEGER(), nullable=True)
    nivel_usado = db.Column(sa.INTEGER(), nullable=True)
    tempo_usado = db.Column(sa.INTEGER(), nullable=True)
    nota = db.Column(sa.NUMERIC(precision=5, scale=4), nullable=True)
    __table_args__ = (
        sa.CheckConstraint(
            '(usuario_trilha_id IS NULL) = (trilha_id IS NULL)', name='chk_recomendacao_vinculo_trilha',
        ),
        sa.ForeignKeyConstraint(
            ['usuario_trilha_id', 'trilha_id', 'usuario_id', 'competencia_id'],
            ['capacitacao.usuario_trilha.id', 'capacitacao.usuario_trilha.trilha_id',
             'capacitacao.usuario_trilha.usuario_id', 'capacitacao.usuario_trilha.competencia_id'],
            name='fk_recomendacao_usuario_trilha',
        ),
        sa.ForeignKeyConstraint(
            ['trilha_id', 'atividade_id'],
            ['capacitacao.trilha_atividade.trilha_id', 'capacitacao.trilha_atividade.atividade_id'],
            name='fk_recomendacao_trilha_atividade',
        ),
        sa.ForeignKeyConstraint(['atividade_id', 'competencia_id'], ['capacitacao.atividade.id', 'capacitacao.atividade.competencia_id'], name='fk_recomendacao_atividade_competencia'),
        sa.ForeignKeyConstraint(['avaliacao_id', 'usuario_id', 'competencia_id'], ['capacitacao.avaliacao_usuario.id', 'capacitacao.avaliacao_usuario.usuario_id', 'capacitacao.avaliacao_usuario.competencia_id'], name='fk_recomendacao_avaliacao_usuario'),
        sa.ForeignKeyConstraint(['atividade_id'], ['capacitacao.atividade.id'], name='recomendacao_atividade_id_fkey'),
        sa.ForeignKeyConstraint(['avaliacao_id'], ['capacitacao.avaliacao_usuario.id'], name='recomendacao_avaliacao_id_fkey'),
        sa.CheckConstraint("status::text = ANY (ARRAY['gerada'::character varying, 'aceita'::character varying, 'recusada'::character varying, 'em_andamento'::character varying, 'concluida'::character varying, 'cancelada'::character varying, 'pulada'::character varying]::text[])", name='recomendacao_status_check'),
        sa.Index(
            'uq_recomendacao_avulsa', 'usuario_id', 'atividade_id', 'avaliacao_id',
            unique=True, postgresql_where=sa.text('usuario_trilha_id IS NULL AND rodada IS NULL'),
        ),
        sa.Index(
            'uq_recomendacao_atividade_na_trilha', 'usuario_trilha_id', 'atividade_id',
            unique=True, postgresql_where=sa.text('usuario_trilha_id IS NOT NULL'),
        ),
        sa.ForeignKeyConstraint(
            ['habilidade_id', 'competencia_id'],
            ['capacitacao.habilidade.id', 'capacitacao.habilidade.competencia_id'],
            name='fk_recomendacao_habilidade',
        ),
        sa.CheckConstraint(
            'num_nulls(habilidade_id, rodada, ordem, nivel_usado, tempo_usado, nota) IN (0, 6) '
            'AND (rodada IS NULL OR usuario_trilha_id IS NULL)', name='chk_recomendacao_vaga',
        ),
        sa.Index(
            'uq_recomendacao_vaga', 'usuario_id', 'habilidade_id', 'rodada', 'ordem', unique=True,
            postgresql_where=sa.text("rodada IS NOT NULL AND status NOT IN ('recusada', 'cancelada')"),
        ),
        sa.ForeignKeyConstraint(['usuario_id'], ['capacitacao.usuario.id'], name='recomendacao_usuario_id_fkey'),
        sa.UniqueConstraint('id', 'atividade_id', name='uq_recomendacao_id_atividade'),
        sa.Index('idx_recomendacao_usuario_status', 'usuario_id', 'status', unique=False),
        {'schema': 'capacitacao'},
    )
