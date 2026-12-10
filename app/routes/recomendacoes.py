from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from flasgger import swag_from
from sqlalchemy.exc import IntegrityError

from app.services import recomendador as servico
from app.services.autorizacao import exigir_papeis

recomendacoes_bp = Blueprint('recomendacoes', __name__)


def ler_dados():
    """Corpo JSON nas rotas que gravam; no GET, só o `nivel` de teste da query string
    (aceito apenas com DEBUG, como no corpo)."""
    if request.method == 'GET':
        nivel = request.args.get('nivel')
        if nivel is None or not current_app.config['DEBUG']:
            return {}
        try:
            return {'nivel': int(nivel)}
        except ValueError:
            raise servico.DadosInvalidos('nivel deve ser de 1 a 4.') from None
    return request.get_json(silent=True) if request.get_data() else {}


def rota(func):
    @wraps(func)
    @exigir_papeis('usuario', 'gestor', 'admin')
    def wrapper(**kwargs):
        try:
            dados = ler_dados()
            situacao = servico.ler_situacao(dados, permitir_nivel=current_app.config['DEBUG'])
            return jsonify(func(g.usuario_atual.id, dados, situacao, **kwargs)), 200
        except servico.DadosInvalidos as exc:
            return jsonify(error=str(exc)), 400
        except servico.NaoEncontrado as exc:
            return jsonify(error=str(exc)), 404
        except servico.Conflito as exc:
            return jsonify(error=str(exc)), 409
        except IntegrityError:
            return jsonify(error='Conflito ao salvar. Nenhuma alteração foi aplicada.'), 409
    return wrapper


@recomendacoes_bp.get('/usuarios/me/competencias/<int:competencia_id>/recomendacoes')
@rota
@swag_from('../docs/consultar_recomendacoes.yml')
def consultar(usuario_id, dados, situacao, competencia_id):
    _, nivel = situacao
    return servico.consultar_tarefas(usuario_id, competencia_id, nivel)


@recomendacoes_bp.post('/usuarios/me/competencias/<int:competencia_id>/recomendacoes')
@rota
@swag_from('../docs/recomendar_tarefas.yml')
def recomendar(usuario_id, dados, situacao, competencia_id):
    tempo, nivel = situacao
    return servico.selecionar_tarefas(usuario_id, competencia_id, nivel, tempo=tempo)


@recomendacoes_bp.patch('/usuarios/me/recomendacoes/<int:recomendacao_id>')
@rota
@swag_from('../docs/decidir_recomendacao.yml')
def decidir(usuario_id, dados, situacao, recomendacao_id):
    return servico.decidir(usuario_id, recomendacao_id, dados, situacao)


@recomendacoes_bp.post('/usuarios/me/habilidades/<int:habilidade_id>/recomendacoes/refazer')
@rota
@swag_from('../docs/refazer_recomendacoes.yml')
def refazer(usuario_id, dados, situacao, habilidade_id):
    return servico.refazer(usuario_id, habilidade_id, situacao)


@recomendacoes_bp.post('/usuarios/me/habilidades/<int:habilidade_id>/recomendacoes/desfazer')
@rota
@swag_from('../docs/desfazer_refazer.yml')
def desfazer(usuario_id, dados, situacao, habilidade_id):
    return servico.desfazer_refazer(usuario_id, habilidade_id, situacao)


@recomendacoes_bp.post('/usuarios/me/competencias/<int:competencia_id>/nivel/retorno')
@rota
@swag_from('../docs/responder_retorno.yml')
def responder_retorno(usuario_id, dados, situacao, competencia_id):
    return servico.responder_retorno(usuario_id, competencia_id, dados, situacao)


@recomendacoes_bp.post('/usuarios/me/competencias/<int:competencia_id>/nivel/mudanca')
@rota
@swag_from('../docs/responder_mudanca.yml')
def responder_mudanca(usuario_id, dados, situacao, competencia_id):
    return servico.responder_mudanca(usuario_id, competencia_id, dados, situacao)
