"""Evento de engajamento vinculado à conta do Capacitação."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.extensions import db


class EventoUsuario(db.Model):
    __tablename__ = 'evento_usuario'
    usuario_id = db.Column(sa.Integer, sa.ForeignKey('capacitacao.usuario.id', ondelete='CASCADE'), primary_key=True)
    evento_id = db.Column(UUID(as_uuid=True), primary_key=True)
    nome_evento = db.Column(sa.Text, nullable=False)
    competencia_id = db.Column(sa.Integer, sa.ForeignKey('capacitacao.competencia.id'))
    nivel_origem = db.Column(sa.SmallInteger)
    ocorrido_em = db.Column(sa.DateTime(timezone=True), nullable=False)
    recebido_em = db.Column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
    dados = db.Column(JSONB, nullable=False, server_default=sa.text("'{}'::jsonb"))

    __table_args__ = (
        sa.CheckConstraint("btrim(nome_evento) <> ''"),
        sa.CheckConstraint("nivel_origem BETWEEN 1 AND 4"),
        sa.CheckConstraint("nivel_origem IS NULL OR competencia_id IS NOT NULL"),
        sa.CheckConstraint("jsonb_typeof(dados) = 'object'"),
        sa.Index('evento_usuario_historico_idx', usuario_id, ocorrido_em.desc()),
        {'schema': 'engajamento'},
    )
