"""Cenario dos fornecedores e do recebimento por nota fiscal, em banco temporario (aborta se nao for o temporario)."""
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import storeroom  # noqa: E402
import storeroom_notas  # noqa: E402
from models import (AlmoxEndereco, AlmoxFornecedor, AlmoxMovimentacao, AlmoxProduto, AlmoxRecebimento,  # noqa: E402
                    AlmoxRecebimentoItem, Usuario, db)

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))

eventos = []
storeroom.enqueue_storeroom_product = lambda p, op='upsert': eventos.append(('produto', p.id, op))
storeroom.enqueue_storeroom_movement = lambda m, op='upsert': eventos.append(('movimentacao', m.id, op))
storeroom_notas.enqueue_storeroom_supplier = lambda f, op='upsert': eventos.append(('fornecedor', f.id, op))
storeroom_notas.enqueue_storeroom_receipt = lambda r, op='upsert': eventos.append(('recebimento', r.id, op))
storeroom_notas.enqueue_storeroom_receipt_item = lambda i, op='upsert': eventos.append(('item', i.id, op))

aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True

with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True, perm_config=True,
                           perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    db.session.add(AlmoxEndereco(codigo='A-01-01-A', ativo=True))
    cabo = AlmoxProduto(sku='CAB-1', nome='CABO 1', quantidade_atual=5, ativo=True, unidade='UN', codigo_barras='7891000100103')
    mouse = AlmoxProduto(sku='MOU-1', nome='MOUSE 1', quantidade_atual=0, ativo=True, unidade='UN')
    inativo = AlmoxProduto(sku='OLD-1', nome='ANTIGO', quantidade_atual=0, ativo=False, unidade='UN')
    db.session.add_all([cabo, mouse, inativo])
    db.session.commit()
    ids = dict(cabo=cabo.id, mouse=mouse.id, inativo=inativo.id)
    end_id = AlmoxEndereco.query.first().id

    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1, 'perm_kiosk': 1,
                  'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1, 'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    # --- fornecedores
    assert 'Nenhum fornecedor' in c.get('/almoxarifado/fornecedores').data.decode()
    c.post('/almoxarifado/fornecedores/novo', data={'nome': 'kabum ltda', 'documento': '12.345.678/0001-90', 'contato': 'Ana'})
    c.post('/almoxarifado/fornecedores/novo', data={'nome': 'KABUM LTDA'})                  # repetido: recusa
    c.post('/almoxarifado/fornecedores/novo', data={'nome': ''})                             # vazio: recusa
    forn = AlmoxFornecedor.query.all()
    assert [f.nome for f in forn] == ['KABUM LTDA'] and forn[0].ativo is True
    fid = forn[0].id
    assert ('fornecedor', fid, 'upsert') in eventos
    c.post(f'/almoxarifado/fornecedores/{fid}/editar', data={'nome': 'KABUM COMERCIO', 'telefone': '1199', 'ativo': '1'})
    assert db.session.get(AlmoxFornecedor, fid).nome == 'KABUM COMERCIO'
    assert 'KABUM COMERCIO' in c.get('/almoxarifado/fornecedores').data.decode()

    # --- abrir nota: exige fornecedor e numero
    c.post('/almoxarifado/notas/nova', data={'fornecedor_id': fid, 'documento': ''})
    assert AlmoxRecebimento.query.count() == 0
    r = c.post('/almoxarifado/notas/nova', data={'fornecedor_id': fid, 'documento': 'nf 555'})
    nota = AlmoxRecebimento.query.one()
    assert r.status_code == 302 and nota.codigo.startswith('REC-') and nota.codigo.endswith('-001') and nota.documento == 'NF 555' and nota.status == 'Aberto'
    nid = nota.id
    assert ('recebimento', nid, 'upsert') in eventos
    assert 'Conferir itens' in c.get(f'/almoxarifado/notas/{nid}').data.decode()
    assert 'NF 555' in c.get('/almoxarifado/notas').data.decode()

    # --- conferencia: bipar soma, codigo desconhecido avisa, produto escolhido na lista
    c.post(f'/almoxarifado/notas/{nid}/ler', data={'codigo': '7891000100103'})
    c.post(f'/almoxarifado/notas/{nid}/ler', data={'codigo': '7891000100103', 'quantidade': '4'})
    c.post(f'/almoxarifado/notas/{nid}/ler', data={'codigo': '9999999999999'})
    c.post(f'/almoxarifado/notas/{nid}/ler', data={'codigo': 'MOU-1'})
    itens = {i.produto_id: i for i in AlmoxRecebimentoItem.query.all()}
    assert len(itens) == 2 and itens[ids['cabo']].quantidade_conferida == 5 and itens[ids['mouse']].quantidade_conferida == 1
    c.post(f'/almoxarifado/notas/{nid}/itens', data={'produto_id': ids['mouse'], 'quantidade_nota': 10, 'quantidade_conferida': 8, 'endereco_id': end_id})
    c.post(f'/almoxarifado/notas/{nid}/itens', data={'produto_id': ids['cabo'], 'quantidade_nota': 5})
    c.post(f'/almoxarifado/notas/{nid}/itens', data={'produto_id': ids['inativo'], 'quantidade_conferida': 3})     # inativo: recusa
    c.post(f'/almoxarifado/notas/{nid}/itens', data={'produto_id': ids['mouse'], 'quantidade_conferida': -2})      # negativo: recusa
    db.session.expire_all()
    itens = {i.produto_id: i for i in AlmoxRecebimentoItem.query.all()}
    assert len(itens) == 2 and itens[ids['mouse']].quantidade_conferida == 8 and itens[ids['mouse']].quantidade_nota == 10 and itens[ids['mouse']].endereco_id == end_id
    pagina = c.get(f'/almoxarifado/notas/{nid}').data.decode()
    assert 'Confere' in pagina and 'com diferença entre a nota' in pagina
    # nada entra no estoque antes de concluir
    assert db.session.get(AlmoxProduto, ids['cabo']).quantidade_atual == 5 and AlmoxMovimentacao.query.count() == 0

    # --- concluir
    eventos.clear()
    c.post(f'/almoxarifado/notas/{nid}/concluir')
    db.session.expire_all()
    nota = db.session.get(AlmoxRecebimento, nid)
    assert nota.status == 'Concluído' and nota.concluido_por == 'admin' and nota.concluido_em
    assert db.session.get(AlmoxProduto, ids['cabo']).quantidade_atual == 10 and db.session.get(AlmoxProduto, ids['mouse']).quantidade_atual == 8
    assert db.session.get(AlmoxProduto, ids['mouse']).endereco_id == end_id and db.session.get(AlmoxProduto, ids['mouse']).fornecedor == 'KABUM COMERCIO'
    movs = AlmoxMovimentacao.query.order_by(AlmoxMovimentacao.id).all()
    assert [(m.tipo, m.quantidade, m.motivo, m.documento) for m in movs] == [('ENTRADA', 5, 'Compra', 'NF 555'), ('ENTRADA', 8, 'Compra', 'NF 555')]
    assert sum(1 for e in eventos if e[0] == 'movimentacao') == 2 and sum(1 for e in eventos if e[0] == 'produto') == 2 and ('recebimento', nid, 'upsert') in eventos

    # --- depois de concluida nao muda mais nem entra duas vezes
    c.post(f'/almoxarifado/notas/{nid}/concluir')
    c.post(f'/almoxarifado/notas/{nid}/ler', data={'codigo': 'MOU-1'})
    c.post(f'/almoxarifado/notas/{nid}/cancelar')
    db.session.expire_all()
    assert db.session.get(AlmoxProduto, ids['mouse']).quantidade_atual == 8 and AlmoxMovimentacao.query.count() == 2
    assert db.session.get(AlmoxRecebimento, nid).status == 'Concluído'
    assert 'Imprimir comprovante' in c.get(f'/almoxarifado/notas/{nid}').data.decode()
    assert 'KABUM COMERCIO' in c.get('/almoxarifado/fornecedores').data.decode()

    # --- nota vazia nao conclui; cancelar nao movimenta estoque; numeracao sequencial
    c.post('/almoxarifado/notas/nova', data={'fornecedor_id': fid, 'documento': 'NF 556'})
    n2 = AlmoxRecebimento.query.filter_by(documento='NF 556').one()
    assert n2.codigo.endswith('-002')
    c.post(f'/almoxarifado/notas/{n2.id}/concluir')
    assert db.session.get(AlmoxRecebimento, n2.id).status == 'Aberto'
    c.post(f'/almoxarifado/notas/{n2.id}/ler', data={'codigo': 'CAB-1'})
    c.post(f'/almoxarifado/notas/{n2.id}/cancelar')
    db.session.expire_all()
    assert db.session.get(AlmoxRecebimento, n2.id).status == 'Cancelado' and db.session.get(AlmoxProduto, ids['cabo']).quantidade_atual == 10
    c.post(f'/almoxarifado/notas/{n2.id}/ler', data={'codigo': 'CAB-1'})
    assert AlmoxRecebimentoItem.query.filter_by(recebimento_id=n2.id).one().quantidade_conferida == 1     # cancelada nao recebe mais leituras

    # --- remover item de nota aberta
    c.post('/almoxarifado/notas/nova', data={'fornecedor_id': fid, 'documento': 'NF 557'})
    n3 = AlmoxRecebimento.query.filter_by(documento='NF 557').one()
    c.post(f'/almoxarifado/notas/{n3.id}/ler', data={'codigo': 'CAB-1'})
    item = AlmoxRecebimentoItem.query.filter_by(recebimento_id=n3.id).one()
    c.post(f'/almoxarifado/notas/{n3.id}/itens/{item.id}/remover')
    assert AlmoxRecebimentoItem.query.filter_by(recebimento_id=n3.id).count() == 0 and ('item', item.id, 'delete') in eventos
    assert c.get('/almoxarifado/notas?status=Aberto').status_code == 200 and c.get('/almoxarifado/notas/9999').status_code == 302

print('OK')
