"""Auditoria de equipamentos: registro padronizado do que se faz com cada equipamento e montagem das linhas da tela.

Cada acao (saida, devolucao, cadastro, edicao, exclusao, manutencao, reserva...) vira uma linha na tabela
`historico` com: quem registrou (operador), com quem ficou (responsavel), quando e os detalhes.
"""
from bisect import bisect_right
from types import SimpleNamespace
from datetime import datetime, timedelta

from flask import session

from availability import parse_datetime_value
from sqlalchemy import func

from models import db, Historico, SessaoUso
from sync_queue import enqueue_history

ACAO_SAIDA = 'Saída/Empréstimo'
ACAO_DEVOLUCAO = 'Devolução'
JANELA_SESSAO_SEGUNDOS = 10   # a saida e a sessao de uso sao gravadas quase juntas
LOTE_SQLITE = 400             # o SQLite aceita ~999 parametros por consulta


def novo_registro(acao, id_etiqueta, obs='', responsavel='-', operador=None):
    """Cria (sem gravar) uma linha de auditoria. Quem chama faz o commit e coloca na fila de sincronizacao."""
    registro = Historico(
        id_etiqueta=id_etiqueta, acao=acao,
        usuario_movimentacao=operador or session.get('username', 'Sistema'),
        responsavel=responsavel or '-', data=datetime.now(), obs=obs,
    )
    db.session.add(registro)
    return registro


ID_SISTEMA = 'SISTEMA'   # no lugar do equipamento nas acoes que nao sao sobre um equipamento
_SENSIVEL = ('senha', 'password', 'chave', 'token', 'secret', 'key')


def mascarar(chave, valor):
    """Valores de configuracao sensiveis nunca vao para o registro."""
    if any(parte in str(chave).lower() for parte in _SENSIVEL):
        return '***'
    return '' if valor is None else str(valor)


def registrar_evento_sistema(acao, detalhe='', operador=None, commitar=True):
    """Registra uma acao do sistema (entrada, usuarios, configuracoes) na auditoria, com 'SISTEMA' no lugar do equipamento.

    Nunca recebe nem grava senha. Uma falha aqui jamais pode atrapalhar a acao principal: o erro so e anotado no log.
    """
    try:
        from flask import current_app
        # Em teste automatico nada e gravado, para nunca sujar o banco nem a fila de quem esta desenvolvendo.
        # Os testes desta auditoria ligam AUDITORIA_SISTEMA_EM_TESTE e usam banco temporario.
        if current_app.config.get('TESTING') and not current_app.config.get('AUDITORIA_SISTEMA_EM_TESTE'):
            return None
        registro = novo_registro(acao, ID_SISTEMA, (detalhe or '')[:500], operador=(operador or None) and str(operador)[:60])
        if commitar:
            db.session.commit()
        enqueue_history(registro)
        return registro
    except Exception:
        try:
            db.session.rollback()
            from flask import current_app
            current_app.logger.exception('Falha ao registrar a acao do sistema na auditoria: %s', acao)
        except Exception:
            pass
        return None


def _formatar(momento, com_segundos=False):
    if not momento:
        return ''
    return momento.strftime('%d/%m/%Y %H:%M:%S' if com_segundos else '%d/%m/%Y %H:%M')


def previsoes_de_devolucao(ids_equipamentos):
    """{id do equipamento: previsao de devolucao} para equipamentos que estao fora (ultima saida de cada um)."""
    ids = sorted(set(ids_equipamentos))
    if not ids:
        return {}
    ultimas = []
    for inicio in range(0, len(ids), LOTE_SQLITE):
        lote = ids[inicio:inicio + LOTE_SQLITE]
        ultimas += db.session.query(Historico.id_etiqueta, func.max(Historico.data)).filter(
            Historico.acao == ACAO_SAIDA, Historico.id_etiqueta.in_(lote)).group_by(Historico.id_etiqueta).all()
    saidas = [SimpleNamespace(id=etiqueta, data=data) for etiqueta, data in ultimas]
    return _previsoes_das_saidas(saidas)


def _previsoes_das_saidas(saidas):
    """{id do registro: previsao de devolucao} ligando cada saida a sua sessao de uso (mesmo instante)."""
    if not saidas:
        return {}
    sessoes = []
    # So as sessoes a partir do dia da saida mais antiga (a sessao nasce junto com a saida).
    momentos = [m for m in (parse_datetime_value(s.data) for s in saidas) if m]
    consulta = SessaoUso.query.filter(SessaoUso.previsao_devolucao.isnot(None))
    if momentos:
        consulta = consulta.filter(SessaoUso.data_inicio >= (min(momentos) - timedelta(days=1)).strftime('%Y-%m-%d'))
    for sessao in consulta.all():
        inicio, previsao = parse_datetime_value(sessao.data_inicio), parse_datetime_value(sessao.previsao_devolucao)
        if inicio and previsao:
            sessoes.append((inicio, previsao))
    sessoes.sort(key=lambda par: par[0])
    inicios = [par[0] for par in sessoes]
    resultado = {}
    for saida in saidas:
        momento = parse_datetime_value(saida.data)
        if not momento:
            continue
        posicao = bisect_right(inicios, momento) - 1
        if posicao >= 0 and (momento - inicios[posicao]).total_seconds() <= JANELA_SESSAO_SEGUNDOS:
            resultado[saida.id] = sessoes[posicao][1]
    return resultado


def _devolucoes_por_equipamento(ids):
    """{id do equipamento: [momentos de devolucao em ordem]}."""
    por_equipamento = {}
    ids = sorted(ids)
    for inicio in range(0, len(ids), LOTE_SQLITE):
        lote = ids[inicio:inicio + LOTE_SQLITE]
        for registro in Historico.query.filter(Historico.acao == ACAO_DEVOLUCAO, Historico.id_etiqueta.in_(lote)).all():
            momento = parse_datetime_value(registro.data)
            if momento:
                por_equipamento.setdefault(registro.id_etiqueta, []).append(momento)
    for momentos in por_equipamento.values():
        momentos.sort()
    return por_equipamento


def montar_linhas(registros):
    """Linhas prontas para a tela: data, equipamento, movimentacao, operador, responsavel,
    previsao de devolucao, devolvido em e observacoes."""
    registros = list(registros)
    saidas = [r for r in registros if r.acao == ACAO_SAIDA]
    previsoes = _previsoes_das_saidas(saidas)
    devolucoes = _devolucoes_por_equipamento({r.id_etiqueta for r in saidas if r.id_etiqueta})

    linhas = []
    for registro in registros:
        momento = parse_datetime_value(registro.data)
        previsao = previsoes.get(registro.id)
        devolvido = None
        pendente = False
        if registro.acao == ACAO_SAIDA and momento:
            momentos = devolucoes.get(registro.id_etiqueta, [])
            posicao = bisect_right(momentos, momento)
            devolvido = momentos[posicao] if posicao < len(momentos) else None
            pendente = devolvido is None
        elif registro.acao == ACAO_DEVOLUCAO:
            devolvido = momento
        linhas.append({
            'id': registro.id,
            'data_ordem': momento.isoformat() if momento else str(registro.data or ''),
            'data_formatada': _formatar(momento, com_segundos=True) or str(registro.data or ''),
            'equipamento': registro.id_etiqueta or '-',
            'acao': registro.acao or '-',
            'usuario': registro.usuario_movimentacao or '-',
            'responsavel': registro.responsavel if registro.responsavel and registro.responsavel != '-' else '',
            'previsao': _formatar(previsao),
            'devolvido_em': _formatar(devolvido),
            'pendente': pendente,
            'obs': registro.obs or '',
        })
    return linhas
