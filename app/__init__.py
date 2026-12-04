# Aqui é criado o app flask
from flask import Flask, request
from flask_jwt_extended import verify_jwt_in_request

from .config import Config
from .extensions import db, jwt
from flasgger import Swagger


def create_app(config=None):
    app = Flask(__name__)

    app.config.from_object(Config)
    if config:
        app.config.update(config)

    db.init_app(app)
    jwt.init_app(app)

    @app.after_request
    def permitir_origens_da_api(response):
        if request.path != "/api" and not request.path.startswith("/api/"):
            return response
        response.vary.add("Origin")
        origem = request.headers.get("Origin")
        if origem in app.config["CORS_ALLOWED_ORIGINS"]:
            response.headers["Access-Control-Allow-Origin"] = origem
            if request.method == "OPTIONS":
                response.headers["Access-Control-Allow-Methods"] = response.headers.get("Allow", "")
                response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        return response

    # Rotas públicas que não exigem autenticação (login é onde o usuário recebe 
    # o token JWT pela primeira vez)
    rotas_publicas = frozenset({"auth.login", "auth.register"})

    @app.before_request
    def exigir_autenticacao():
        # Novas rotas da API exigem JWT sem depender de decoradores individuais.
        if request.method == "OPTIONS":
            return
        if request.path != "/api" and not request.path.startswith("/api/"):
            return
        if request.endpoint in rotas_publicas:
            return
        verify_jwt_in_request()

    # Registra os modelos no SQLAlchemy
    from app import models

    swagger_config = {
        "headers": [],
        "specs": [
            {
                "endpoint": "apispec_1",
                "route": "/apispec_1.json",
                "rule_filter": lambda rule: True,
                "model_filter": lambda tag: True,
            }
        ],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/dev",
    }

    swagger_template = {
        "swagger": "2.0",
        "securityDefinitions": {
            "BearerAuth": {
                "type": "apiKey",
                "name": "Authorization",
                "in": "header",
                "description": "Informe Bearer seguido de um espaço e do token retornado pelo login.",
            }
        },
    }
    Swagger(app, config=swagger_config, template=swagger_template)

    from .routes.auth import auth_bp
    from .routes.catalogo import catalogo_bp
    from .routes.atividades import atividades_bp
    from .routes.usuarios import usuarios_bp
    from .routes.tarefas import tarefas_bp
    from .routes.nivelamento import nivelamento_bp
    from .routes.recomendacoes import recomendacoes_bp
    from .routes.engajamento import engajamento_bp
    from .cli import registrar_comandos

    app.register_blueprint(
        auth_bp,
        url_prefix="/api/auth"
    )

    app.register_blueprint(catalogo_bp, url_prefix="/api")
    app.register_blueprint(atividades_bp, url_prefix="/api")
    app.register_blueprint(usuarios_bp, url_prefix="/api")
    app.register_blueprint(tarefas_bp, url_prefix="/api")
    app.register_blueprint(nivelamento_bp, url_prefix="/api")
    app.register_blueprint(recomendacoes_bp, url_prefix="/api")
    app.register_blueprint(engajamento_bp, url_prefix="/api")
    registrar_comandos(app)

    return app


# def create_app():
#     app = Flask(__name__)

#     @app.get("/")
#     def home():
#         return {
#             "message": "Backend funcionando!"
#         }

#     return app
