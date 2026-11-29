import sqlalchemy as sa

from app.extensions import db


class Trilha(db.Model):
    __tablename__ = 'trilha'

    id = db.Column(sa.Integer, sa.Identity(), primary_key=True)
    competencia_id = db.Column(sa.Integer, sa.ForeignKey('capacitacao.competencia.id'), nullable=False)
    nivel_origem_ordem = db.Column(sa.Integer, sa.ForeignKey('capacitacao.nivel.ordem'), nullable=False)
    nivel_destino_ordem = db.Column(sa.Integer, sa.ForeignKey('capacitacao.nivel.ordem'), nullable=False)
    versao = db.Column(sa.Integer, nullable=False)
    publicada = db.Column(sa.Boolean, nullable=False, server_default=sa.false())
    __table_args__ = (
        sa.CheckConstraint('versao > 0'),
        sa.CheckConstraint('nivel_destino_ordem = nivel_origem_ordem + 1', name='chk_trilha_niveis_consecutivos'),
        sa.UniqueConstraint('competencia_id', 'nivel_origem_ordem', 'versao', name='uq_trilha_versao'),
        sa.UniqueConstraint('id', 'competencia_id', name='uq_trilha_competencia'),
        sa.UniqueConstraint('id', 'publicada', name='uq_trilha_publicacao'),
        {'schema': 'capacitacao'},
    )


class TrilhaAtividade(db.Model):
    __tablename__ = 'trilha_atividade'

    trilha_id = db.Column(sa.Integer, primary_key=True)
    atividade_id = db.Column(sa.Integer, primary_key=True)
    competencia_id = db.Column(sa.Integer, nullable=False)
    ordem = db.Column(sa.Integer, nullable=False)
    __table_args__ = (
        sa.CheckConstraint('ordem > 0'),
        sa.UniqueConstraint('trilha_id', 'ordem'),
        sa.ForeignKeyConstraint(
            ['trilha_id', 'competencia_id'], ['capacitacao.trilha.id', 'capacitacao.trilha.competencia_id'],
        ),
        sa.ForeignKeyConstraint(
            ['atividade_id', 'competencia_id'], ['capacitacao.atividade.id', 'capacitacao.atividade.competencia_id'],
        ),
        {'schema': 'capacitacao'},
    )


class UsuarioTrilha(db.Model):
    __tablename__ = 'usuario_trilha'

    id = db.Column(sa.Integer, sa.Identity(), primary_key=True)
    usuario_id = db.Column(sa.Integer, nullable=False)
    competencia_id = db.Column(sa.Integer, nullable=False)
    trilha_id = db.Column(sa.Integer, nullable=False)
    publicada = db.Column(sa.Boolean, nullable=False, server_default=sa.true())
    status = db.Column(sa.String(20), nullable=False, server_default='em_andamento')
    data_inicio = db.Column(sa.TIMESTAMP(), nullable=False, server_default=sa.func.now())
    data_conclusao = db.Column(sa.TIMESTAMP())
    __table_args__ = (
        sa.CheckConstraint('publicada'),
        sa.CheckConstraint("status IN ('em_andamento', 'concluida', 'cancelada')"),
        sa.CheckConstraint("(status = 'concluida') = (data_conclusao IS NOT NULL)"),
        sa.ForeignKeyConstraint(
            ['usuario_id', 'competencia_id'],
            ['capacitacao.usuario_competencia.usuario_id', 'capacitacao.usuario_competencia.competencia_id'],
        ),
        sa.ForeignKeyConstraint(
            ['trilha_id', 'competencia_id'], ['capacitacao.trilha.id', 'capacitacao.trilha.competencia_id'],
        ),
        sa.ForeignKeyConstraint(
            ['trilha_id', 'publicada'], ['capacitacao.trilha.id', 'capacitacao.trilha.publicada'],
        ),
        sa.UniqueConstraint('id', 'trilha_id', 'usuario_id', 'competencia_id', name='uq_usuario_trilha_vinculo'),
        sa.Index(
            'uq_usuario_trilha_aberta', 'usuario_id', 'competencia_id',
            unique=True, postgresql_where=sa.text("status = 'em_andamento'"),
        ),
        {'schema': 'capacitacao'},
    )
