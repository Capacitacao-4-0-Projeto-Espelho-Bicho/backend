"""GET /api/usuarios/me: dados da conta logada e o perfil de prática."""
import json
import os
import unittest

from flask_jwt_extended import create_access_token

from app import create_app
from app.extensions import db
from app.models import PerfilUsuario, User, UsuarioCompetencia


@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), 'Requer PostgreSQL descartável')
class MeuUsuarioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app({'TESTING': True, 'DEBUG': False,
                              'SQLALCHEMY_DATABASE_URI': os.environ['TEST_DATABASE_URL'],
                              'JWT_SECRET_KEY': 'chave-exclusiva-de-testes-com-mais-de-32-caracteres'})

    def setUp(self):
        self.ctx = self.app.app_context(); self.ctx.push()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.rollback()
        db.session.remove(); self.ctx.pop()

    def criar(self, tempo=None, papel='usuario', ativo=True):
        n = len(db.session.scalars(db.select(User.id)).all())
        u = User(nome='Maria Teste', email=f'{self._testMethodName}.{n}@usuarios.com', senha_hash='segredo',
                 papel=papel, ativo=ativo)
        db.session.add(u); db.session.flush()
        if tempo:
            db.session.add(PerfilUsuario(usuario_id=u.id, ambiente='individual', tempo=tempo,
                                         recursos='nenhum', interlocutores='sozinho'))
        db.session.commit()
        return u.id

    def eu(self, usuario_id):
        h = {'Authorization': 'Bearer ' + create_access_token(identity=str(usuario_id))}
        return self.client.get('/api/usuarios/me', headers=h)

    def test_devolve_conta_e_perfil_sem_senha(self):
        uid = self.criar('ate_15_min')
        r = self.eu(uid)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual({k: r.json[k] for k in ('id', 'nome', 'papel')}, {'id': uid, 'nome': 'Maria Teste', 'papel': 'usuario'})
        self.assertTrue(r.json['email'].endswith('@usuarios.com'))
        perfil = r.json['perfil']
        self.assertEqual((perfil['tempo'], perfil['faixa_tempo']), ('ate_15_min', 1))
        self.assertEqual((perfil['ambiente'], perfil['recursos'], perfil['interlocutores']),
                         ('individual', 'nenhum', 'sozinho'))
        self.assertIsNotNone(perfil['atualizado_em'])
        self.assertEqual(set(r.json), {'id', 'nome', 'email', 'papel', 'perfil'})  # nada de senha_hash
        self.assertNotIn('segredo', json.dumps(r.json))

    def test_faixas_e_perfil_ausente(self):
        for tempo, faixa in (('15_a_45_min', 2), ('mais_45_min', 3), ('qualquer', None)):
            self.assertEqual(self.eu(self.criar(tempo)).json['perfil']['faixa_tempo'], faixa, tempo)
        self.assertIsNone(self.eu(self.criar()).json['perfil'])

    def test_tempo_trocado_na_subtrilha_aparece(self):
        uid = self.criar('ate_15_min')
        db.session.add(UsuarioCompetencia(usuario_id=uid, competencia_id=3)); db.session.commit()
        h = {'Authorization': 'Bearer ' + create_access_token(identity=str(uid))}
        r = self.client.post('/api/usuarios/me/competencias/3/recomendacoes', json={'tempo': 3}, headers=h)
        self.assertEqual(r.status_code, 200, r.json)
        perfil = self.eu(uid).json['perfil']
        self.assertEqual((perfil['tempo'], perfil['faixa_tempo']), ('mais_45_min', 3))

    def test_acesso(self):
        self.assertEqual(self.client.get('/api/usuarios/me').status_code, 401)
        self.assertEqual(self.eu(self.criar('ate_15_min', ativo=False)).status_code, 401)
        self.assertEqual(self.eu(2147483000).status_code, 401)
        for papel in ('gestor', 'admin'):
            r = self.eu(self.criar('ate_15_min', papel=papel))
            self.assertEqual((r.status_code, r.json['papel']), (200, papel))
