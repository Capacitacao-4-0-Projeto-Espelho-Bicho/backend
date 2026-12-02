from flask import Blueprint, g, jsonify, request
from flasgger import swag_from

from app.extensions import db
from app.models import User
from app.services.autorizacao import exigir_papeis
from app.services.recomendador import FAIXA_DO_PERFIL

usuarios_bp = Blueprint('usuarios', __name__)


@usuarios_bp.get('/usuarios/me')
@exigir_papeis('usuario', 'gestor', 'admin')
@swag_from('../docs/meu_usuario.yml')
def meu_usuario():
    """Dados da conta logada e o perfil de prática do cadastro (sem senha)."""
    usuario = g.usuario_atual
    perfil = usuario.perfil
    return jsonify(
        id=usuario.id, nome=usuario.nome, email=usuario.email, papel=usuario.papel,
        perfil=None if perfil is None else {
            'ambiente': perfil.ambiente,
            'tempo': perfil.tempo,
            # a mesma faixa (1 a 3) que o recomendador usa; null se o valor não tem faixa
            'faixa_tempo': FAIXA_DO_PERFIL.get(perfil.tempo),
            'recursos': perfil.recursos,
            'interlocutores': perfil.interlocutores,
            'atualizado_em': perfil.atualizado_em.isoformat() if perfil.atualizado_em else None,
        },
    ), 200


@usuarios_bp.patch('/usuarios/<int:usuario_id>/papel')
@exigir_papeis('admin')
@swag_from('../docs/alterar_papel.yml')
def alterar_papel(usuario_id):
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict) or dados.get('papel') not in ('usuario', 'gestor', 'admin'):
        return jsonify(error='Informe papel: usuario, gestor ou admin.'), 400
    usuario = db.session.get(User, usuario_id)
    if usuario is None:
        return jsonify(error='Usuário não encontrado.'), 404
    usuario.papel = dados['papel']
    db.session.commit()
    return jsonify(id=usuario.id, papel=usuario.papel), 200
