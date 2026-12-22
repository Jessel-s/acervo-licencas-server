"""Fornecedores e recebimento por nota fiscal do Almoxarifado.

A nota e aberta com o fornecedor e o numero da NF; os itens sao conferidos (bipando o codigo ou digitando a quantidade);
so ao CONCLUIR o estoque recebe as entradas (motivo Compra, documento = NF). Concluida a nota nao muda mais.
"""
from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

import produto_codigos
from auth import login_required, permission_required
from models import AlmoxEndereco, AlmoxFornecedor, AlmoxMovimentacao, AlmoxProduto, AlmoxRecebimento, AlmoxRecebimentoItem, db
from storeroom import _queue_movement_sync, _queue_product_sync, produto_ativo
from sync_queue import enqueue_storeroom_receipt, enqueue_storeroom_receipt_item, enqueue_storeroom_supplier

storeroom_notes_bp = Blueprint('storeroom_notes', __name__, url_prefix='/almoxarifado')


def _sync(funcao, objeto, operacao='upsert'):
    try:
        funcao(objeto, operacao)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente (%s %s).', funcao.__name__, getattr(objeto, 'id', '?'))


def _texto(campo, maiusculo=False, limite=200):
    valor = (request.form.get(campo) or '').strip()[:limite]
    return valor.upper() if maiusculo else valor


def _usuario():
    return session.get('username', 'Sistema')


def _fornecedores_ativos():
    return AlmoxFornecedor.query.filter(db.or_(AlmoxFornecedor.ativo.is_(None), AlmoxFornecedor.ativo == True)).order_by(AlmoxFornecedor.nome).all()  # noqa: E712


def _nota_ou_none(id):
    return db.session.get(AlmoxRecebimento, id)


def _nota_aberta(id):
    nota = _nota_ou_none(id)
    if not nota:
        flash('Nota de entrada não encontrada.', 'danger')
        return None
    if nota.status != 'Aberto':
        flash(f'Esta nota já está {nota.status.lower()} e não pode mais ser alterada.', 'warning')
        return None
    return nota


def _codigo_da_nota():
    prefixo = f"REC-{datetime.now().strftime('%Y%m%d')}-"
    ultimo = AlmoxRecebimento.query.filter(AlmoxRecebimento.codigo.like(prefixo + '%')).order_by(AlmoxRecebimento.codigo.desc()).first()
    numero = int(ultimo.codigo.rsplit('-', 1)[1]) + 1 if ultimo else 1
    return f'{prefixo}{numero:03d}'


# ---------------------------------------------------------------------------
# Fornecedores
# ---------------------------------------------------------------------------
@storeroom_notes_bp.route('/fornecedores')
@login_required
@permission_required('perm_almoxarifado')
def fornecedores():
    busca = request.args.get('busca', '').strip()
    consulta = AlmoxFornecedor.query
    if busca:
        consulta = consulta.filter(db.or_(AlmoxFornecedor.nome.like(f'%{busca}%'), AlmoxFornecedor.documento.like(f'%{busca}%'), AlmoxFornecedor.contato.like(f'%{busca}%')))
    lista = consulta.order_by(AlmoxFornecedor.nome).all()
    totais = dict(db.session.query(AlmoxRecebimento.fornecedor_id, db.func.count(AlmoxRecebimento.id)).filter(AlmoxRecebimento.status == 'Concluído').group_by(AlmoxRecebimento.fornecedor_id).all())
    return render_template('storeroom/fornecedores.html', fornecedores=lista, totais=totais, filtro_busca=busca)


def _gravar_fornecedor(fornecedor):
    nome = _texto('nome', True, 120)
    if not nome:
        flash('Informe o nome do fornecedor.', 'danger')
        return False
    repetido = AlmoxFornecedor.query.filter(db.func.upper(AlmoxFornecedor.nome) == nome)
    if fornecedor.id:
        repetido = repetido.filter(AlmoxFornecedor.id != fornecedor.id)
    if repetido.first():
        flash(f'Já existe um fornecedor chamado {nome}.', 'danger')
        return False
    fornecedor.nome = nome
    fornecedor.documento = _texto('documento', False, 30) or None
    fornecedor.contato = _texto('contato', False, 120) or None
    fornecedor.telefone = _texto('telefone', False, 40) or None
    fornecedor.email = _texto('email', False, 120) or None
    fornecedor.observacao = _texto('observacao', False, 300) or None
    return True


@storeroom_notes_bp.route('/fornecedores/novo', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def novo_fornecedor():
    fornecedor = AlmoxFornecedor(ativo=True)
    if _gravar_fornecedor(fornecedor):
        db.session.add(fornecedor)
        db.session.commit()
        _sync(enqueue_storeroom_supplier, fornecedor)
        flash(f'Fornecedor {fornecedor.nome} cadastrado.', 'success')
    proximo = request.form.get('voltar_nota', type=int)
    if proximo:
        return redirect(url_for('storeroom_notes.ver_nota', id=proximo))
    return redirect(url_for('storeroom_notes.fornecedores'))


@storeroom_notes_bp.route('/fornecedores/<int:id>/editar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def editar_fornecedor(id):
    fornecedor = db.session.get(AlmoxFornecedor, id)
    if not fornecedor:
        flash('Fornecedor não encontrado.', 'danger')
    elif _gravar_fornecedor(fornecedor):
        fornecedor.ativo = request.form.get('ativo') != '0'
        db.session.commit()
        _sync(enqueue_storeroom_supplier, fornecedor)
        flash(f'Fornecedor {fornecedor.nome} atualizado.', 'success')
    else:
        db.session.rollback()
    return redirect(url_for('storeroom_notes.fornecedores'))


# ---------------------------------------------------------------------------
# Notas de entrada
# ---------------------------------------------------------------------------
@storeroom_notes_bp.route('/notas')
@login_required
@permission_required('perm_almoxarifado')
def notas():
    status = request.args.get('status', '')
    consulta = AlmoxRecebimento.query
    if status:
        consulta = consulta.filter(AlmoxRecebimento.status == status)
    lista = consulta.order_by(AlmoxRecebimento.id.desc()).limit(300).all()
    contagem = dict(db.session.query(AlmoxRecebimentoItem.recebimento_id, db.func.count(AlmoxRecebimentoItem.id)).group_by(AlmoxRecebimentoItem.recebimento_id).all())
    return render_template('storeroom/notas.html', notas=lista, itens_por_nota=contagem, filtro_status=status, fornecedores=_fornecedores_ativos())


@storeroom_notes_bp.route('/notas/nova', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def nova_nota():
    fornecedor = db.session.get(AlmoxFornecedor, request.form.get('fornecedor_id', type=int) or 0)
    documento = _texto('documento', True, 60)
    if not fornecedor or not documento:
        flash('Escolha o fornecedor e informe o número da nota fiscal.', 'danger')
        return redirect(url_for('storeroom_notes.notas'))
    nota = AlmoxRecebimento(codigo=_codigo_da_nota(), fornecedor_id=fornecedor.id, documento=documento, status='Aberto',
                            criado_por=_usuario(), criado_em=datetime.now().isoformat(timespec='seconds'), observacao=_texto('observacao', False, 300) or None)
    db.session.add(nota)
    db.session.commit()
    _sync(enqueue_storeroom_receipt, nota)
    return redirect(url_for('storeroom_notes.ver_nota', id=nota.id))


@storeroom_notes_bp.route('/notas/<int:id>')
@login_required
@permission_required('perm_almoxarifado')
def ver_nota(id):
    nota = _nota_ou_none(id)
    if not nota:
        flash('Nota de entrada não encontrada.', 'danger')
        return redirect(url_for('storeroom_notes.notas'))
    itens = AlmoxRecebimentoItem.query.filter_by(recebimento_id=nota.id).order_by(AlmoxRecebimentoItem.id).all()
    divergencias = [i for i in itens if i.quantidade_nota is not None and i.quantidade_nota != i.quantidade_conferida]
    return render_template('storeroom/nota.html', nota=nota, itens=itens, divergencias=divergencias, total_conferido=sum(i.quantidade_conferida or 0 for i in itens),
                           produtos=[p for p in AlmoxProduto.query.order_by(AlmoxProduto.nome).all() if produto_ativo(p)],
                           enderecos=AlmoxEndereco.query.filter(db.or_(AlmoxEndereco.ativo.is_(None), AlmoxEndereco.ativo == True)).order_by(AlmoxEndereco.codigo).all(),  # noqa: E712
                           imprimir=request.args.get('imprimir') == '1')


def _item_da_nota(nota, produto):
    item = AlmoxRecebimentoItem.query.filter_by(recebimento_id=nota.id, produto_id=produto.id).first()
    if not item:
        item = AlmoxRecebimentoItem(recebimento_id=nota.id, produto_id=produto.id, quantidade_conferida=0, endereco_id=produto.endereco_id)
        db.session.add(item)
        db.session.flush()
    return item


@storeroom_notes_bp.route('/notas/<int:id>/ler', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def ler_item_da_nota(id):
    """Bipar o codigo da embalagem: soma 1 (ou a quantidade informada) na conferencia do produto."""
    nota = _nota_aberta(id)
    if not nota:
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    codigo = produto_codigos.normalizar(request.form.get('codigo'))
    quantidade = max(1, request.form.get('quantidade', 1, type=int) or 1)
    if not codigo:
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    produto = produto_codigos.buscar_produto(codigo)
    if not produto:
        if produto_codigos.ativo_do_acervo(codigo):
            flash('Este código é de um equipamento do Acervo (patrimônio), não de material do almoxarifado.', 'warning')
        else:
            flash(f'Código {codigo} não está cadastrado. Use "Adicionar produto" ou vincule o código em Recebimento rápido.', 'warning')
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    if not produto_ativo(produto):
        flash(f'O produto {produto.nome} está inativo.', 'danger')
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    item = _item_da_nota(nota, produto)
    item.quantidade_conferida = (item.quantidade_conferida or 0) + quantidade
    db.session.commit()
    _sync(enqueue_storeroom_receipt_item, item)
    return redirect(url_for('storeroom_notes.ver_nota', id=id, ultimo=produto.id))


@storeroom_notes_bp.route('/notas/<int:id>/itens', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def salvar_item_da_nota(id):
    """Adiciona um produto a nota (escolhido na lista) ou corrige quantidades de uma linha."""
    nota = _nota_aberta(id)
    if not nota:
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    produto = db.session.get(AlmoxProduto, request.form.get('produto_id', type=int) or 0)
    if not produto or not produto_ativo(produto):
        flash('Escolha um produto ativo.', 'danger')
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    item = _item_da_nota(nota, produto)
    conferida = request.form.get('quantidade_conferida', type=int)
    na_nota = request.form.get('quantidade_nota', type=int)
    if conferida is not None:
        if conferida < 0:
            flash('A quantidade conferida não pode ser negativa.', 'danger')
            db.session.rollback()
            return redirect(url_for('storeroom_notes.ver_nota', id=id))
        item.quantidade_conferida = conferida
    if request.form.get('quantidade_nota') is not None:
        if na_nota is not None and na_nota < 0:
            flash('A quantidade da nota não pode ser negativa.', 'danger')
            db.session.rollback()
            return redirect(url_for('storeroom_notes.ver_nota', id=id))
        item.quantidade_nota = na_nota
    endereco_id = request.form.get('endereco_id', type=int)
    if endereco_id and db.session.get(AlmoxEndereco, endereco_id):
        item.endereco_id = endereco_id
    db.session.commit()
    _sync(enqueue_storeroom_receipt_item, item)
    return redirect(url_for('storeroom_notes.ver_nota', id=id))


@storeroom_notes_bp.route('/notas/<int:id>/itens/<int:item_id>/remover', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def remover_item_da_nota(id, item_id):
    nota = _nota_aberta(id)
    item = db.session.get(AlmoxRecebimentoItem, item_id)
    if nota and item and item.recebimento_id == nota.id:
        db.session.delete(item)
        db.session.commit()
        _sync(enqueue_storeroom_receipt_item, item, 'delete')
    return redirect(url_for('storeroom_notes.ver_nota', id=id))


@storeroom_notes_bp.route('/notas/<int:id>/concluir', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def concluir_nota(id):
    """Da entrada no estoque de tudo que foi conferido. Linhas com quantidade zero sao ignoradas."""
    nota = _nota_aberta(id)
    if not nota:
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    itens = [i for i in AlmoxRecebimentoItem.query.filter_by(recebimento_id=nota.id).all() if (i.quantidade_conferida or 0) > 0]
    if not itens:
        flash('Confira pelo menos um item antes de concluir a nota.', 'danger')
        return redirect(url_for('storeroom_notes.ver_nota', id=id))
    nome_fornecedor = nota.fornecedor.nome if nota.fornecedor else 'Recebimento'
    produtos, movimentos = [], []
    for item in itens:
        produto = item.produto
        produto.quantidade_atual = (produto.quantidade_atual or 0) + item.quantidade_conferida
        if nome_fornecedor and not produto.fornecedor and nota.fornecedor:
            produto.fornecedor = nome_fornecedor
        if item.endereco_id:
            produto.endereco_id = item.endereco_id
        movimento = AlmoxMovimentacao(produto_id=produto.id, tipo='ENTRADA', quantidade=item.quantidade_conferida, usuario=_usuario(), destino_id=nome_fornecedor,
                                      observacao=f'Recebimento {nota.codigo}', motivo='Compra', documento=nota.documento)
        db.session.add(movimento)
        produtos.append(produto)
        movimentos.append(movimento)
    nota.status = 'Concluído'
    nota.concluido_por = _usuario()
    nota.concluido_em = datetime.now().isoformat(timespec='seconds')
    db.session.commit()
    for produto in produtos:
        _queue_product_sync(produto)
    for movimento in movimentos:
        _queue_movement_sync(movimento)
    _sync(enqueue_storeroom_receipt, nota)
    flash(f'Nota {nota.documento} concluída: {len(itens)} item(ns) entraram no estoque.', 'success')
    return redirect(url_for('storeroom_notes.ver_nota', id=id, imprimir=0))


@storeroom_notes_bp.route('/notas/<int:id>/cancelar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def cancelar_nota(id):
    nota = _nota_aberta(id)
    if nota:
        nota.status = 'Cancelado'
        db.session.commit()
        _sync(enqueue_storeroom_receipt, nota)
        flash(f'Nota {nota.documento} cancelada. Nada entrou no estoque.', 'info')
    return redirect(url_for('storeroom_notes.notas'))
