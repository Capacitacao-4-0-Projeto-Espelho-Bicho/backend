"""Nível estimado depois de cada interação e respostas às sugestões de nível
(db/migrations/009_estimativa_nivel.sql e 010_mudanca_nivel.sql)."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.extensions import db


class EstimativaNivel(db.Model):
    __tablename__ = 'estimativa_nivel'
    id = db.Column(sa.BIGINT(), sa.Identity(always=False), primary_key=True, nullable=False)
    usuario_id = db.Column(sa.INTEGER(), sa.ForeignKey('capacitacao.usuario.id', ondelete='CASCADE'), nullable=False)
    competencia_id = db.Column(sa.INTEGER(), sa.ForeignKey('capacitacao.competencia.id'), nullable=False)
    criado_em = db.Column(sa.TIMESTAMP(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP'))
    gatilho = db.Column(sa.VARCHAR(length=20), nullable=False)
    origem = db.Column(sa.VARCHAR(length=20), nullable=False)
    nivel_nivelamento = db.Column(sa.SMALLINT(), nullable=True)
    nivel_modelo = db.Column(sa.SMALLINT(), nullable=False)
    nivel_vigente = db.Column(sa.SMALLINT(), nullable=False)
    nivel_anterior = db.Column(sa.SMALLINT(), nullable=True)
    chance_pelo_menos = db.Column(JSONB, nullable=False)
    entradas = db.Column(JSONB, nullable=False)
    modelo_versao = db.Column(sa.VARCHAR(length=50), nullable=False)
    motivo = db.Column(sa.TEXT(), nullable=True)  # a frase que a pessoa viu ao responder a uma sugestão de mudança
    __table_args__ = (
        sa.CheckConstraint(
            "gatilho IN ('abertura', 'inicio', 'conclusao', 'recusa', 'pulo', 'refazer', 'desfazer', 'retorno',"
            " 'mudanca')", name='estimativa_nivel_gatilho_check',
        ),
        sa.CheckConstraint(
            "origem IN ('modelo', 'retorno_aceito', 'retorno_recusado', 'mudanca_aceita', 'mudanca_recusada')",
            name='estimativa_nivel_origem_check',
        ),
        sa.CheckConstraint("(origem = 'modelo') = (gatilho NOT IN ('retorno', 'mudanca'))", name='estimativa_nivel_check'),
        sa.Index('idx_estimativa_nivel_usuario', 'usuario_id', 'competencia_id',
                 sa.text('criado_em DESC'), sa.text('id DESC')),
        {'schema': 'capacitacao'},
    )
