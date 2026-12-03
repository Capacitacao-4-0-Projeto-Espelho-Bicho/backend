from flask import Blueprint, g, jsonify, request
from flasgger import swag_from
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.services.autorizacao import exigir_papeis
from app.services.engajamento_service import (
    CompetenciaNaoDisponivel, DadosEventoInvalidos, consultar_progresso, registrar_evento,
)


engajamento_bp = Blueprint('engajamento', __name__)


@engajamento_bp.get('/engajamento/progresso/<int:competencia_id>/<int:nivel_origem>')
@exigir_papeis('usuario', 'gestor', 'admin')
@swag_from('../docs/consultar_progresso_engajamento.yml')
def obter_progresso(competencia_id, nivel_origem):
    try:
        return jsonify(consultar_progresso(g.usuario_atual.id, competencia_id, nivel_origem))
    except DadosEventoInvalidos as exc:
        return jsonify(error=str(exc)), 400
    except CompetenciaNaoDisponivel as exc:
        return jsonify(error=str(exc)), 404


@engajamento_bp.post('/engajamento/eventos')
@exigir_papeis('usuario', 'gestor', 'admin')
@swag_from('../docs/registrar_evento_engajamento.yml')
def receber_evento():
    try:
        registrar_evento(g.usuario_atual.id, request.get_json(silent=True))
    except DadosEventoInvalidos as exc:
        return jsonify(error=str(exc)), 400
    except CompetenciaNaoDisponivel as exc:
        return jsonify(error=str(exc)), 404
    except IntegrityError:
        db.session.rollback()
        return jsonify(error='Conflito ao registrar o evento.'), 409
    return '', 204
