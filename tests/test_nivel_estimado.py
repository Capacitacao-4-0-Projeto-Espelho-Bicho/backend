"""Nível em uso e sugestões do modelo de nível (nivel_rf_v1): avaliador, entradas, motivo e o fluxo pela API."""
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import sqlalchemy as sa
from flask_jwt_extended import create_access_token

from app import create_app
from app.extensions import db
from app.models import (
    Atividade, AtividadeAlternativa, AtividadeQuestao, AvaliacaoUsuario, EstimativaNivel, EventoUsuario, Execucao,
    ExecucaoQuestao, FeedbackAtividade, ProgressoUsuario, Recomendacao, RespostaAtividade, User, UsuarioCompetencia,
)
from app.services import nivel_entradas, nivel_estimado, nivel_motivo, recomendador

RAIZ = Path(__file__).resolve().parents[1]

# Saídas do scikit-learn 1.6.1 (nivel_rf.prever) para os mesmos perfis, no protótipo.
REFERENCIAS = [
    ({'nivel_inicial': 3, 'tempo_disponivel_min': 30, 'vistas_anteriores': 12, 'concluidas_anteriores': 6,
      'taxa_conclusao_anterior': 0.5, 'tempo_medio_anterior_min': 31.5, 'pontuacao_media_anterior_pct': 52.0,
      'ultimo_nivel_concluido': 3, 'desistencias_14d': 3, 'nivel_medio_vistas_recentes': 3.0,
      'taxa_conclusao_recente': 0.2, 'nivel_medio_concluidas_recentes': 3.0, 'pontuacao_media_recente': 41.67},
     2, [1.0, 0.9716844050237556, 0.2909941613429252, 0.0015487749043431836]),
    ({'nivel_inicial': None, 'tempo_disponivel_min': 30, 'vistas_anteriores': 0, 'concluidas_anteriores': 0,
      'taxa_conclusao_anterior': None, 'tempo_medio_anterior_min': None, 'pontuacao_media_anterior_pct': None,
      'ultimo_nivel_concluido': None, 'desistencias_14d': 0, 'nivel_medio_vistas_recentes': None,
      'taxa_conclusao_recente': None, 'nivel_medio_concluidas_recentes': None, 'pontuacao_media_recente': None},
     2, [1.0, 0.8920019883641959, 0.6465635268806607, 0.228270845114835]),
    ({'nivel_inicial': 1, 'tempo_disponivel_min': 60, 'vistas_anteriores': 15, 'concluidas_anteriores': 14,
      'taxa_conclusao_anterior': 14 / 15, 'tempo_medio_anterior_min': 12.5, 'pontuacao_media_anterior_pct': 91.0,
      'ultimo_nivel_concluido': 3, 'desistencias_14d': 0, 'nivel_medio_vistas_recentes': 2.8,
      'taxa_conclusao_recente': 1.0, 'nivel_medio_concluidas_recentes': 2.8, 'pontuacao_media_recente': 94.0},
     3, [1.0, 0.9962341055232397, 0.9422186435622529, 0.5968147310078764]),
]


class AvaliadorTest(unittest.TestCase):
    def test_igual_ao_scikit_learn(self):
        modelo = nivel_estimado.modelo()
        self.assertEqual(modelo.versao, 'nivel_rf_v1')
        self.assertEqual(modelo.entradas, nivel_entradas.ENTRADAS)
        for entradas, nivel, chances in REFERENCIAS:
            obtido, obtidas = modelo.estimar(entradas)
            self.assertEqual(obtido, nivel)
            for a, b in zip(obtidas, chances):
                self.assertAlmostEqual(a, b, places=9)

    def test_sem_historico_devolve_o_nivelamento(self):
        vazio = dict(REFERENCIAS[1][0])
        for nivel in (1, 2, 3, 4):
            self.assertEqual(nivel_estimado.modelo().estimar({**vazio, 'nivel_inicial': nivel})[0], nivel)

    def test_entradas_como_no_prototipo(self):
        t0 = datetime(2026, 5, 1, 12)
        T = nivel_entradas.Tarefa
        tarefas = [
            T(1, 2, t0, t0 + timedelta(minutes=20), 1200, 80.0, None),
            T(2, 3, t0 + timedelta(days=1), None, None, None, t0 + timedelta(days=1, minutes=2)),  # recusada
            T(3, 3, t0 + timedelta(days=2), t0 + timedelta(days=9), 0, None, None),  # sem duração nem pontuação
            T(4, 4, None, None, None, None, None),  # nunca vista
            T(5, 1, t0 - timedelta(days=30), None, None, None, t0 - timedelta(days=30)),  # pulada há muito tempo
        ]
        entradas = nivel_entradas.calcular(tarefas, 3, '15_a_45_min', t0 + timedelta(days=10))
        self.assertEqual(entradas, {
            'nivel_inicial': 3, 'tempo_disponivel_min': 30, 'vistas_anteriores': 4, 'concluidas_anteriores': 2,
            'taxa_conclusao_anterior': 0.5, 'tempo_medio_anterior_min': 20.0, 'pontuacao_media_anterior_pct': 80.0,
            'ultimo_nivel_concluido': 3, 'desistencias_14d': 1, 'nivel_medio_vistas_recentes': 2.25,
            'taxa_conclusao_recente': 0.5, 'nivel_medio_concluidas_recentes': 2.5, 'pontuacao_media_recente': 80.0,
        })
        self.assertEqual(nivel_entradas.calcular([], None, None, t0)['tempo_disponivel_min'], 30)


class ModeloFixo:
    """No lugar do modelo de nível: sempre o mesmo nível, com chances que não dependem das entradas."""
    versao = 'teste_fixo'

    def __init__(self, nivel):
        self.nivel = nivel

    def estimar(self, entradas):
        return self.nivel, [1.0 if n <= self.nivel else 0.0 for n in (1, 2, 3, 4)]


class ModeloDeUmaEntrada:
    """Chances que só dependem de uma entrada: P(nível >= 3) = inicio + passo * valor."""
    versao = 'teste_uma_entrada'

    def __init__(self, campo, inicio, passo):
        self.campo, self.inicio, self.passo = campo, inicio, passo

    def estimar(self, entradas):
        p3 = min(max(self.inicio + self.passo * (entradas[self.campo] or 0), 0.0), 1.0)
        chances = [1.0, 1.0, p3, 0.0]
        return max(n for n, c in zip((1, 2, 3, 4), chances) if c >= 0.7), chances


class MotivoTest(unittest.TestCase):
    BASE = {**REFERENCIAS[0][0], 'desistencias_14d': 0, 'taxa_conclusao_recente': 0.8, 'pontuacao_media_recente': 60.0}

    def test_descida_por_desistencias(self):
        modelo = ModeloDeUmaEntrada('desistencias_14d', 0.95, -0.15)
        agora = {**self.BASE, 'desistencias_14d': 3}
        self.assertEqual(modelo.estimar(agora)[0], 2)
        self.assertEqual(nivel_motivo.motivo(modelo, agora, self.BASE, 3, 2),
                         'Você recusou ou pulou três tarefas nos últimos 14 dias.')

    def test_subida_por_nota(self):
        modelo = ModeloDeUmaEntrada('pontuacao_media_recente', 0.0, 0.01)
        agora = {**self.BASE, 'pontuacao_media_recente': 92.4}
        self.assertEqual(modelo.estimar(agora)[0], 3)
        self.assertEqual(nivel_motivo.motivo(modelo, agora, self.BASE, 2, 3),
                         'Sua nota média nas últimas tarefas concluídas foi 92%.')

    def test_conclusoes_recentes(self):
        modelo = ModeloDeUmaEntrada('taxa_conclusao_recente', 0.0, 1.0)
        agora = {**self.BASE, 'vistas_anteriores': 9, 'taxa_conclusao_recente': 0.2}
        self.assertEqual(nivel_motivo.motivo(modelo, agora, self.BASE, 3, 2),
                         'Das últimas 5 tarefas que você abriu, concluiu uma.')
        agora = {**agora, 'taxa_conclusao_recente': 0.0}
        self.assertEqual(nivel_motivo.motivo(modelo, agora, self.BASE, 3, 2),
                         'Das últimas 5 tarefas que você abriu, não concluiu nenhuma.')

    def test_mudanca_contra_a_direcao_nao_vira_motivo(self):
        # a nota subiu e o modelo (ao contrário) desceu: a frase da nota não explicaria a descida
        modelo = ModeloDeUmaEntrada('pontuacao_media_recente', 1.6, -0.01)
        agora = {**self.BASE, 'pontuacao_media_recente': 95.0}
        self.assertEqual(modelo.estimar(agora)[0], 2)
        self.assertEqual(nivel_motivo.motivo(modelo, agora, self.BASE, 3, 2), nivel_motivo.frase_geral(2))

    def test_sem_efeito_vale_a_frase_geral(self):
        agora = {**self.BASE, 'desistencias_14d': 4}
        self.assertEqual(nivel_motivo.motivo(ModeloFixo(2), agora, self.BASE, 3, 2),
                         'Pelas suas últimas tarefas, o nível 2 parece combinar mais com você agora.')

    def test_sem_historico_tem_todas_as_entradas(self):
        vazio = nivel_motivo.sem_historico(REFERENCIAS[0][0])
        self.assertEqual(vazio, {**REFERENCIAS[1][0], 'nivel_inicial': 3})
        self.assertEqual(nivel_estimado.modelo().estimar(vazio)[0], 3)


@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), 'Requer PostgreSQL descartável')
class NivelEstimadoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app({'TESTING': True, 'DEBUG': False,
                              'SQLALCHEMY_DATABASE_URI': os.environ['TEST_DATABASE_URL'],
                              'JWT_SECRET_KEY': 'chave-exclusiva-de-testes-com-mais-de-32-caracteres'})

    def setUp(self):
        self.ctx = self.app.app_context(); self.ctx.push()
        self.client = self.app.test_client()
        recomendador.carregar_tarefas()
        u = User(nome='Teste', email=f'{self._testMethodName}@nivel.com', senha_hash='x')
        db.session.add(u); db.session.flush()
        db.session.add(UsuarioCompetencia(usuario_id=u.id, competencia_id=3))
        db.session.commit()
        self.usuario = u.id

    def tearDown(self):
        db.session.rollback()
        ids = sa.select(Atividade.id).where(Atividade.codigo.is_not(None))
        questoes = sa.select(AtividadeQuestao.id).where(AtividadeQuestao.atividade_id.in_(ids))
        for modelo in (FeedbackAtividade, RespostaAtividade, ExecucaoQuestao, Execucao, EstimativaNivel):
            db.session.execute(sa.delete(modelo))
        db.session.execute(sa.delete(EventoUsuario).where(EventoUsuario.usuario_id == self.usuario))
        db.session.execute(sa.delete(Recomendacao).where(Recomendacao.rodada.is_not(None)))
        db.session.execute(sa.delete(AtividadeAlternativa).where(AtividadeAlternativa.questao_id.in_(questoes)))
        db.session.execute(sa.delete(AtividadeQuestao).where(AtividadeQuestao.atividade_id.in_(ids)))
        db.session.execute(sa.delete(Atividade).where(Atividade.codigo.is_not(None)))
        db.session.commit()
        db.session.remove(); self.ctx.pop()

    # ---------- ajudas ----------

    def chamar(self, metodo, rota, dados=None, status=200):
        h = {'Authorization': 'Bearer ' + create_access_token(identity=str(self.usuario))}
        r = self.client.open('/api/usuarios/me/' + rota, method=metodo, json=dados, headers=h)
        self.assertEqual(r.status_code, status, r.json)
        return r.json

    def nivelar(self, nivel):
        av = AvaliacaoUsuario(usuario_id=self.usuario, competencia_id=3, status='concluida', nivel_id=nivel,
                              data_conclusao=recomendador.agora())
        db.session.add(av); db.session.flush()
        db.session.merge(ProgressoUsuario(usuario_id=self.usuario, competencia_id=3, avaliacao_id=av.id,
                                          nivel_atual=nivel, pontuacao_total=5, pontuacao_maxima=10,
                                          total_tarefas=6, percentual_pontuacao=50))
        db.session.commit()

    def competencia(self):
        return next(c for c in self.chamar('GET', 'competencias') if c['competencia_id'] == 3)

    def recomendar(self):
        return self.chamar('POST', 'competencias/3/recomendacoes', {})

    def primeira_aberta(self):
        r = self.recomendar()
        return next(t for h in r['habilidades'] for t in h['tarefas'] if t['status'] == 'gerada')

    def respostas(self, rec, melhor):
        saida = []
        for q in rec['tarefa']['questoes']:
            alternativas = db.session.execute(
                sa.select(AtividadeAlternativa.ordem, AtividadeAlternativa.pontuacao).join(AtividadeQuestao).where(
                    AtividadeQuestao.atividade_id == rec['tarefa']['atividade_id'],
                    AtividadeQuestao.ordem == q['ordem'])).all()
            escolha = (max if melhor else min)(alternativas, key=lambda a: a.pontuacao)
            saida.append({'questao': q['ordem'], 'alternativa': escolha.ordem})
        return saida

    def concluir(self, melhor=True):
        rec = self.primeira_aberta()
        return self.chamar('PATCH', f"recomendacoes/{rec['id']}", {
            'status': 'concluida', 'respostas': self.respostas(rec, melhor), 'utilidade': 4,
            'duracao_seg': rec['tarefa']['duracao_min'] * 60 * (1 if melhor else 3)})

    def recusar_dificil(self):
        rec = self.primeira_aberta()
        return self.chamar('PATCH', f"recomendacoes/{rec['id']}", {'status': 'recusada', 'motivo': 'dificil'})

    def estimativas(self):
        db.session.rollback()
        return db.session.scalars(sa.select(EstimativaNivel).where(EstimativaNivel.usuario_id == self.usuario)
                                  .order_by(EstimativaNivel.id)).all()

    def envelhecer(self, dias):
        """Tudo o que a pessoa fez passa a ter acontecido `dias` antes."""
        p = {'u': self.usuario, 'd': timedelta(days=dias)}
        for sql in (
            "UPDATE capacitacao.execucao e SET data_inicio = e.data_inicio - :d, data_conclusao = e.data_conclusao - :d"
            " FROM capacitacao.recomendacao r WHERE r.id = e.recomendacao_id AND r.usuario_id = :u",
            "UPDATE capacitacao.recomendacao SET data_gerada = data_gerada - :d, data_inicio = data_inicio - :d,"
            " data_decisao = data_decisao - :d WHERE usuario_id = :u",
            "UPDATE capacitacao.avaliacao_usuario SET data_inicio = data_inicio - :d,"
            " data_conclusao = data_conclusao - :d WHERE usuario_id = :u",
            "UPDATE engajamento.evento_usuario SET ocorrido_em = ocorrido_em - :d, recebido_em = recebido_em - :d"
            " WHERE usuario_id = :u",
            "UPDATE capacitacao.estimativa_nivel SET criado_em = criado_em - :d WHERE usuario_id = :u",
        ):
            db.session.execute(sa.text(sql), p)
        db.session.commit()

    # ---------- testes ----------

    def test_sem_historico_vale_o_nivelamento_e_sem_ele_o_modelo(self):
        c = self.competencia()
        self.assertIsNone(c['nivelamento']['nivel'])
        self.assertEqual((c['nivel_atual']['id'], c['nivel_atual']['origem']), (2, 'modelo'))
        self.assertIsNone(c['sugestao_retorno'])
        self.assertIsNone(c['sugestao_mudanca'])
        self.nivelar(3)
        c = self.competencia()
        self.assertEqual(c['nivelamento']['nivel']['id'], 3)
        self.assertEqual(c['nivel_atual']['id'], 3)
        self.assertEqual(c['nivel_atual']['nome'], 'Intermediário')
        self.assertEqual(len(c['nivel_atual']['chance_pelo_menos']), 4)

    def test_get_nao_grava_e_abrir_so_grava_quando_muda(self):
        self.nivelar(3)
        lido = self.chamar('GET', 'competencias/3/recomendacoes')
        self.assertTrue(lido['desatualizada'])
        self.assertEqual(lido['nivel_atual']['id'], 3)
        self.assertEqual(self.estimativas(), [])
        r = self.recomendar()
        self.recomendar()
        linhas = self.estimativas()
        self.assertEqual([(e.gatilho, e.origem, e.nivel_vigente, e.nivel_nivelamento) for e in linhas],
                         [('abertura', 'modelo', 3, 3)])
        self.assertEqual(set(linhas[0].entradas), set(nivel_entradas.ENTRADAS))
        self.assertEqual(linhas[0].modelo_versao, 'nivel_rf_v1')
        tarefas = [t for h in r['habilidades'] for t in h['tarefas']]
        self.assertTrue(tarefas)
        for t in tarefas:
            self.assertEqual(t['regra'], 'nivel_rf_v1')
            self.assertAlmostEqual(t['nota'], r['nivel_atual']['chance_pelo_menos'][t['nivel'] - 1], places=4)

    def responder_mudanca(self, aceitar, status=200, **extra):
        return self.chamar('POST', 'competencias/3/nivel/mudanca', {'aceitar': aceitar, **extra}, status=status)

    def test_recusas_dificil_sugerem_descer_e_aceitar_desce(self):
        self.nivelar(3)
        for _ in range(4):
            sub = self.recusar_dificil()
        self.assertEqual(sub['nivel_atual']['id'], 3)  # o modelo sugere; o nível em uso não muda sozinho
        sugestao = sub['sugestao_mudanca']
        self.assertEqual(sugestao['direcao'], 'descer')
        self.assertLess(sugestao['nivel']['id'], 3)
        self.assertTrue(sugestao['motivo'].endswith('.'))
        c = self.competencia()
        self.assertEqual((c['nivel_atual']['id'], c['nivel_atual']['origem']), (3, 'mantido'))
        self.assertEqual(c['sugestao_mudanca'], sugestao)
        self.assertEqual(c['nivelamento']['nivel']['id'], 3)  # o nivelamento fica guardado
        self.assertEqual([e.gatilho for e in self.estimativas()].count('recusa'), 4)

        nivel = sugestao['nivel']['id']
        r = self.responder_mudanca(True, para=nivel)
        self.assertEqual((r['nivel_atual']['id'], r['nivel_atual']['origem']), (nivel, 'modelo'))
        self.assertIsNone(r['sugestao_mudanca'])
        abertas = [t for h in r['habilidades'] for t in h['tarefas'] if t['status'] == 'gerada']
        self.assertTrue(abertas)
        self.assertTrue(all(t['nivel'] <= nivel and t['tarefa']['nivel'] <= nivel for t in abertas))
        ultima = self.estimativas()[-1]
        self.assertEqual((ultima.gatilho, ultima.origem, ultima.nivel_anterior, ultima.nivel_vigente),
                         ('mudanca', 'mudanca_aceita', 3, nivel))
        self.assertEqual(ultima.motivo, sugestao['motivo'])
        self.assertEqual(self.competencia()['nivel_atual']['id'], nivel)
        self.responder_mudanca(True, status=409)  # não há mais sugestão

    def test_conclusoes_boas_sugerem_subir(self):
        self.nivelar(1)
        for _ in range(4):
            sub = self.concluir(melhor=True)
        self.assertEqual((sub['nivel'], sub['nivel_atual']['id']), (1, 1))
        self.assertEqual(sub['sugestao_mudanca']['direcao'], 'subir')
        self.assertGreater(sub['sugestao_mudanca']['nivel']['id'], 1)
        self.assertEqual([e.gatilho for e in self.estimativas()].count('conclusao'), 4)
        r = self.responder_mudanca(False)
        self.assertEqual((r['nivel_atual']['id'], r['sugestao_mudanca']), (1, None))
        self.assertEqual(self.estimativas()[-1].origem, 'mudanca_recusada')
        self.assertEqual(self.competencia()['nivel_atual']['id'], 1)

    def test_sugestao_espera_tres_decisoes_e_volta_depois_de_recusada(self):
        with mock.patch.object(nivel_estimado, 'modelo', return_value=ModeloFixo(2)):
            self.nivelar(3)
            self.assertIsNone(self.competencia()['sugestao_mudanca'])  # o nivelamento acabou de definir o nível
            self.responder_mudanca(True, status=409)
            for _ in range(2):
                self.assertIsNone(self.recusar_dificil()['sugestao_mudanca'])
            sub = self.recusar_dificil()
            self.assertEqual(sub['sugestao_mudanca'], {
                'nivel': {'id': 2, 'nome': 'Básico'}, 'direcao': 'descer',
                'motivo': 'Pelas suas últimas tarefas, o nível 2 parece combinar mais com você agora.'})
            self.chamar('POST', 'competencias/3/nivel/mudanca', {'aceitar': 'sim'}, status=400)
            self.responder_mudanca(True, status=400, para=0)
            self.responder_mudanca(True, status=409, para=1)  # a pessoa viu outra sugestão
            self.assertEqual(self.estimativas()[-1].gatilho, 'recusa')  # nada gravado
            r = self.responder_mudanca(False, para=2)
            self.assertEqual((r['nivel_atual']['id'], r['nivel_atual']['origem'], r['sugestao_mudanca']),
                             (3, 'mantido', None))
            for _ in range(2):
                self.assertIsNone(self.recusar_dificil()['sugestao_mudanca'])
            self.assertEqual(self.recusar_dificil()['sugestao_mudanca']['nivel']['id'], 2)
            self.nivelar(4)  # um nivelamento novo define o nível e recomeça a contagem
            c = self.competencia()
            self.assertEqual((c['nivel_atual']['id'], c['sugestao_mudanca']), (4, None))
            self.assertEqual(self.recomendar()['nivel_atual']['id'], 4)
            self.assertEqual(self.estimativas()[-1].nivel_vigente, 4)

    def test_repetir_a_decisao_nao_grava_de_novo(self):
        self.nivelar(2)
        rec = self.primeira_aberta()
        for _ in range(2):
            self.chamar('PATCH', f"recomendacoes/{rec['id']}", {'status': 'em_andamento'})
        self.assertEqual([e.gatilho for e in self.estimativas()].count('inicio'), 1)

    def test_ausencia_sugere_sem_baixar_e_recusar_mantem(self):
        self.nivelar(3)
        self.recomendar()
        self.assertIsNone(self.competencia()['sugestao_retorno'])
        self.chamar('POST', 'competencias/3/nivel/retorno', {'aceitar': True}, status=409)
        self.envelhecer(21)
        c = self.competencia()
        self.assertEqual(c['nivel_atual']['id'], 3)  # a ausência sozinha não muda o nível
        self.assertEqual(c['sugestao_retorno'], {'nivel': {'id': 2, 'nome': 'Básico'}})
        self.recomendar()  # voltar a usar não apaga a sugestão
        self.assertIsNotNone(self.competencia()['sugestao_retorno'])
        r = self.chamar('POST', 'competencias/3/nivel/retorno', {'aceitar': False})
        self.assertEqual(r['nivel_atual']['id'], 3)
        self.assertIsNone(r['sugestao_retorno'])
        self.assertIsNone(r['sugestao_mudanca'])
        self.assertIsNone(self.competencia()['sugestao_retorno'])
        self.assertEqual(self.estimativas()[-1].origem, 'retorno_recusado')

    def test_aceitar_a_volta_desce_e_depois_o_modelo_sugere_voltar(self):
        self.nivelar(3)
        self.recomendar()
        self.envelhecer(21)
        self.chamar('POST', 'competencias/3/nivel/retorno', {'aceita': True}, status=400)
        r = self.chamar('POST', 'competencias/3/nivel/retorno', {'aceitar': True})
        self.assertEqual((r['nivel_atual']['id'], r['nivel_atual']['origem']), (2, 'mantido'))
        self.assertIsNone(r['sugestao_retorno'])
        self.assertIsNone(r['sugestao_mudanca'])  # logo depois da resposta, o modelo não sugere
        abertas = [t for h in r['habilidades'] for t in h['tarefas'] if t['status'] == 'gerada']
        self.assertTrue(abertas and all(t['nivel'] <= 2 for t in abertas))
        for _ in range(2):
            sub = self.concluir(melhor=True)
            self.assertEqual((sub['nivel'], sub['sugestao_mudanca']), (2, None))
        sub = self.concluir(melhor=True)
        self.assertEqual(sub['nivel'], 2)  # voltar ao nível de antes também é uma sugestão
        self.assertEqual(sub['sugestao_mudanca']['direcao'], 'subir')
        r = self.responder_mudanca(True)
        self.assertGreater(r['nivel_atual']['id'], 2)

    def test_migracoes_009_e_010_podem_repetir(self):
        for _ in range(2):
            with db.engine.begin() as c:
                for nome in ('009_estimativa_nivel.sql', '010_mudanca_nivel.sql'):
                    c.exec_driver_sql((RAIZ / 'db/migrations' / nome).read_text())
