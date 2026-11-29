"""Atributos de uma atividade usados pelo recomendador."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, DOUBLE_PRECISION

from app.extensions import db


class AtividadeEmbedding(db.Model):
    __tablename__ = 'atividade_embedding'

    codigo_origem = db.Column(sa.Text, primary_key=True)
    versao_fonte = db.Column(sa.Text, primary_key=True)
    atividade_id = db.Column(
        sa.Integer, sa.ForeignKey('capacitacao.atividade.id', ondelete='SET NULL'),
    )
    resumo_tarefa = db.Column(sa.Text, nullable=False)
    embeddings = db.Column(ARRAY(DOUBLE_PRECISION), nullable=False)

    __table_args__ = (
        sa.CheckConstraint("btrim(codigo_origem) <> ''"),
        sa.CheckConstraint("btrim(versao_fonte) <> ''"),
        sa.CheckConstraint("btrim(resumo_tarefa) <> ''"),
        sa.CheckConstraint(
            'array_ndims(embeddings) = 1 AND cardinality(embeddings) = 768 '
            'AND array_position(embeddings, NULL) IS NULL',
            name='chk_atividade_embedding_dimensao',
        ),
        sa.Index('idx_atividade_embedding_atividade', 'atividade_id'),
        {'schema': 'capacitacao'},
    )
