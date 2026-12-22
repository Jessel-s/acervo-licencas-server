"""Inventário por contagem do Almoxarifado.

Fluxo: abrir (tira uma "foto" das quantidades) -> contar (com ou sem ver a quantidade do sistema) ->
revisar as diferenças -> aprovar (só administrador). Ao aprovar, o estoque só muda por MOVIMENTAÇÃO de ajuste
registrada (motivo "Ajuste de inventário", documento = código do inventário). Nada é apagado.

Movimentações feitas durante a contagem são levadas em conta:
    esperado = quantidade da foto + entradas - saídas feitas depois da abertura (ajustes deste inventário não contam)
    diferença = contado - esperado
"""
import io
from datetime import datetime

import pandas as pd
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from sqlalchemy import func

from auth import login_required, permission_required
from models import (AlmoxEndereco, AlmoxInventario, AlmoxInventarioItem, AlmoxMovimentacao, AlmoxProduto, db)
from sync_queue import enqueue_storeroom_inventory, enqueue_storeroom_inventory_item

storeroom_inventory_bp = Blueprint('storeroom_inventory', __name__, url_prefix='/almoxarifado/inventario')

MOTIVO_AJUSTE = 'Ajuste de inventário'
ABERTO, CONCLUIDO, CANCELADO = 'Aberto', 'Concluído', 'Cancelado'


def _sync(funcao, registro, operacao='upsert'):
    try:
        funcao(registro, operacao)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do inventario (%s).', registro.id)


def _produtos_do_escopo(tipo, valor):
    consulta = AlmoxProduto.query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True))  # noqa: E712
    if tipo == 'ENDERECO':
        consulta = consulta.filter(AlmoxProduto.endereco_id == int(valor))
    elif tipo == 'CATEGORIA':
        consulta = consulta.filter(AlmoxProduto.categoria == valor)
    return consulta.order_by(AlmoxProduto.nome).all()


def _novo_codigo():
    prefixo = f'INV-{datetime.now():%Y%m%d}-'
    ultimos = [c for (c,) in db.session.query(AlmoxInventario.codigo).filter(AlmoxInventario.codigo.like(prefixo + '%')).all()]
    numero = max([int(c.rsplit('-', 1)[1]) for c in ultimos if c.rsplit('-', 1)[1].isdigit()] or [0]) + 1
    return f'{prefixo}{numero:03d}'


def _movimento_desde_a_abertura(inventario, produto_id):
    """Entradas menos saídas registradas depois da abertura, sem contar ajustes deste mesmo inventário."""
    linhas = db.session.query(AlmoxMovimentacao.tipo, func.sum(AlmoxMovimentacao.quantidade)).filter(
        AlmoxMovimentacao.produto_id == produto_id,
        AlmoxMovimentacao.data_movimentacao >= inventario.criado_em,
        db.or_(AlmoxMovimentacao.documento.is_(None), AlmoxMovimentacao.documento != inventario.codigo),
    ).group_by(AlmoxMovimentacao.tipo).all()
    total = {tipo: soma or 0 for tipo, soma in linhas}
    return total.get('ENTRADA', 0) - total.get('SAIDA', 0)


def calcular_linhas(inventario):
    """Uma linha por item: foto, movimento desde a abertura, esperado, contado e diferença (None se não contado)."""
    linhas = []
    itens = AlmoxInventarioItem.query.filter_by(inventario_id=inventario.id).all()
    for item in sorted(itens, key=lambda i: i.produto.nome or ''):
        if inventario.status == CONCLUIDO:
            movimento = 0
            esperado = item.quantidade_sistema
            diferenca = item.ajuste
        else:
            movimento = _movimento_desde_a_abertura(inventario, item.produto_id)
            esperado = item.quantidade_sistema + movimento
            diferenca = None if item.quantidade_contada is None else item.quantidade_contada - esperado
        custo = item.produto.custo_unitario or 0
        linhas.append({
            'item': item, 'produto': item.produto, 'esperado': esperado, 'movimento': movimento,
            'contado': item.quantidade_contada, 'diferenca': diferenca,
            'valor': (diferenca or 0) * custo,
        })
    return linhas


def _inventario_ou_aviso(id):
    inventario = db.session.get(AlmoxInventario, id)
    if not inventario:
        flash('Inventário não encontrado.', 'danger')
    return inventario


@storeroom_inventory_bp.route('/')
@login_required
@permission_required('perm_almoxarifado')
def listar():
    inventarios = AlmoxInventario.query.order_by(AlmoxInventario.id.desc()).limit(200).all()
    contagem = dict(db.session.query(AlmoxInventarioItem.inventario_id, func.count(AlmoxInventarioItem.id)).group_by(
        AlmoxInventarioItem.inventario_id).all())
    contados = dict(db.session.query(AlmoxInventarioItem.inventario_id, func.count(AlmoxInventarioItem.id)).filter(
        AlmoxInventarioItem.quantidade_contada.isnot(None)).group_by(AlmoxInventarioItem.inventario_id).all())
    categorias = [c for (c,) in db.session.query(AlmoxProduto.categoria).filter(
        AlmoxProduto.categoria.isnot(None), AlmoxProduto.categoria != '').distinct().order_by(AlmoxProduto.categoria)]
    enderecos = AlmoxEndereco.query.filter(AlmoxEndereco.ativo != False).order_by(AlmoxEndereco.codigo).all()  # noqa: E712
    codigos = {str(e.id): e.codigo for e in AlmoxEndereco.query.all()}
    return render_template('storeroom/inventario_lista.html', inventarios=inventarios, contagem=contagem,
                           contados=contados, categorias=categorias, enderecos=enderecos, codigos=codigos)


@storeroom_inventory_bp.route('/novo', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def novo():
    tipo = request.form.get('escopo_tipo', 'TODOS')
    valor = (request.form.get('escopo_valor') or '').strip()
    if tipo not in ('TODOS', 'ENDERECO', 'CATEGORIA') or (tipo != 'TODOS' and not valor):
        flash('Escolha o que será contado.', 'danger')
        return redirect(url_for('storeroom_inventory.listar'))
    if tipo == 'ENDERECO' and not valor.isdigit():
        flash('Endereço inválido.', 'danger')
        return redirect(url_for('storeroom_inventory.listar'))
    produtos = _produtos_do_escopo(tipo, valor)
    if not produtos:
        flash('Não há produtos ativos nesse escopo para contar.', 'warning')
        return redirect(url_for('storeroom_inventory.listar'))
    inventario = AlmoxInventario(
        codigo=_novo_codigo(), descricao=(request.form.get('descricao') or '').strip()[:120] or None,
        escopo_tipo=tipo, escopo_valor=valor or None, cega=request.form.get('cega') == '1', status=ABERTO,
        criado_por=session.get('username', 'Sistema'), criado_em=datetime.now().isoformat())
    db.session.add(inventario)
    db.session.flush()
    itens = [AlmoxInventarioItem(inventario_id=inventario.id, produto_id=p.id, quantidade_sistema=p.quantidade_atual or 0)
             for p in produtos]
    db.session.add_all(itens)
    db.session.commit()
    _sync(enqueue_storeroom_inventory, inventario)
    for item in itens:
        _sync(enqueue_storeroom_inventory_item, item)
    flash(f'Inventário {inventario.codigo} aberto com {len(itens)} produto(s).', 'success')
    return redirect(url_for('storeroom_inventory.contagem', id=inventario.id))


@storeroom_inventory_bp.route('/<int:id>')
@login_required
@permission_required('perm_almoxarifado')
def contagem(id):
    inventario = _inventario_ou_aviso(id)
    if not inventario:
        return redirect(url_for('storeroom_inventory.listar'))
    if inventario.status != ABERTO:
        return redirect(url_for('storeroom_inventory.revisar', id=id))
    itens = sorted(AlmoxInventarioItem.query.filter_by(inventario_id=id).all(), key=lambda i: (
        i.produto.endereco.codigo if i.produto.endereco else '~', i.produto.nome or ''))
    return render_template('storeroom/inventario_contagem.html', inventario=inventario, itens=itens)


@storeroom_inventory_bp.route('/<int:id>/contar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def contar(id):
    """Grava a contagem de um produto (chamada pela tela de contagem, em JSON)."""
    inventario = db.session.get(AlmoxInventario, id)
    if not inventario or inventario.status != ABERTO:
        return jsonify({'ok': False, 'mensagem': 'Inventário não está aberto.'}), 400
    produto_id = request.form.get('produto_id', type=int)
    texto = (request.form.get('quantidade') or '').strip()
    item = AlmoxInventarioItem.query.filter_by(inventario_id=id, produto_id=produto_id).first()
    if not item:
        return jsonify({'ok': False, 'mensagem': 'Produto não faz parte deste inventário.'}), 404
    if texto == '':                          # limpar a contagem
        item.quantidade_contada, item.contado_por, item.contado_em = None, None, None
    else:
        if not texto.isdigit():
            return jsonify({'ok': False, 'mensagem': 'Digite um número inteiro (zero ou mais).'}), 400
        item.quantidade_contada = int(texto)
        item.contado_por = session.get('username', 'Sistema')
        item.contado_em = datetime.now().isoformat()
    db.session.commit()
    _sync(enqueue_storeroom_inventory_item, item)
    total = AlmoxInventarioItem.query.filter_by(inventario_id=id).count()
    contados = AlmoxInventarioItem.query.filter(AlmoxInventarioItem.inventario_id == id,
                                                AlmoxInventarioItem.quantidade_contada.isnot(None)).count()
    return jsonify({'ok': True, 'contados': contados, 'total': total})


@storeroom_inventory_bp.route('/<int:id>/revisar')
@login_required
@permission_required('perm_almoxarifado')
def revisar(id):
    inventario = _inventario_ou_aviso(id)
    if not inventario:
        return redirect(url_for('storeroom_inventory.listar'))
    linhas = calcular_linhas(inventario)
    resumo = {
        'total': len(linhas),
        'contados': sum(1 for l in linhas if l['contado'] is not None),
        'divergentes': sum(1 for l in linhas if l['diferenca']),
        'valor': sum(l['valor'] for l in linhas),
    }
    resumo['pendentes'] = resumo['total'] - resumo['contados']
    return render_template('storeroom/inventario_revisao.html', inventario=inventario, linhas=linhas, resumo=resumo,
                           pode_aprovar=bool(session.get('perm_config')))


@storeroom_inventory_bp.route('/<int:id>/aprovar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def aprovar(id):
    if not session.get('perm_config'):
        flash('Só um administrador pode aprovar o inventário.', 'danger')
        return redirect(url_for('storeroom_inventory.revisar', id=id))
    inventario = db.session.get(AlmoxInventario, id)
    if not inventario or inventario.status != ABERTO:
        flash('Este inventário não está mais aberto.', 'warning')
        return redirect(url_for('storeroom_inventory.listar'))
    usuario = session.get('username', 'Sistema')
    agora = datetime.now().isoformat()
    movimentos, produtos, itens_alterados = [], [], []
    for linha in calcular_linhas(inventario):
        item, produto, diferenca = linha['item'], linha['produto'], linha['diferenca']
        if diferenca is None:
            continue                                 # não contado: não mexe no estoque
        item.ajuste = diferenca
        itens_alterados.append(item)
        if diferenca == 0:
            continue
        movimento = AlmoxMovimentacao(
            produto_id=produto.id, tipo='ENTRADA' if diferenca > 0 else 'SAIDA', quantidade=abs(diferenca), usuario=usuario,
            destino_id='Inventário', motivo=MOTIVO_AJUSTE, documento=inventario.codigo, data_movimentacao=agora,
            observacao=f'Contado {item.quantidade_contada}; esperado {linha["esperado"]}')
        produto.quantidade_atual = (produto.quantidade_atual or 0) + diferenca
        movimentos.append(movimento)
        produtos.append(produto)
        db.session.add(movimento)
    inventario.status, inventario.concluido_por, inventario.concluido_em = CONCLUIDO, usuario, agora
    inventario.observacao = (request.form.get('observacao') or '').strip()[:300] or inventario.observacao
    db.session.commit()
    from storeroom import _queue_movement_sync, _queue_product_sync
    for produto in produtos:
        _queue_product_sync(produto)
    for movimento in movimentos:
        _queue_movement_sync(movimento)
    for item in itens_alterados:
        _sync(enqueue_storeroom_inventory_item, item)
    _sync(enqueue_storeroom_inventory, inventario)
    flash(f'Inventário {inventario.codigo} aprovado: {len(movimentos)} ajuste(s) de estoque registrado(s).', 'success')
    return redirect(url_for('storeroom_inventory.revisar', id=id))


@storeroom_inventory_bp.route('/<int:id>/cancelar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def cancelar(id):
    inventario = db.session.get(AlmoxInventario, id)
    if not inventario or inventario.status != ABERTO:
        flash('Este inventário não está mais aberto.', 'warning')
        return redirect(url_for('storeroom_inventory.listar'))
    inventario.status = CANCELADO
    inventario.concluido_por = session.get('username', 'Sistema')
    inventario.concluido_em = datetime.now().isoformat()
    db.session.commit()
    _sync(enqueue_storeroom_inventory, inventario)
    flash(f'Inventário {inventario.codigo} cancelado. Nenhum estoque foi alterado.', 'info')
    return redirect(url_for('storeroom_inventory.listar'))


@storeroom_inventory_bp.route('/<int:id>/folha')
@login_required
@permission_required('perm_almoxarifado')
def folha(id):
    """Folha de contagem para imprimir (sem a quantidade do sistema)."""
    inventario = _inventario_ou_aviso(id)
    if not inventario:
        return redirect(url_for('storeroom_inventory.listar'))
    itens = sorted(AlmoxInventarioItem.query.filter_by(inventario_id=id).all(), key=lambda i: (
        i.produto.endereco.codigo if i.produto.endereco else '~', i.produto.nome or ''))
    return render_template('storeroom/inventario_folha.html', inventario=inventario, itens=itens,
                           emitido_em=datetime.now().strftime('%d/%m/%Y %H:%M'))


@storeroom_inventory_bp.route('/<int:id>/exportar')
@login_required
@permission_required('perm_almoxarifado')
def exportar(id):
    inventario = _inventario_ou_aviso(id)
    if not inventario:
        return redirect(url_for('storeroom_inventory.listar'))
    linhas = [{
        'SKU': l['produto'].sku, 'Produto': l['produto'].nome,
        'Endereço': l['produto'].endereco.codigo if l['produto'].endereco else '',
        'Foto na abertura': l['item'].quantidade_sistema, 'Movimento desde a abertura': l['movimento'],
        'Esperado': l['esperado'], 'Contado': l['contado'], 'Diferença': l['diferenca'],
        'Custo unitário (R$)': l['produto'].custo_unitario or 0, 'Valor da diferença (R$)': l['valor'],
        'Contado por': l['item'].contado_por,
    } for l in calcular_linhas(inventario)]
    saida = io.BytesIO()
    with pd.ExcelWriter(saida, engine='openpyxl') as escritor:
        pd.DataFrame(linhas).to_excel(escritor, index=False, sheet_name='Inventario')
    saida.seek(0)
    return send_file(saida, as_attachment=True, download_name=f'{inventario.codigo}.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
