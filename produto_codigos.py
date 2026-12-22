"""Codigos de barras dos produtos do almoxarifado.

Um produto tem varios codigos: os do fabricante (um por embalagem/fornecedor, lidos no recebimento da mercadoria,
nunca reimpressos) e um interno (EAN-13 com prefixo 2, padrao GS1 de uso interno) gerado so para o que nao tem codigo
de fabrica. Um codigo pertence a um unico produto.
"""
from datetime import datetime

import codigo_barras
from models import Ativo, AlmoxProduto, AlmoxProdutoCodigo, db

FABRICANTE, INTERNO = 'FABRICANTE', 'INTERNO'


def normalizar(codigo):
    return (codigo or '').strip().upper()


def _variantes(codigo):
    """O mesmo codigo pode chegar como UPC-A (12 digitos) ou EAN-13 com zero a esquerda."""
    codigo = normalizar(codigo)
    variantes = {codigo}
    if codigo.isdigit() and len(codigo) == 12:
        variantes.add('0' + codigo)
    if codigo.isdigit() and len(codigo) == 13 and codigo.startswith('0'):
        variantes.add(codigo[1:])
    return variantes


def buscar_produto(codigo):
    """Produto dono do codigo lido (SKU, codigo principal ou qualquer codigo vinculado)."""
    variantes = _variantes(codigo)
    if not variantes - {''}:
        return None
    produto = AlmoxProduto.query.filter(db.or_(AlmoxProduto.sku.in_(variantes), AlmoxProduto.codigo_barras.in_(variantes))).first()
    if produto:
        return produto
    vinculo = AlmoxProdutoCodigo.query.filter(AlmoxProdutoCodigo.codigo.in_(variantes)).first()
    return db.session.get(AlmoxProduto, vinculo.produto_id) if vinculo else None


def ativo_do_acervo(codigo):
    """Equipamento do Acervo (patrimonio) que a leitura representa: numero da etiqueta ou o link do QR (.../ativo/00012).
    O Acervo e o Almoxarifado sao separados; isto evita tratar um equipamento como produto de estoque."""
    texto = (codigo or '').strip()
    posicao = texto.lower().find('/ativo/')
    if posicao >= 0:
        texto = texto[posicao + len('/ativo/'):].split('/', 1)[0].split('?', 1)[0]
    candidatos = {texto, texto.upper()}
    if texto.isdigit():
        candidatos.add(texto.zfill(5))
    candidatos.discard('')
    return Ativo.query.filter(Ativo.id.in_(candidatos)).first() if candidatos else None


def codigos_do_produto(produto):
    """Lista para exibir: principal do cadastro + vinculados."""
    itens = []
    if produto.codigo_barras:
        itens.append({'id': None, 'codigo': produto.codigo_barras, 'origem': FABRICANTE, 'fornecedor': None, 'principal': True})
    for v in AlmoxProdutoCodigo.query.filter_by(produto_id=produto.id).order_by(AlmoxProdutoCodigo.id).all():
        itens.append({'id': v.id, 'codigo': v.codigo, 'origem': v.origem, 'fornecedor': v.fornecedor, 'principal': False})
    return itens


def codigo_de_etiqueta(produto):
    """(codigo, origem) que sai impresso na etiqueta: o do fabricante, se houver; senao o interno."""
    if produto.codigo_barras:
        return produto.codigo_barras, FABRICANTE
    fabricante = AlmoxProdutoCodigo.query.filter_by(produto_id=produto.id, origem=FABRICANTE).order_by(AlmoxProdutoCodigo.id).first()
    if fabricante:
        return fabricante.codigo, FABRICANTE
    interno = AlmoxProdutoCodigo.query.filter_by(produto_id=produto.id, origem=INTERNO).first()
    return (interno.codigo if interno else codigo_barras.ean13_interno(produto.id)), INTERNO


def codigos_de_etiqueta_em_lote(produtos):
    """Mesma regra de codigo_de_etiqueta para varios produtos, com uma unica consulta: {produto_id: (codigo, origem)}."""
    ids = [p.id for p in produtos]
    vinculos = {}
    for v in AlmoxProdutoCodigo.query.filter(AlmoxProdutoCodigo.produto_id.in_(ids)).order_by(AlmoxProdutoCodigo.id).all() if ids else []:
        vinculos.setdefault(v.produto_id, {}).setdefault(v.origem, v.codigo)
    resultado = {}
    for p in produtos:
        porigem = vinculos.get(p.id, {})
        if p.codigo_barras:
            resultado[p.id] = (p.codigo_barras, FABRICANTE)
        elif FABRICANTE in porigem:
            resultado[p.id] = (porigem[FABRICANTE], FABRICANTE)
        else:
            resultado[p.id] = (porigem.get(INTERNO) or codigo_barras.ean13_interno(p.id), INTERNO)
    return resultado


def garantir_codigo_interno(produto, usuario=None):
    """Grava o codigo interno do produto se ainda nao existir. Devolve (vinculo, criado)."""
    existente = AlmoxProdutoCodigo.query.filter_by(produto_id=produto.id, origem=INTERNO).first()
    if existente:
        return existente, False
    vinculo = AlmoxProdutoCodigo(produto_id=produto.id, codigo=codigo_barras.ean13_interno(produto.id), origem=INTERNO,
                                 criado_por=usuario, criado_em=datetime.now().isoformat(timespec='seconds'))
    db.session.add(vinculo)
    db.session.flush()
    return vinculo, True


def vincular(produto, codigo, fornecedor=None, usuario=None):
    """Vincula um codigo de fabricante ao produto. Devolve (vinculo, erro). Nao faz commit."""
    codigo = normalizar(codigo)[:40]
    if not codigo:
        return None, 'Informe o código.'
    dono = buscar_produto(codigo)
    if dono and dono.id != produto.id:
        return None, f'O código {codigo} já pertence ao produto {dono.nome} ({dono.sku}).'
    if dono:
        return None, 'Este código já está vinculado a este produto.'
    if codigo_barras.e_codigo_interno(codigo):
        return None, 'Códigos que começam com 2 são internos do sistema; use o código impresso pelo fabricante.'
    vinculo = AlmoxProdutoCodigo(produto_id=produto.id, codigo=codigo, origem=FABRICANTE, fornecedor=(fornecedor or '').strip().upper()[:120] or None,
                                 criado_por=usuario, criado_em=datetime.now().isoformat(timespec='seconds'))
    db.session.add(vinculo)
    db.session.flush()
    return vinculo, None
