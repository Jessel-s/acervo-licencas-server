"""Cenario do inventario por contagem, em processo separado e SEMPRE em banco temporario.

Chamado por tests/test_inventario_almoxarifado.py. Aborta antes de gravar se o banco em uso nao for o temporario.
"""
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import storeroom  # noqa: E402
import storeroom_inventory  # noqa: E402
from models import (AlmoxEndereco, AlmoxInventario, AlmoxInventarioItem, AlmoxMovimentacao, AlmoxProduto, Usuario,  # noqa: E402
                    db)

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))

eventos = []
for modulo in (storeroom, storeroom_inventory):
    for nome in ('enqueue_storeroom_product', 'enqueue_storeroom_movement', 'enqueue_storeroom_address',
                 'enqueue_storeroom_inventory', 'enqueue_storeroom_inventory_item'):
        if hasattr(modulo, nome):
            setattr(modulo, nome, (lambda n: lambda registro, op='upsert': eventos.append((n, registro.id, op)))(nome))

aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True


def sessao(cliente, user_id, nome, admin):
    with cliente.session_transaction() as s:
        s.clear()
        s.update({'user_id': user_id, 'username': nome, 'perm_almoxarifado': 1, 'perm_config': 1 if admin else 0,
                  'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1,
                  'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})


with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)

    db.session.add_all([
        Usuario(id=1, username='admin', password='x', perm_config=True, perm_almoxarifado=True),
        Usuario(id=2, username='operador', password='x', perm_config=False, perm_almoxarifado=True),
    ])
    prateleira = AlmoxEndereco(codigo='A-01', ativo=True)
    outra = AlmoxEndereco(codigo='B-01', ativo=True)
    db.session.add_all([prateleira, outra])
    db.session.flush()
    a = AlmoxProduto(sku='INV-A', nome='PRODUTO A', categoria='Cabos', quantidade_atual=10, custo_unitario=2.5, ativo=True, endereco_id=prateleira.id)
    b = AlmoxProduto(sku='INV-B', nome='PRODUTO B', categoria='Cabos', quantidade_atual=5, custo_unitario=1.0, ativo=True, endereco_id=prateleira.id)
    c = AlmoxProduto(sku='INV-C', nome='PRODUTO C', categoria='Peças', quantidade_atual=3, custo_unitario=9.0, ativo=True, endereco_id=outra.id)
    d = AlmoxProduto(sku='INV-D', nome='PRODUTO D INATIVO', categoria='Cabos', quantidade_atual=1, ativo=False)
    db.session.add_all([a, b, c, d])
    db.session.commit()

    cl = aplicacao.app.test_client()
    sessao(cl, 2, 'operador', admin=False)

    # --- escopo vazio / invalido
    cl.post('/almoxarifado/inventario/novo', data={'escopo_tipo': 'CATEGORIA', 'escopo_valor': ''})
    assert AlmoxInventario.query.count() == 0
    cl.post('/almoxarifado/inventario/novo', data={'escopo_tipo': 'ENDERECO', 'escopo_valor': 'abc'})
    assert AlmoxInventario.query.count() == 0

    # --- inventario de toda a loja (inativo fica de fora) e contagem cega
    cl.post('/almoxarifado/inventario/novo', data={'escopo_tipo': 'TODOS', 'descricao': 'Fim de ano', 'cega': '1'})
    inv = AlmoxInventario.query.one()
    assert inv.codigo.startswith('INV-') and inv.cega is True and inv.status == 'Aberto'
    itens = AlmoxInventarioItem.query.filter_by(inventario_id=inv.id).all()
    assert {i.produto.sku for i in itens} == {'INV-A', 'INV-B', 'INV-C'}
    assert {i.produto.sku: i.quantidade_sistema for i in itens} == {'INV-A': 10, 'INV-B': 5, 'INV-C': 3}
    pagina = cl.get(f'/almoxarifado/inventario/{inv.id}').data.decode()
    assert 'PRODUTO A' in pagina and 'No sistema' not in pagina, 'contagem cega nao pode mostrar a quantidade do sistema'

    # --- movimento durante a contagem: saida de 2 do produto A (estoque 8)
    cl.post('/almoxarifado/movimentar', data={'produto_id': a.id, 'tipo': 'SAIDA', 'quantidade': 2, 'motivo': 'Consumo'})
    db.session.refresh(a)
    assert a.quantidade_atual == 8

    # --- contagem: validacoes e gravacao
    url = f'/almoxarifado/inventario/{inv.id}/contar'
    assert cl.post(url, data={'produto_id': a.id, 'quantidade': '-1'}).status_code == 400
    assert cl.post(url, data={'produto_id': a.id, 'quantidade': 'abc'}).status_code == 400
    assert cl.post(url, data={'produto_id': d.id, 'quantidade': '1'}).status_code == 404
    r = cl.post(url, data={'produto_id': a.id, 'quantidade': '7'})
    assert r.get_json() == {'ok': True, 'contados': 1, 'total': 3}, r.get_json()
    cl.post(url, data={'produto_id': b.id, 'quantidade': '5'})
    cl.post(url, data={'produto_id': b.id, 'quantidade': ''})              # limpar
    assert AlmoxInventarioItem.query.filter_by(inventario_id=inv.id, produto_id=b.id).one().quantidade_contada is None
    cl.post(url, data={'produto_id': b.id, 'quantidade': '5'})

    # --- revisao: esperado leva em conta o movimento feito depois da abertura
    revisao = cl.get(f'/almoxarifado/inventario/{inv.id}/revisar').data.decode()
    assert 'não contado' in revisao and 'Só um administrador pode aprovar' in revisao
    linhas = {l['produto'].sku: l for l in storeroom_inventory.calcular_linhas(inv)}
    assert (linhas['INV-A']['esperado'], linhas['INV-A']['diferenca'], linhas['INV-A']['valor']) == (8, -1, -2.5)
    assert linhas['INV-B']['diferenca'] == 0 and linhas['INV-C']['diferenca'] is None

    # --- operador nao aprova
    cl.post(f'/almoxarifado/inventario/{inv.id}/aprovar')
    db.session.refresh(inv)
    assert inv.status == 'Aberto'
    estoque_antes = {p.sku: p.quantidade_atual for p in AlmoxProduto.query.all()}

    # --- administrador aprova: ajusta so o que foi contado e divergente
    sessao(cl, 1, 'admin', admin=True)
    cl.post(f'/almoxarifado/inventario/{inv.id}/aprovar', data={'observacao': 'ok'})
    db.session.expire_all()
    inv = db.session.get(AlmoxInventario, inv.id)
    assert inv.status == 'Concluído' and inv.concluido_por == 'admin'
    estoque = {p.sku: p.quantidade_atual for p in AlmoxProduto.query.all()}
    assert estoque == {'INV-A': 7, 'INV-B': 5, 'INV-C': 3, 'INV-D': 1}, estoque
    ajustes = AlmoxMovimentacao.query.filter_by(documento=inv.codigo).all()
    assert len(ajustes) == 1 and (ajustes[0].tipo, ajustes[0].quantidade, ajustes[0].motivo) == ('SAIDA', 1, 'Ajuste de inventário')
    item_a = AlmoxInventarioItem.query.filter_by(inventario_id=inv.id, produto_id=a.id).one()
    assert item_a.ajuste == -1
    assert estoque_antes['INV-A'] == 8

    # --- nao aprova duas vezes; resultado continua legivel
    cl.post(f'/almoxarifado/inventario/{inv.id}/aprovar')
    assert AlmoxMovimentacao.query.filter_by(documento=inv.codigo).count() == 1
    assert db.session.get(AlmoxProduto, a.id).quantidade_atual == 7
    assert cl.get(f'/almoxarifado/inventario/{inv.id}/revisar').status_code == 200
    assert cl.get(f'/almoxarifado/inventario/{inv.id}').status_code == 302          # fechado: vai para o resultado
    assert cl.post(url, data={'produto_id': a.id, 'quantidade': '1'}).status_code == 400

    # --- inventario por endereco e cancelamento (nao mexe no estoque)
    cl.post('/almoxarifado/inventario/novo', data={'escopo_tipo': 'ENDERECO', 'escopo_valor': str(prateleira.id)})
    inv2 = AlmoxInventario.query.filter(AlmoxInventario.id != inv.id).one()
    assert {i.produto.sku for i in AlmoxInventarioItem.query.filter_by(inventario_id=inv2.id)} == {'INV-A', 'INV-B'}
    assert 'No sistema' in cl.get(f'/almoxarifado/inventario/{inv2.id}').data.decode()
    cl.post(f'/almoxarifado/inventario/{inv2.id}/contar', data={'produto_id': a.id, 'quantidade': '99'})
    cl.post(f'/almoxarifado/inventario/{inv2.id}/cancelar')
    db.session.expire_all()
    assert db.session.get(AlmoxInventario, inv2.id).status == 'Cancelado'
    assert db.session.get(AlmoxProduto, a.id).quantidade_atual == 7

    # --- outras telas e exportacao
    cl.post('/almoxarifado/inventario/novo', data={'escopo_tipo': 'CATEGORIA', 'escopo_valor': 'Peças'})
    inv3 = AlmoxInventario.query.order_by(AlmoxInventario.id.desc()).first()
    for caminho_url in ('/almoxarifado/inventario/', f'/almoxarifado/inventario/{inv.id}/folha',
                        f'/almoxarifado/inventario/{inv3.id}/folha', f'/almoxarifado/inventario/{inv3.id}'):
        assert cl.get(caminho_url).status_code == 200, caminho_url
    xlsx = cl.get(f'/almoxarifado/inventario/{inv.id}/exportar')
    assert xlsx.status_code == 200 and xlsx.data[:2] == b'PK'
    assert cl.get('/almoxarifado/inventario/9999').status_code == 302

    # --- sincronizacao: inventario, itens, ajuste e produto entraram na fila
    tipos = {e[0] for e in eventos}
    assert {'enqueue_storeroom_inventory', 'enqueue_storeroom_inventory_item', 'enqueue_storeroom_movement',
            'enqueue_storeroom_product'} <= tipos, tipos

print('OK')
