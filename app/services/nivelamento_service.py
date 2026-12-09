"""Seleção de competências, respostas e resultado do nivelamento."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    User, Competencia, UsuarioCompetencia, AvaliacaoUsuario, AvaliacaoTarefa,
    Tarefa, Habilidade, Nivel, Alternativa, RespostaTarefa, ProgressoUsuario,
)
from app.services import nivel_estimado
from app.services.atividade_service import DadosInvalidos, inteiro


class NivelamentoIndisponivel(ValueError):
    pass


class CompetenciaNaoSelecionada(LookupError):
    pass


def bloquear_usuario(usuario_id):
    # Seleção e início usam o mesmo bloqueio para serializar chamadas concorrentes.
    db.session.execute(db.select(User.id).where(User.id == usuario_id).with_for_update()).one()


def listar_escolhidas(usuario_id):
    competencias = db.session.scalars(
        db.select(Competencia).join(UsuarioCompetencia,
            UsuarioCompetencia.competencia_id == Competencia.id).where(
                UsuarioCompetencia.usuario_id == usuario_id, UsuarioCompetencia.ativa.is_(True)
            ).order_by(UsuarioCompetencia.prioridade.nulls_last(), Competencia.id)
    ).all()
    if not competencias:
        return []
    avaliacoes = db.session.execute(
        db.select(AvaliacaoUsuario, Nivel).outerjoin(Nivel, Nivel.id == AvaliacaoUsuario.nivel_id).where(
            AvaliacaoUsuario.usuario_id == usuario_id,
            AvaliacaoUsuario.tipo == 'nivelamento',
            AvaliacaoUsuario.competencia_id.in_([c.id for c in competencias]),
        ).order_by(AvaliacaoUsuario.id.desc())
    ).all()
    recentes = {}
    for avaliacao, nivel in avaliacoes:
        recentes.setdefault(avaliacao.competencia_id, (avaliacao, nivel))
    resultado = []
    for competencia in competencias:
        avaliacao, nivel = recentes.get(competencia.id, (None, None))
        pendente = avaliacao is None or avaliacao.status == 'cancelada'
        resultado.append({
            'competencia_id': competencia.id, 'nome': competencia.nome,
            'descricao': competencia.descricao,
            'nivelamento': {
                'status': 'pendente' if pendente else avaliacao.status,
                'avaliacao_id': None if pendente else avaliacao.id,
                'nivel': {'id': nivel.id, 'nome': nivel.nome} if nivel and not pendente else None,
            },
            # nível em uso (modelo de nível; o nivelamento é uma das entradas) e sugestão depois de ausência
            **nivel_estimado.resumo(nivel_estimado.estimar(usuario_id, competencia.id)),
        })
    return resultado


def salvar_escolhidas(usuario_id, dados):
    try:
        if not isinstance(dados, dict) or not isinstance(dados.get('competencia_ids'), list):
            raise DadosInvalidos('Envie competencia_ids como uma lista de IDs.')
        ids = [inteiro(valor, 'competencia_ids') for valor in dados['competencia_ids']]
        if len(set(ids)) != len(ids):
            raise DadosInvalidos('competencia_ids não pode conter IDs repetidos.')
        bloquear_usuario(usuario_id)
        encontrados = set(db.session.scalars(db.select(Competencia.id).where(Competencia.id.in_(ids))).all())
        if encontrados != set(ids):
            raise DadosInvalidos('Uma ou mais competências não existem.')
        existentes = db.session.scalars(db.select(UsuarioCompetencia).where(
            UsuarioCompetencia.usuario_id == usuario_id
        )).all()
        prioridades = {competencia_id: ordem for ordem, competencia_id in enumerate(ids, 1)}
        for selecao in existentes:
            selecao.prioridade = prioridades.get(selecao.competencia_id)
            selecao.ativa = selecao.prioridade is not None
        cadastradas = {s.competencia_id for s in existentes}
        for competencia_id, prioridade in prioridades.items():
            if competencia_id not in cadastradas:
                db.session.add(UsuarioCompetencia(
                    usuario_id=usuario_id, competencia_id=competencia_id, prioridade=prioridade,
                ))
        db.session.flush()
        resultado = listar_escolhidas(usuario_id)
        db.session.commit()
        return resultado
    except Exception:
        db.session.rollback()
        raise


def serializar_avaliacao(avaliacao):
    respondidas = dict(db.session.execute(
        db.select(RespostaTarefa.tarefa_id, RespostaTarefa.alternativa_id)
        .where(RespostaTarefa.avaliacao_id == avaliacao.id)
    ).tuples().all())
    tarefas = db.session.scalars(
        db.select(Tarefa).join(AvaliacaoTarefa, AvaliacaoTarefa.tarefa_id == Tarefa.id)
        .join(Habilidade, Habilidade.id == Tarefa.habilidade_id)
        .where(AvaliacaoTarefa.avaliacao_id == avaliacao.id)
        .options(selectinload(Tarefa.alternativas))
        .order_by(Habilidade.ordem, Habilidade.id, Tarefa.ordem, Tarefa.id)
    ).all()
    return {
        'avaliacao_id': avaliacao.id, 'competencia_id': avaliacao.competencia_id,
        'status': avaliacao.status,
        'questoes': [
            {
                'id': tarefa.id, 'habilidade_id': tarefa.habilidade_id,
                'enunciado': tarefa.enunciado, 'instrucoes': tarefa.instrucoes,
                'ordem': tarefa.ordem, 'tempo_estimado_min': tarefa.tempo_estimado_min,
                **({'alternativa_escolhida_id': respondidas[tarefa.id]} if tarefa.id in respondidas else {}),
                'alternativas': [
                    {'id': a.id, 'texto': a.texto, 'ordem': a.ordem}
                    for a in sorted(tarefa.alternativas, key=lambda a: a.ordem)
                ],
            } for tarefa in tarefas
        ],
    }


def iniciar_nivelamento(usuario_id, competencia_id):
    try:
        bloquear_usuario(usuario_id)
        selecao = db.session.get(UsuarioCompetencia, (usuario_id, competencia_id))
        if selecao is None or not selecao.ativa:
            raise CompetenciaNaoSelecionada('Competência não selecionada pelo usuário.')
        aberta = db.session.scalar(db.select(AvaliacaoUsuario).where(
            AvaliacaoUsuario.usuario_id == usuario_id,
            AvaliacaoUsuario.competencia_id == competencia_id,
            AvaliacaoUsuario.status == 'em_andamento',
        ))
        if aberta is not None:
            if aberta.tipo != 'nivelamento':
                raise NivelamentoIndisponivel('Há uma reavaliação em andamento para esta competência.')
            resultado = serializar_avaliacao(aberta)
            db.session.commit()
            return resultado, 200
        concluida = db.session.scalar(db.select(AvaliacaoUsuario.id).where(
            AvaliacaoUsuario.usuario_id == usuario_id,
            AvaliacaoUsuario.competencia_id == competencia_id,
            AvaliacaoUsuario.tipo == 'nivelamento', AvaliacaoUsuario.status == 'concluida',
        ).limit(1))
        if concluida is not None:
            raise NivelamentoIndisponivel('O nivelamento desta competência já foi concluído.')
        candidatas = db.session.execute(
            db.select(Habilidade.id, Tarefa)
            .outerjoin(Tarefa, Tarefa.habilidade_id == Habilidade.id)
            .where(Habilidade.competencia_id == competencia_id)
            .options(selectinload(Tarefa.alternativas))
            .order_by(Habilidade.ordem, Habilidade.id, Tarefa.ordem, Tarefa.id)
        ).all()
        por_habilidade = {}
        for habilidade_id, tarefa in candidatas:
            selecionada = por_habilidade.setdefault(habilidade_id, None)
            if selecionada is None and tarefa is not None and len(tarefa.alternativas) >= 2:
                por_habilidade[habilidade_id] = tarefa
        if not por_habilidade:
            raise NivelamentoIndisponivel('A competência ainda não tem habilidades cadastradas.')
        faltantes = [str(habilidade_id) for habilidade_id, tarefa in por_habilidade.items() if tarefa is None]
        if faltantes:
            raise NivelamentoIndisponivel(
                'Falta uma questão de nivelamento completa nas habilidades: ' + ', '.join(faltantes) + '.'
            )
        tarefas = list(por_habilidade.values())
        maximos = {t.id: max(a.pontuacao for a in t.alternativas) for t in tarefas}
        total = sum(maximos.values(), Decimal('0'))
        if total <= 0:
            raise NivelamentoIndisponivel('O nivelamento precisa ter pontuação máxima maior que zero.')
        avaliacao = AvaliacaoUsuario(usuario_id=usuario_id, competencia_id=competencia_id,
                                    tipo='nivelamento', status='em_andamento', pontuacao_maxima=total)
        db.session.add(avaliacao)
        db.session.flush()
        db.session.add_all([
            AvaliacaoTarefa(avaliacao_id=avaliacao.id, tarefa_id=t.id, pontuacao_maxima=maximos[t.id])
            for t in tarefas
        ])
        db.session.flush()
        resultado = serializar_avaliacao(avaliacao)
        db.session.commit()
        return resultado, 201
    except Exception:
        db.session.rollback()
        raise


def obter_avaliacao_do_usuario(usuario_id, avaliacao_id):
    bloquear_usuario(usuario_id)
    avaliacao = db.session.scalar(db.select(AvaliacaoUsuario).where(
        AvaliacaoUsuario.id == avaliacao_id,
        AvaliacaoUsuario.usuario_id == usuario_id,
        AvaliacaoUsuario.tipo == 'nivelamento',
    ))
    if avaliacao is None:
        raise CompetenciaNaoSelecionada('Avaliação de nivelamento não encontrada.')
    return avaliacao


def salvar_resposta(usuario_id, avaliacao_id, tarefa_id, dados):
    if not isinstance(dados, dict):
        raise DadosInvalidos('Envie um objeto JSON com alternativa_id.')
    alternativa_id = inteiro(dados.get('alternativa_id'), 'alternativa_id')
    try:
        avaliacao = obter_avaliacao_do_usuario(usuario_id, avaliacao_id)
        vinculo = db.session.get(AvaliacaoTarefa, (avaliacao.id, tarefa_id))
        if vinculo is None:
            raise CompetenciaNaoSelecionada('Questão não encontrada nesta avaliação.')
        resposta = db.session.scalar(db.select(RespostaTarefa).where(
            RespostaTarefa.avaliacao_id == avaliacao.id, RespostaTarefa.tarefa_id == tarefa_id,
        ))
        repetida = resposta is not None and resposta.alternativa_id == alternativa_id
        if avaliacao.status != 'em_andamento' and not (avaliacao.status == 'concluida' and repetida):
            raise NivelamentoIndisponivel('A avaliação não aceita novas respostas.')
        if not repetida:
            alternativa = db.session.get(Alternativa, alternativa_id)
            if alternativa is None or alternativa.tarefa_id != tarefa_id:
                raise DadosInvalidos('A alternativa deve pertencer à questão informada.')
            if alternativa.pontuacao > vinculo.pontuacao_maxima:
                raise NivelamentoIndisponivel('A pontuação da alternativa excede o máximo salvo para a questão.')
            if resposta is None:
                resposta = RespostaTarefa(avaliacao_id=avaliacao.id, tarefa_id=tarefa_id)
                db.session.add(resposta)
            resposta.alternativa_id = alternativa.id
            resposta.pontuacao_obtida = alternativa.pontuacao
        db.session.commit()
        return {'avaliacao_id': avaliacao_id, 'tarefa_id': tarefa_id, 'alternativa_id': alternativa_id}
    except Exception:
        db.session.rollback()
        raise


def concluir_nivelamento(usuario_id, avaliacao_id):
    try:
        avaliacao = obter_avaliacao_do_usuario(usuario_id, avaliacao_id)
        if avaliacao.status == 'concluida':
            nivel = db.session.get(Nivel, avaliacao.nivel_id) if avaliacao.nivel_id is not None else None
            if nivel is None or None in (
                avaliacao.pontuacao_total, avaliacao.pontuacao_maxima, avaliacao.percentual_pontuacao,
            ):
                raise NivelamentoIndisponivel('A avaliação concluída não tem resultado registrado.')
        elif avaliacao.status == 'em_andamento':
            pontos = db.session.scalars(
                db.select(RespostaTarefa.pontuacao_obtida)
                .select_from(AvaliacaoTarefa)
                .outerjoin(RespostaTarefa, (RespostaTarefa.avaliacao_id == AvaliacaoTarefa.avaliacao_id)
                           & (RespostaTarefa.tarefa_id == AvaliacaoTarefa.tarefa_id))
                .where(AvaliacaoTarefa.avaliacao_id == avaliacao.id)
            ).all()
            if not pontos or None in pontos:
                raise NivelamentoIndisponivel('Responda a todas as questões antes de concluir.')
            total = sum(pontos, Decimal('0'))
            maximo = avaliacao.pontuacao_maxima
            if maximo is None or not 0 < maximo or total > maximo:
                raise NivelamentoIndisponivel('A avaliação tem pontuação máxima inconsistente.')
            percentual = (total * 100 / maximo).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            niveis = db.session.scalars(db.select(Nivel).where(
                Nivel.pontuacao_minima <= percentual, Nivel.pontuacao_maxima >= percentual,
            )).all()
            if len(niveis) != 1:
                raise NivelamentoIndisponivel('O percentual precisa corresponder a exatamente um nível do catálogo.')
            nivel = niveis[0]
            agora = datetime.now(timezone.utc).replace(tzinfo=None)
            avaliacao.status = 'concluida'
            avaliacao.data_conclusao = agora
            avaliacao.pontuacao_total = total
            avaliacao.percentual_pontuacao = percentual
            avaliacao.nivel_id = nivel.id

            progresso = db.session.get(ProgressoUsuario, (usuario_id, avaliacao.competencia_id))
            if progresso is None:
                progresso = ProgressoUsuario(usuario_id=usuario_id, competencia_id=avaliacao.competencia_id)
                db.session.add(progresso)
            progresso.avaliacao_id = avaliacao.id
            progresso.nivel_atual = nivel.id
            progresso.pontuacao_total = total
            progresso.pontuacao_maxima = maximo
            progresso.percentual_pontuacao = percentual
            progresso.total_tarefas = len(pontos)
            progresso.data_ultima_avaliacao = agora
        else:
            raise NivelamentoIndisponivel('A avaliação não pode ser concluída.')

        resultado = {
            'avaliacao_id': avaliacao.id, 'competencia_id': avaliacao.competencia_id,
            'status': avaliacao.status, 'nivel': {'id': nivel.id, 'nome': nivel.nome},
            'pontuacao_total': float(avaliacao.pontuacao_total),
            'pontuacao_maxima': float(avaliacao.pontuacao_maxima),
            'percentual_pontuacao': float(avaliacao.percentual_pontuacao),
        }
        db.session.commit()
        return resultado
    except Exception:
        db.session.rollback()
        raise
