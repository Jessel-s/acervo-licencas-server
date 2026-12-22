"""Recebimento de mercadoria do Almoxarifado e codigos de barras por produto.

Fluxo: bipar o codigo da embalagem -> produto conhecido: informar quantidade e nota fiscal (entrada com motivo Compra)
e guardar no endereco; codigo desconhecido: vincular a um produto existente ou cadastrar um produto novo.
"""
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

import produto_codigos
from auth import login_required, permission_required
from models import AlmoxEndereco, AlmoxMovimentacao, AlmoxProduto, AlmoxProdutoCodigo, db
from storeroom import UNIDADES, _queue_movement_sync, _queue_product_sync, produto_ativo
from sync_queue import enqueue_storeroom_product_code

storeroom_receiving_bp = Blueprint('storeroom_receiving', __name__, url_prefix='/almoxarifado')


def sincronizar_codigo(vinculo, operacao='upsert'):
    try:
        enqueue_storeroom_product_code(vinculo, operacao)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do codigo %s.', getattr(vinculo, 'id', '?'))


def _texto(campo, maiusculo=False, limite=200):
    valor = (request.form.get(campo) or '').strip()[:limite]
    return valor.upper() if maiusculo else valor


def _produtos_ativos():
    return AlmoxProduto.query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True)).order_by(AlmoxProduto.nome).all()  # noqa: E712


def _enderecos_ativos():
    return AlmoxEndereco.query.filter(db.or_(AlmoxEndereco.ativo.is_(None), AlmoxEndereco.ativo == True)).order_by(AlmoxEndereco.codigo).all()  # noqa: E712


@storeroom_receiving_bp.route('/recebimento')
@login_required
@permission_required('perm_almoxarifado')
def recebimento():
    codigo = produto_codigos.normalizar(request.args.get('codigo'))
    contexto = {'codigo': codigo, 'estado': 'leitura', 'enderecos': _enderecos_ativos(), 'unidades': UNIDADES,
                'recebido': db.session.get(AlmoxProduto, request.args.get('recebido', type=int) or 0),
                'qtd_recebida': request.args.get('qtd', type=int)}
    if codigo:
        produto = produto_codigos.buscar_produto(codigo)
        if produto and not produto_ativo(produto):
            flash(f'O produto {produto.nome} está inativo. Reative-o no cadastro para receber.', 'danger')
            return redirect(url_for('storeroom_receiving.recebimento'))
        if produto:
            contexto.update(estado='produto', produto=produto)
        elif produto_codigos.ativo_do_acervo(codigo):
            contexto.update(estado='acervo', ativo=produto_codigos.ativo_do_acervo(codigo))
        else:
            contexto.update(estado='desconhecido', produtos=_produtos_ativos(), interno=codigo.isdigit() and len(codigo) == 13 and codigo.startswith('2'))
    return render_template('storeroom/recebimento.html', **contexto)


@storeroom_receiving_bp.route('/recebimento/registrar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def registrar_recebimento():
    produto = db.session.get(AlmoxProduto, request.form.get('produto_id', type=int) or 0)
    quantidade = request.form.get('quantidade', 0, type=int)
    if not produto or not produto_ativo(produto) or quantidade <= 0:
        flash('Produto não encontrado, inativo ou quantidade inválida.', 'danger')
        return redirect(url_for('storeroom_receiving.recebimento'))
    documento = _texto('documento', True, 60) or None
    fornecedor = _texto('fornecedor', True, 120) or None
    produto.quantidade_atual = (produto.quantidade_atual or 0) + quantidade
    if fornecedor and not produto.fornecedor:
        produto.fornecedor = fornecedor
    endereco_id = request.form.get('endereco_id', type=int)
    if endereco_id and db.session.get(AlmoxEndereco, endereco_id):
        produto.endereco_id = endereco_id
    movimento = AlmoxMovimentacao(produto_id=produto.id, tipo='ENTRADA', quantidade=quantidade, usuario=session.get('username', 'Sistema'),
                                  destino_id=fornecedor or 'Recebimento', observacao=_texto('observacao', False, 300) or None,
                                  motivo='Compra', documento=documento)
    db.session.add(movimento)
    db.session.commit()
    _queue_product_sync(produto)
    _queue_movement_sync(movimento)
    flash(f'Recebimento registrado: <b>{quantidade}x {produto.nome}</b>' + (f' (NF {documento})' if documento else '') + '.', 'success')
    return redirect(url_for('storeroom_receiving.recebimento', recebido=produto.id, qtd=quantidade))


@storeroom_receiving_bp.route('/recebimento/vincular', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def vincular_codigo():
    """Vincula o codigo lido a um produto que ja existe (o proximo recebimento ja o reconhece)."""
    codigo = produto_codigos.normalizar(request.form.get('codigo'))
    produto = db.session.get(AlmoxProduto, request.form.get('produto_id', type=int) or 0)
    if not produto:
        flash('Escolha o produto ao qual o código pertence.', 'danger')
        return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))
    principal = not produto.codigo_barras
    vinculo, erro = produto_codigos.vincular(produto, codigo, _texto('fornecedor', True, 120), session.get('username'))
    if erro:
        db.session.rollback()
        flash(erro, 'danger')
        return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))
    if principal:   # primeiro codigo de fabrica vira o codigo principal do cadastro e nao precisa do vinculo duplicado
        db.session.delete(vinculo)
        produto.codigo_barras = codigo
        db.session.commit()
        _queue_product_sync(produto)
    else:
        db.session.commit()
        sincronizar_codigo(vinculo)
    flash(f'Código {codigo} vinculado a {produto.nome}.', 'success')
    return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))


@storeroom_receiving_bp.route('/recebimento/novo-produto', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def novo_produto_recebimento():
    """Cadastra um produto novo ja com o codigo de barras lido na embalagem."""
    codigo = produto_codigos.normalizar(request.form.get('codigo'))[:40]
    sku, nome = _texto('sku', True, 60), _texto('nome', True, 200)
    if not codigo or not sku or not nome:
        flash('Informe SKU e nome do produto.', 'danger')
        return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))
    if produto_codigos.buscar_produto(codigo) or produto_codigos.buscar_produto(sku):
        flash('Já existe um produto com este SKU ou código de barras.', 'danger')
        return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))
    unidade = _texto('unidade', True, 10)
    endereco_id = request.form.get('endereco_id', type=int)
    produto = AlmoxProduto(sku=sku, nome=nome, categoria=_texto('categoria', False, 80), quantidade_atual=0, estoque_minimo=5, custo_unitario=0.0,
                           unidade=unidade if unidade in UNIDADES else 'UN', codigo_barras=codigo, ativo=True,
                           endereco_id=endereco_id if endereco_id and db.session.get(AlmoxEndereco, endereco_id) else None)
    db.session.add(produto)
    db.session.commit()
    _queue_product_sync(produto)
    flash(f'Produto {nome} cadastrado. Informe a quantidade recebida.', 'success')
    return redirect(url_for('storeroom_receiving.recebimento', codigo=codigo))


# ---------------------------------------------------------------- codigos de cada produto
@storeroom_receiving_bp.route('/produtos/<int:id>/codigos')
@login_required
@permission_required('perm_almoxarifado')
def codigos_do_produto(id):
    produto = db.session.get(AlmoxProduto, id)
    if not produto:
        flash('Produto não encontrado.', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
    codigo_etiqueta, origem = produto_codigos.codigo_de_etiqueta(produto)
    return render_template('storeroom/produto_codigos.html', produto=produto, codigos=produto_codigos.codigos_do_produto(produto),
                           codigo_etiqueta=codigo_etiqueta, origem_etiqueta=origem)


@storeroom_receiving_bp.route('/produtos/<int:id>/codigos/novo', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def adicionar_codigo(id):
    produto = db.session.get(AlmoxProduto, id)
    if not produto:
        flash('Produto não encontrado.', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
    vinculo, erro = produto_codigos.vincular(produto, request.form.get('codigo'), _texto('fornecedor', True, 120), session.get('username'))
    if erro:
        db.session.rollback()
        flash(erro, 'danger')
    else:
        db.session.commit()
        sincronizar_codigo(vinculo)
        flash('Código adicionado.', 'success')
    return redirect(url_for('storeroom_receiving.codigos_do_produto', id=id))


@storeroom_receiving_bp.route('/produtos/<int:id>/codigos/<int:codigo_id>/remover', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def remover_codigo(id, codigo_id):
    vinculo = db.session.get(AlmoxProdutoCodigo, codigo_id)
    if not vinculo or vinculo.produto_id != id:
        flash('Código não encontrado.', 'danger')
    elif vinculo.origem == produto_codigos.INTERNO:
        flash('O código interno do produto não pode ser removido: ele já pode estar impresso em etiquetas.', 'danger')
    else:
        db.session.delete(vinculo)
        db.session.commit()
        sincronizar_codigo(vinculo, 'delete')
        flash('Código removido.', 'success')
    return redirect(url_for('storeroom_receiving.codigos_do_produto', id=id))
