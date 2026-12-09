"""Tarefas escolhidas pelo random forest e gravadas em recomendacao."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest import mock

from flask_jwt_extended import create_access_token
import sqlalchemy as sa

from app import create_app
from app.extensions import db
from app.models import (
    Atividade, AtividadeAlternativa, AtividadeQuestao, AvaliacaoUsuario, Execucao, ExecucaoQuestao,
    FeedbackAtividade, HistoricoPerfil, PerfilUsuario, ProgressoUsuario, Recomendacao, RespostaAtividade, User,
    UsuarioCompetencia,
)
from app.services import nivel_estimado, recomendador as servico

RAIZ = Path(__file__).resolve().parents[1]
# As respostas de uma sub-trilha também trazem o nível em uso e as sugestões (nivel_estimado.resumo).
CAMPOS_DO_NIVEL = ('nivel_atual', 'sugestao_retorno', 'sugestao_mudanca')


def so_subtrilha(resposta):
    return {k: v for k, v in resposta.items() if k not in CAMPOS_DO_NIVEL}


class RankingTest(unittest.TestCase):
    def test_72_situacoes_ordenadas_e_cabem_no_tempo(self):
        tarefas, ranking, regra = servico.catalogo()
        self.assertEqual((len(tarefas), len(ranking), regra), (60, 72, 'rf_tarefas_v1'))
        nivel_certo = 0
        for chave, lista in ranking.items():
            h, nivel, tempo = map(int, chave.split('|'))
            notas = [n for _, n in lista]
            self.assertEqual(notas, sorted(notas, reverse=True))
            self.assertEqual(len({c for c, _ in lista}), 10)
            self.assertTrue(all(tarefas[c]['habilidadeId'] == h for c, _ in lista))
            self.assertLessEqual(tarefas[lista[0][0]]['tempo'], tempo, chave)
            nivel_certo += tarefas[lista[0][0]]['nivel'] == nivel
        self.assertGreaterEqual(nivel_certo / 72, 0.9)

    def test_valores_fora_da_faixa(self):
        self.assertEqual(servico.ranquear(20, 1, 1), [])
        self.assertEqual(servico.ranquear(11, 9, 0), servico.ranquear(11, 4, 1))


class ModeloDoNivelamento:
    """No lugar do modelo de nível: o nível é o do nivelamento (ou 1), como antes do modelo. Estes testes
    tratam das vagas, recusas e rodadas; o modelo de verdade é testado em test_nivel_estimado.py."""
    versao = 'teste_nivelamento'

    def estimar(self, dados):
        nivel = dados['nivel_inicial'] or 1
        return nivel, [1.0 if n <= nivel else 0.0 for n in (1, 2, 3, 4)]


@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), 'Requer PostgreSQL descartável')
class RecomendacoesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app({'TESTING': True, 'DEBUG': False,
                              'SQLALCHEMY_DATABASE_URI': os.environ['TEST_DATABASE_URL'],
                              'JWT_SECRET_KEY': 'chave-exclusiva-de-testes-com-mais-de-32-caracteres'})
        cls.modelo = mock.patch.object(nivel_estimado, 'modelo', return_value=ModeloDoNivelamento())
        cls.modelo.start()

    @classmethod
    def tearDownClass(cls):
        cls.modelo.stop()

    def setUp(self):
        self.ctx = self.app.app_context(); self.ctx.push()
        self.client = self.app.test_client()
        servico.carregar_tarefas()
        self.users = []
        for i in range(2):
            u = User(nome='Teste', email=f'{self._testMethodName}.{i}@recomendacao.com', senha_hash='x')
            db.session.add(u); db.session.flush()
            db.session.add(UsuarioCompetencia(usuario_id=u.id, competencia_id=3))
            self.users.append(u.id)
        db.session.commit()

    def tearDown(self):
        db.session.rollback()
        # não deixa as 60 atividades para os outros testes
        ids = sa.select(Atividade.id).where(Atividade.codigo.is_not(None))
        questoes = sa.select(AtividadeQuestao.id).where(AtividadeQuestao.atividade_id.in_(ids))
        for modelo in (FeedbackAtividade, RespostaAtividade, ExecucaoQuestao, Execucao):
            db.session.execute(sa.delete(modelo))
        db.session.execute(sa.delete(Recomendacao).where(Recomendacao.rodada.is_not(None)))
        db.session.execute(sa.delete(AtividadeAlternativa).where(AtividadeAlternativa.questao_id.in_(questoes)))
        db.session.execute(sa.delete(AtividadeQuestao).where(AtividadeQuestao.atividade_id.in_(ids)))
        db.session.execute(sa.delete(Atividade).where(Atividade.codigo.is_not(None)))
        db.session.commit()
        db.session.remove(); self.ctx.pop()

    def chamar(self, metodo, rota, dados=None, i=0):
        h = {'Authorization': 'Bearer ' + create_access_token(identity=str(self.users[i]))}
        return self.client.open('/api/usuarios/me/' + rota, method=metodo, json=dados, headers=h)

    def sub(self, dados=None, i=0, h=13):
        r = self.chamar('POST', 'competencias/3/recomendacoes', dados or {}, i)
        self.assertEqual(r.status_code, 200, r.json)
        return next(s for s in r.json['habilidades'] if s['habilidade_id'] == h)

    @staticmethod
    def resultado(rec, alternativa=1, utilidade=4):
        return {'respostas': [{'questao': q['ordem'], 'alternativa': alternativa} for q in rec['tarefa']['questoes']],
                'utilidade': utilidade}

    def decidir(self, rec, i=0, **dados):
        if dados.get('status') == 'concluida':
            dados = {**self.resultado(rec), **dados}
        return self.chamar('PATCH', f"recomendacoes/{rec['id']}", dados, i)

    def linhas(self, i=0, h=13):
        db.session.rollback()
        return servico.historico(self.users[i], h)

    def nivelar(self, nivel):
        av = AvaliacaoUsuario(usuario_id=self.users[0], competencia_id=3, status='concluida', nivel_id=nivel)
        db.session.add(av); db.session.flush()
        db.session.add(ProgressoUsuario(usuario_id=self.users[0], competencia_id=3, avaliacao_id=av.id,
                                        nivel_atual=nivel, pontuacao_total=5, pontuacao_maxima=10,
                                        total_tarefas=6, percentual_pontuacao=50))
        db.session.commit()
        return av.id

    @staticmethod
    def codigos(sub):
        return [t['tarefa']['codigo'] for t in sub['tarefas']]

    def perfil(self, tempo, i=0):
        db.session.add(PerfilUsuario(usuario_id=self.users[i], ambiente='individual', tempo=tempo,
                                     recursos='nenhum', interlocutores='sozinho'))
        db.session.commit()

    def tempo_no_perfil(self, i=0):
        db.session.rollback()
        return db.session.scalar(sa.select(PerfilUsuario.tempo).where(PerfilUsuario.usuario_id == self.users[i]))

    def historico_perfil(self, i=0):
        db.session.rollback()
        return [(h.tempo, h.origem) for h in db.session.scalars(sa.select(HistoricoPerfil).where(
            HistoricoPerfil.usuario_id == self.users[i]).order_by(HistoricoPerfil.id))]

    def recomendar(self, dados=None, i=0):
        r = self.chamar('POST', 'competencias/3/recomendacoes', dados or {}, i)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def test_carga_idempotente(self):
        self.assertEqual(servico.carregar_tarefas(), 0)
        self.assertEqual(db.session.scalar(sa.select(sa.func.count(Atividade.codigo))), 60)

    def test_grava_o_que_devolve_e_repetir_nao_duplica(self):
        r = self.chamar('POST', 'competencias/3/recomendacoes', {'tempo': 1})
        self.assertEqual([s['habilidade_id'] for s in r.json['habilidades']], [11, 12, 13, 14, 15, 16])
        s = self.sub({'tempo': 1})
        esperado = [c for c, _ in servico.ranquear(13, 1, 1)[:3]]
        self.assertEqual(self.codigos(s), esperado)
        self.assertEqual(s, self.sub({'tempo': 1}))
        ls = self.linhas()
        self.assertEqual([l.id for l in ls], [t['id'] for t in s['tarefas']])
        for l in ls:
            self.assertEqual((l.status, l.regra_usada, l.nivel_usado, l.tempo_usado, l.rodada, l.avaliacao_id),
                             ('gerada', 'rf_tarefas_v1', 1, 1, 1, None))
        self.assertNotIn('pontos', json.dumps(r.json))
        self.assertNotIn('pontuacao', json.dumps(r.json))

    def test_usa_nivelamento_e_troca_so_as_abertas(self):
        s = self.sub()
        self.decidir(s['tarefas'][0], status='concluida')
        av = self.nivelar(3)
        novo = self.sub()
        self.assertEqual(novo['nivel'], 3)
        self.assertEqual(novo['tarefas'][0]['id'], s['tarefas'][0]['id'])
        self.assertEqual([l.avaliacao_id for l in self.linhas() if l.status == 'gerada'], [av, av])
        self.assertEqual(sum(l.status == 'cancelada' for l in self.linhas()), 2)

    def test_tempo_vem_do_perfil(self):
        self.perfil('ate_15_min')
        self.perfil('mais_45_min', 1)
        self.assertEqual(self.recomendar()['tempo'], 1)
        self.assertEqual({l.tempo_usado for l in self.linhas()}, {1})
        self.assertEqual(self.recomendar(i=1)['tempo'], 3)
        self.assertEqual({l.tempo_usado for l in self.linhas(1)}, {3})
        # o perfil mudou por outro caminho (ex.: edição do perfil): as tarefas abertas se ajustam
        db.session.execute(sa.update(PerfilUsuario).where(PerfilUsuario.usuario_id == self.users[0])
                           .values(tempo='15_a_45_min'))
        db.session.commit()
        self.assertEqual(self.recomendar()['tempo'], 2)
        self.assertEqual({t['tempo'] for t in self.sub()['tarefas']}, {2})
        self.assertEqual(self.historico_perfil(), [('ate_15_min', 'onboarding')])

    def test_escolher_tempo_grava_no_perfil_e_vale_em_outro_aparelho(self):
        self.perfil('15_a_45_min')
        s = self.sub()
        self.assertEqual({t['tempo'] for t in s['tarefas']}, {2})
        self.assertEqual(self.decidir(s['tarefas'][0], status='concluida').status_code, 200)
        r = self.recomendar({'tempo': 3})
        self.assertEqual(r['tempo'], 3)
        self.assertEqual(self.tempo_no_perfil(), 'mais_45_min')
        self.assertEqual(self.historico_perfil(), [('15_a_45_min', 'onboarding')])
        novo = next(h for h in r['habilidades'] if h['habilidade_id'] == 13)
        self.assertEqual(novo['tarefas'][0]['status'], 'concluida')
        self.assertEqual({t['tempo'] for t in novo['tarefas'][1:]}, {3})
        # outro aparelho não manda tempo: recebe as mesmas tarefas e nada é cancelado
        canceladas = sum(l.status == 'cancelada' for l in self.linhas())
        self.assertEqual(self.sub(), novo)
        self.assertEqual(sum(l.status == 'cancelada' for l in self.linhas()), canceladas)
        # repetir a mesma faixa não gera histórico; a decisão também pode trazer a faixa
        self.recomendar({'tempo': 3})
        self.assertEqual(len(self.historico_perfil()), 1)
        self.assertEqual(self.decidir(novo['tarefas'][1], status='pulada', tempo=1).status_code, 200)
        self.assertEqual(self.tempo_no_perfil(), 'ate_15_min')
        self.assertEqual(self.historico_perfil(),
                         [('15_a_45_min', 'onboarding'), ('mais_45_min', 'recomendacao')])

    def test_sem_perfil_ou_valor_desconhecido_usa_faixa_2(self):
        self.assertEqual(self.recomendar()['tempo'], 2)
        # sem perfil, a faixa do corpo vale só para esta chamada
        self.assertEqual(self.recomendar({'tempo': 1})['tempo'], 1)
        self.assertIsNone(self.tempo_no_perfil())
        self.assertEqual(self.recomendar()['tempo'], 2)
        self.perfil('qualquer', 1)
        self.assertEqual(self.recomendar(i=1)['tempo'], 2)
        self.assertEqual(self.tempo_no_perfil(1), 'qualquer')

    def test_mudar_tempo_preserva_concluida(self):
        s = self.sub({'tempo': 2})
        self.assertEqual(self.decidir(s['tarefas'][0], status='concluida').status_code, 200)
        novo = self.sub({'tempo': 1})
        self.assertEqual(novo['tarefas'][0]['status'], 'concluida')
        self.assertEqual({t['tempo'] for t in novo['tarefas'][1:]}, {1})
        self.assertEqual(len(set(self.codigos(novo))), 3)

    def test_recusas_trocam_a_tarefa_e_ficam_gravadas(self):
        s = self.sub({'tempo': 3})
        r = self.decidir(s['tarefas'][0], status='recusada', motivo='tempo', tempo=3).json
        self.assertNotIn(self.codigos(s)[0], self.codigos(r))
        self.assertEqual(r['tarefas'][0]['tempo'], 2)
        self.assertIn('outra tarefa', r['tarefas'][0]['ajustada'])
        antiga = next(l for l in self.linhas() if l.id == s['tarefas'][0]['id'])
        self.assertEqual((antiga.status, antiga.motivo_recusa), ('recusada', 'tempo'))
        self.assertIsNotNone(antiga.data_decisao)
        self.assertEqual(r, self.sub({'tempo': 3}))

    def test_recusa_dificil_desce_nivel(self):
        self.nivelar(3)
        s = self.sub()
        r = self.decidir(s['tarefas'][0], status='recusada', motivo='dificil').json
        self.assertEqual(r['tarefas'][0]['nivel'], 2)

    def test_recusar_tudo_nao_quebra(self):
        s = self.sub()
        for _ in range(10):
            if not s['tarefas']:
                break
            r = self.decidir(s['tarefas'][0], status='recusada', motivo='outro')
            self.assertEqual(r.status_code, 200, r.json)
            s = r.json
        self.assertEqual(s['tarefas'], [])

    def test_pulada_fecha_a_vaga_e_decisao_e_idempotente(self):
        s = self.sub()
        t = s['tarefas'][0]
        r = self.decidir(t, status='pulada')
        self.assertEqual(r.json['tarefas'][0]['status'], 'pulada')
        self.assertEqual(self.decidir(t, status='pulada').json, r.json)
        self.assertEqual(self.decidir(t, status='concluida').status_code, 409)

    def test_refazer_e_desfazer(self):
        s = self.sub()
        self.decidir(s['tarefas'][0], status='concluida')
        antes = self.sub()
        rota = 'habilidades/13/recomendacoes/'
        self.assertEqual(self.chamar('POST', rota + 'desfazer').status_code, 409)
        r = self.chamar('POST', rota + 'refazer').json
        self.assertEqual(r['rodada'], 2)
        self.assertNotIn(self.codigos(s)[0], self.codigos(r))
        self.assertEqual(self.decidir(antes['tarefas'][1], status='concluida').status_code, 409)
        self.assertEqual(self.chamar('POST', rota + 'desfazer').json, antes)
        self.assertEqual(self.sub(), antes)
        r = self.chamar('POST', rota + 'refazer').json
        self.assertEqual(r['rodada'], 3)
        self.decidir(r['tarefas'][0], status='concluida')
        self.assertEqual(self.chamar('POST', rota + 'desfazer').status_code, 409)

    def test_varias_rodadas_repetem_quando_acabam_as_novas(self):
        self.nivelar(2)
        s = self.sub()
        for _ in range(5):
            for t in s['tarefas']:
                self.assertEqual(self.decidir(t, status='concluida').status_code, 200)
            s = self.chamar('POST', 'habilidades/13/recomendacoes/refazer').json
            self.assertEqual(len(set(self.codigos(s))), 3)

    def test_isolamento_e_acesso(self):
        s = self.sub()
        self.assertEqual(self.decidir(s['tarefas'][0], i=1, status='concluida').status_code, 404)
        self.assertEqual(self.linhas(1), [])
        self.assertEqual(self.chamar('POST', 'competencias/1/recomendacoes').status_code, 404)
        self.assertEqual(self.client.post('/api/usuarios/me/competencias/3/recomendacoes').status_code, 401)
        db.session.get(UsuarioCompetencia, (self.users[0], 3)).ativa = False
        db.session.commit()
        self.assertEqual(self.decidir(s['tarefas'][0], status='concluida').status_code, 404)

    def test_validacao(self):
        for dados in ([], {'tempo': 0}, {'tempo': 4}, {'tempo': '1'}, {'tempo': True}):
            self.assertEqual(self.chamar('POST', 'competencias/3/recomendacoes', dados).status_code, 400, dados)
        t = self.sub()['tarefas'][0]
        for dados in ({}, {'status': 'gerada'}, {'status': 'recusada'}, {'status': 'recusada', 'motivo': ' '},
                      {'status': 'pulada', 'motivo': 1}, {'status': 'recusada', 'motivo': 'x' * 501}):
            self.assertEqual(self.decidir(t, **dados).status_code, 400, dados)
        # fora do desenvolvimento, o nível do corpo é ignorado
        self.assertEqual(self.sub({'nivel': 4})['nivel'], 1)

    def test_competencia_sem_tarefas(self):
        db.session.add(UsuarioCompetencia(usuario_id=self.users[0], competencia_id=1)); db.session.commit()
        r = self.chamar('POST', 'competencias/1/recomendacoes')
        self.assertEqual((r.status_code, r.json['habilidades']), (200, []))

    # GET: lê as tarefas gravadas sem gravar nada

    def consultar(self, i=0, query=''):
        r = self.chamar('GET', 'competencias/3/recomendacoes' + query, None, i)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def todas_linhas(self, i=0):
        db.session.rollback()
        return db.session.scalars(sa.select(Recomendacao).where(Recomendacao.usuario_id == self.users[i])).all()

    def test_get_primeiro_acesso_nao_grava_e_depois_le_o_que_o_post_gravou(self):
        r = self.consultar()
        self.assertTrue(r['desatualizada'])
        self.assertEqual([s['habilidade_id'] for s in r['habilidades']], [11, 12, 13, 14, 15, 16])
        self.assertEqual({(s['rodada'], len(s['tarefas'])) for s in r['habilidades']}, {(0, 0)})
        self.assertEqual(self.todas_linhas(), [])
        gravado = self.recomendar()
        lido = self.consultar()
        self.assertFalse(lido['desatualizada'])
        self.assertEqual((lido['tempo'], lido['habilidades']), (gravado['tempo'], gravado['habilidades']))
        n = len(self.todas_linhas())
        self.assertEqual(self.consultar(), lido)
        self.assertEqual(len(self.todas_linhas()), n)

    def test_get_depois_do_nivelamento_pede_o_post_sem_cancelar_nada(self):
        s = self.sub()
        self.assertGreaterEqual(len(s['tarefas']), 2)
        self.decidir(s['tarefas'][0], status='concluida')
        self.nivelar(3)
        lido = self.consultar()
        self.assertTrue(lido['desatualizada'])
        sub = next(h for h in lido['habilidades'] if h['habilidade_id'] == 13)
        # a concluída continua; as abertas do nível 1 venceram e não vêm na resposta
        self.assertEqual([t['id'] for t in sub['tarefas']], [s['tarefas'][0]['id']])
        self.assertEqual([l.status for l in self.linhas()].count('cancelada'), 0)
        gravado = self.recomendar()
        lido = self.consultar()
        self.assertFalse(lido['desatualizada'])
        self.assertEqual(lido['habilidades'], gravado['habilidades'])

    def test_get_compara_com_nivel_e_tempo_ajustados_pelas_recusas(self):
        # tempo_usado/nivel_usado guardam a situação da escolha, já descontadas as recusas:
        # uma troca por "dificil" ou "tempo" não pode parecer desatualizada
        self.perfil('mais_45_min')
        self.nivelar(3)
        s = self.sub()
        self.assertEqual(s['tempo'], 3)
        r = self.decidir(s['tarefas'][0], status='recusada', motivo='dificil').json
        r = self.decidir(r['tarefas'][0], status='recusada', motivo='tempo').json
        t = r['tarefas'][0]
        self.assertEqual((t['ordem'], t['status'], t['nivel'], t['tempo']), (1, 'gerada', 2, 2))
        lido = self.consultar()
        self.assertFalse(lido['desatualizada'])
        self.assertEqual(next(h for h in lido['habilidades'] if h['habilidade_id'] == 13), so_subtrilha(r))
        self.assertEqual(self.tempo_no_perfil(), 'mais_45_min')
        self.assertEqual(self.historico_perfil(), [])

    def test_get_acesso_e_nivel_ignorado_fora_do_desenvolvimento(self):
        self.assertEqual(self.chamar('GET', 'competencias/1/recomendacoes').status_code, 404)
        self.assertEqual(self.client.get('/api/usuarios/me/competencias/3/recomendacoes').status_code, 401)
        for query in ('?nivel=4', '?nivel=abc'):
            self.assertEqual({h['nivel'] for h in self.consultar(query=query)['habilidades']}, {1})
        db.session.get(UsuarioCompetencia, (self.users[0], 3)).ativa = False
        db.session.commit()
        self.assertEqual(self.chamar('GET', 'competencias/3/recomendacoes').status_code, 404)

    def test_get_nivel_de_teste_em_desenvolvimento(self):
        dev = create_app({**self.app.config, 'DEBUG': True}).test_client()
        h = {'Authorization': 'Bearer ' + create_access_token(identity=str(self.users[0]))}
        rota = '/api/usuarios/me/competencias/3/recomendacoes'
        r = dev.get(rota + '?nivel=4', headers=h)
        self.assertEqual({s['nivel'] for s in r.json['habilidades']}, {4})
        for query in ('?nivel=abc', '?nivel=5'):
            self.assertEqual(dev.get(rota + query, headers=h).status_code, 400, query)

    def contar(self):
        db.session.rollback()
        return [db.session.scalar(sa.select(sa.func.count()).select_from(m))
                for m in (Execucao, ExecucaoQuestao, RespostaAtividade, FeedbackAtividade)]

    def test_concluir_grava_respostas_pontos_e_utilidade(self):
        t = self.sub()['tarefas'][0]
        original = servico.catalogo()[0][t['tarefa']['codigo']]
        n = len(original['questoes'])
        # uma alternativa diferente por questão, para conferir o vínculo de cada uma
        escolhas = {q['ordem']: 1 + i % 4 for i, q in enumerate(original['questoes'])}
        r = self.decidir(t, status='concluida', utilidade=5, duracao_seg=600,
                         respostas=[{'questao': q, 'alternativa': a} for q, a in reversed(escolhas.items())])
        self.assertEqual(r.status_code, 200, r.json)
        self.assertNotIn('pontuacao', json.dumps(r.json))
        self.assertEqual(self.contar(), [1, n, n, 1])
        e = db.session.scalar(sa.select(Execucao))
        pontos = {q['ordem']: {a['ordem']: a['pontos'] for a in q['alternativas']} for q in original['questoes']}
        total = sum(pontos[q][a] for q, a in escolhas.items())
        maximo = sum(max(p.values()) for p in pontos.values())
        self.assertEqual((e.recomendacao_id, e.status, e.pontuacao_total, e.pontuacao_maxima),
                         (t['id'], 'concluida', total, maximo))
        self.assertAlmostEqual(float(e.percentual_pontuacao), 100 * total / maximo, places=1)
        self.assertEqual((e.data_conclusao - e.data_inicio).total_seconds(), 600)
        salvas = db.session.execute(
            sa.select(AtividadeQuestao.ordem, AtividadeAlternativa.ordem, RespostaAtividade.pontuacao_obtida)
            .join(AtividadeQuestao, AtividadeQuestao.id == RespostaAtividade.questao_id)
            .join(AtividadeAlternativa, AtividadeAlternativa.id == RespostaAtividade.alternativa_id)).all()
        self.assertEqual({(q, a, int(p)) for q, a, p in salvas}, {(q, a, pontos[q][a]) for q, a in escolhas.items()})
        self.assertEqual(db.session.scalar(sa.select(FeedbackAtividade.avaliacao_likert)), 5)

    def test_repetir_conclusao_mantem_o_primeiro_resultado(self):
        t = self.sub()['tarefas'][0]
        self.decidir(t, status='concluida', utilidade=5)
        antes = self.contar()
        self.assertEqual(self.decidir(t, status='concluida', utilidade=1).status_code, 200)
        self.assertEqual(self.contar(), antes)
        self.assertEqual(db.session.scalar(sa.select(FeedbackAtividade.avaliacao_likert)), 5)

    def test_resultado_invalido_nao_grava_nada(self):
        t = self.sub()['tarefas'][0]
        certas = self.resultado(t)['respostas']
        for dados in ({'respostas': None}, {'respostas': []}, {'respostas': [1]}, {'respostas': certas[:-1]},
                      {'respostas': certas + [certas[0]]}, {'respostas': certas + [{'questao': 99, 'alternativa': 1}]},
                      {'respostas': certas[:-1] + [{**certas[-1], 'alternativa': 9}]},
                      {'respostas': certas[:-1] + [{**certas[-1], 'alternativa': 'A'}]},
                      {'utilidade': None}, {'utilidade': 0}, {'utilidade': 6}, {'utilidade': True},
                      {'utilidade': 3.5}, {'duracao_seg': -1}, {'duracao_seg': 'x'}):
            r = self.decidir(t, status='concluida', **dados)
            self.assertEqual(r.status_code, 400, dados)
            self.assertEqual(self.contar(), [0, 0, 0, 0])
            self.assertEqual({l.status for l in self.linhas()}, {'gerada'})

    def test_recusar_e_pular_nao_criam_execucao(self):
        s = self.sub()
        self.decidir(s['tarefas'][0], status='recusada', motivo='outro')
        self.decidir(s['tarefas'][1], status='pulada')
        self.assertEqual(self.contar(), [0, 0, 0, 0])

    def test_concluir_ao_mesmo_tempo_grava_uma_vez(self):
        t = self.sub()['tarefas'][0]
        barreira = Barrier(2)

        def concluir(_):
            with self.app.app_context():
                barreira.wait()
                return self.decidir(t, status='concluida').status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(concluir, range(2))), [200, 200])
        n = len(t['tarefa']['questoes'])
        self.assertEqual(self.contar(), [1, n, n, 1])

    def test_concorrencia_nao_duplica(self):
        barreira = Barrier(2)

        def pedir(_):
            with self.app.app_context():
                barreira.wait()
                return self.sub()
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(pedir, range(2))
        self.assertEqual(a, b)
        self.assertEqual(len(self.linhas()), 3)

    def test_migracao_pode_repetir(self):
        s = self.sub()
        with db.engine.begin() as c:
            c.exec_driver_sql((RAIZ / 'db/migrations/006_tarefas_recomendadas.sql').read_text())
        self.assertEqual(self.sub(), s)
