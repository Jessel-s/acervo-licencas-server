"""Indicadores do almoxarifado calculados a partir do que ja existe (nenhum dado novo e gravado).

Situacao do estoque, valor em estoque, itens parados, consumo medio, cobertura em dias, cartao de estoque (kardex)
e sugestao de estoque minimo. Datas das movimentacoes sao TEXTO ('AAAA-MM-DDTHH:MM' ou 'AAAA-MM-DD HH:MM'): compara-se so o dia.
"""
from datetime import datetime, timedelta

from sqlalchemy import case, func

from models import AlmoxMovimentacao, AlmoxProduto, db

DIAS_PARADO = 90
DIAS_COBERTURA_MINIMO = 15   # a sugestao de estoque minimo cobre este numero de dias de consumo medio


def ativo_ou_antigo():
    return db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True)  # noqa: E712


def situacao(produto):
    """'zero' (acabou), 'low' (no minimo ou abaixo) ou 'ok'."""
    quantidade = produto.quantidade_atual or 0
    if quantidade <= 0:
        return 'zero'
    if quantidade <= (produto.estoque_minimo or 0):
        return 'low'
    return 'ok'


def nivel_percentual(produto):
    """Barra de nivel: saldo em relacao ao maximo (ou a 3x o minimo, se nao houver maximo)."""
    referencia = produto.estoque_maximo or max((produto.estoque_minimo or 0) * 3, 1)
    return max(0, min(100, round((produto.quantidade_atual or 0) * 100 / referencia)))


def _dia(dias_atras):
    return (datetime.now() - timedelta(days=dias_atras)).strftime('%Y-%m-%d')


def produtos_parados(dias=DIAS_PARADO):
    """Ativos com saldo e sem nenhuma movimentacao nos ultimos `dias` dias."""
    corte = _dia(dias)
    ultima = db.session.query(AlmoxMovimentacao.produto_id, func.max(func.substr(AlmoxMovimentacao.data_movimentacao, 1, 10)).label('ultima')) \
        .group_by(AlmoxMovimentacao.produto_id).subquery()
    return db.session.query(AlmoxProduto).outerjoin(ultima, ultima.c.produto_id == AlmoxProduto.id).filter(
        ativo_ou_antigo(), AlmoxProduto.quantidade_atual > 0, db.or_(ultima.c.ultima.is_(None), ultima.c.ultima < corte))


def indicadores_gerais():
    ativos = AlmoxProduto.query.filter(ativo_ou_antigo())
    valor = db.session.query(func.coalesce(func.sum(AlmoxProduto.quantidade_atual * AlmoxProduto.custo_unitario), 0.0)).filter(
        ativo_ou_antigo(), AlmoxProduto.quantidade_atual > 0).scalar() or 0.0
    return {
        'total_itens': db.session.query(func.coalesce(func.sum(AlmoxProduto.quantidade_atual), 0)).filter(ativo_ou_antigo()).scalar() or 0,
        'total_skus': ativos.count(),
        'zerados': ativos.filter(AlmoxProduto.quantidade_atual <= 0).count(),
        'baixos': ativos.filter(AlmoxProduto.quantidade_atual > 0, AlmoxProduto.quantidade_atual <= AlmoxProduto.estoque_minimo).count(),
        'valor_estoque': float(valor),
        'parados': produtos_parados().count(),
        'dias_parado': DIAS_PARADO,
    }


def resumo_movimentacoes(query):
    """Totais de uma consulta de movimentacoes ja filtrada: (quantidade de lancamentos, unidades que entraram, unidades que sairam)."""
    linha = query.with_entities(
        func.count(AlmoxMovimentacao.id),
        func.coalesce(func.sum(case((AlmoxMovimentacao.tipo == 'ENTRADA', AlmoxMovimentacao.quantidade), else_=0)), 0),
        func.coalesce(func.sum(case((AlmoxMovimentacao.tipo == 'SAIDA', AlmoxMovimentacao.quantidade), else_=0)), 0)).one()
    return {'lancamentos': linha[0], 'entradas': int(linha[1]), 'saidas': int(linha[2])}


def saidas_no_periodo(produto_id, dias):
    corte = _dia(dias)
    return int(db.session.query(func.coalesce(func.sum(AlmoxMovimentacao.quantidade), 0)).filter(
        AlmoxMovimentacao.produto_id == produto_id, AlmoxMovimentacao.tipo == 'SAIDA',
        func.substr(AlmoxMovimentacao.data_movimentacao, 1, 10) >= corte).scalar() or 0)


def consumo(produto):
    """Saidas em 30/60/90 dias, media diaria (base 90 dias), cobertura em dias e sugestao de estoque minimo."""
    s30, s60, s90 = (saidas_no_periodo(produto.id, d) for d in (30, 60, 90))
    media = s90 / 90 if s90 else 0.0
    saldo = produto.quantidade_atual or 0
    return {
        's30': s30, 's60': s60, 's90': s90, 'media_diaria': round(media, 2),
        'cobertura_dias': int(saldo / media) if media > 0 and saldo > 0 else None,
        'minimo_sugerido': int(round(media * DIAS_COBERTURA_MINIMO + 0.4999)) if media > 0 else None,
        'dias_cobertura_minimo': DIAS_COBERTURA_MINIMO,
    }


def kardex(produto, limite=200):
    """Cartao de estoque: movimentacoes do produto, da mais nova para a mais antiga, com o saldo apos cada uma.
    O saldo e reconstruido a partir do saldo atual, voltando no tempo."""
    movimentos = AlmoxMovimentacao.query.filter_by(produto_id=produto.id).order_by(AlmoxMovimentacao.id.desc()).limit(limite).all()
    saldo = produto.quantidade_atual or 0
    linhas = []
    for m in movimentos:
        delta = m.quantidade if m.tipo == 'ENTRADA' else -m.quantidade
        linhas.append({'mov': m, 'delta': delta, 'saldo': saldo})
        saldo -= delta
    return linhas, len(movimentos) >= limite
