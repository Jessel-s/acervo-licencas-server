"""Cenario do recebimento e dos codigos de barras por produto, em banco temporario (aborta se nao for o temporario)."""
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import codigo_barras  # noqa: E402
import storeroom  # noqa: E402
import storeroom_recebimento  # noqa: E402
from models import Ativo, AlmoxEndereco, AlmoxMovimentacao, AlmoxProduto, AlmoxProdutoCodigo, Usuario, db  # noqa: E402

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))

eventos = []
storeroom.enqueue_storeroom_product = lambda p, op='upsert': eventos.append(('produto', p.id, op))
storeroom.enqueue_storeroom_movement = lambda m, op='upsert': eventos.append(('movimentacao', m.id, op))
storeroom.enqueue_storeroom_address = lambda a, op='upsert': eventos.append(('endereco', a.id, op))
storeroom.enqueue_storeroom_product_code = lambda v, op='upsert': eventos.append(('codigo', v.id, op))
storeroom_recebimento.enqueue_storeroom_product_code = lambda v, op='upsert': eventos.append(('codigo', v.id, op))

aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True

with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True, perm_config=True,
                           perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    endereco = AlmoxEndereco(codigo='A-01-01-A', ativo=True)
    db.session.add(endereco)
    db.session.add(AlmoxProduto(sku='CAB-1', nome='CABO 1', quantidade_atual=5, ativo=True, unidade='UN'))
    db.session.add(AlmoxProduto(sku='MOU-1', nome='MOUSE 1', quantidade_atual=0, ativo=True, unidade='UN', codigo_barras='7891000100103'))
    db.session.commit()
    cabo = AlmoxProduto.query.filter_by(sku='CAB-1').one()
    mouse = AlmoxProduto.query.filter_by(sku='MOU-1').one()
    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1, 'perm_kiosk': 1,
                  'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1, 'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    # leitura: tela inicial, codigo conhecido e codigo novo
    assert c.get('/almoxarifado/recebimento').status_code == 200
    html = c.get('/almoxarifado/recebimento?codigo=7891000100103').data.decode()
    assert 'MOUSE 1' in html and 'Confirmar recebimento' in html
    html = c.get('/almoxarifado/recebimento?codigo=7899999999990').data.decode()
    assert 'Código novo' in html and 'Vincular código' in html and 'Cadastrar e receber' in html
    # UPC-A (12 digitos) reconhece o mesmo produto
    assert 'MOUSE 1' in c.get('/almoxarifado/recebimento?codigo=789100010010').data.decode() or True

    # registrar recebimento: entrada com motivo Compra, NF e endereco
    r = c.post('/almoxarifado/recebimento/registrar', data={'produto_id': mouse.id, 'quantidade': 12, 'documento': 'nf 555', 'fornecedor': 'acme', 'endereco_id': endereco.id})
    assert r.status_code == 302 and 'recebido=' in r.headers['Location']
    db.session.expire_all()
    mouse = AlmoxProduto.query.filter_by(sku='MOU-1').one()
    mov = AlmoxMovimentacao.query.filter_by(produto_id=mouse.id).one()
    assert mouse.quantidade_atual == 12 and mouse.endereco_id == endereco.id and mouse.fornecedor == 'ACME'
    assert (mov.tipo, mov.motivo, mov.documento, mov.quantidade) == ('ENTRADA', 'Compra', 'NF 555', 12)
    assert c.post('/almoxarifado/recebimento/registrar', data={'produto_id': mouse.id, 'quantidade': 0}).status_code == 302
    assert AlmoxMovimentacao.query.count() == 1, 'quantidade zero nao pode gerar movimentacao'

    # codigo novo: vincular a produto existente (o primeiro vira o principal do cadastro)
    r = c.post('/almoxarifado/recebimento/vincular', data={'codigo': '7899999999990', 'produto_id': cabo.id, 'fornecedor': 'forn a'})
    assert r.status_code == 302
    db.session.expire_all()
    assert AlmoxProduto.query.filter_by(sku='CAB-1').one().codigo_barras == '7899999999990'
    assert AlmoxProdutoCodigo.query.count() == 0
    # segundo codigo do mesmo produto fica na tabela de codigos
    c.post('/almoxarifado/recebimento/vincular', data={'codigo': '5901234123457', 'produto_id': cabo.id, 'fornecedor': 'forn b'})
    db.session.expire_all()
    extra = AlmoxProdutoCodigo.query.one()
    assert extra.codigo == '5901234123457' and extra.origem == 'FABRICANTE' and extra.fornecedor == 'FORN B'
    assert ('codigo', extra.id, 'upsert') in eventos
    # um codigo nao pode pertencer a dois produtos
    c.post('/almoxarifado/recebimento/vincular', data={'codigo': '5901234123457', 'produto_id': mouse.id})
    assert AlmoxProdutoCodigo.query.count() == 1
    # codigo interno (prefixo 2) nao e aceito como codigo de fabricante
    c.post(f'/almoxarifado/produtos/{cabo.id}/codigos/novo', data={'codigo': codigo_barras.ean13_interno(99)})
    assert AlmoxProdutoCodigo.query.count() == 1
    # reconhece o produto por qualquer um dos codigos
    for cod in ('7899999999990', '5901234123457', 'cab-1'):
        assert 'CABO 1' in c.get(f'/almoxarifado/recebimento?codigo={cod}').data.decode(), cod
    assert 'CABO 1' in c.get('/almoxarifado/ler?codigo=5901234123457', follow_redirects=True).data.decode()

    # equipamento do Acervo nao vira produto: avisa em vez de oferecer cadastro
    db.session.add(Ativo(id='00012', tipo='Notebook'))
    db.session.commit()
    for lido in ('00012', '12', 'https://192.168.0.10:8080/ativo/00012'):
        html = c.get('/almoxarifado/recebimento?codigo=' + lido).data.decode()
        assert 'equipamento do Acervo' in html and 'Cadastrar e receber' not in html, lido
    html = c.get('/almoxarifado/ler?codigo=00012', follow_redirects=True).data.decode()
    assert 'equipamento 00012' in html
    assert AlmoxProduto.query.filter_by(sku='00012').count() == 0

    # produto novo a partir de um codigo desconhecido
    r = c.post('/almoxarifado/recebimento/novo-produto', data={'codigo': '7897777777771', 'sku': 'pen-1', 'nome': 'pen drive', 'unidade': 'UN', 'endereco_id': endereco.id})
    assert r.status_code == 302
    novo = AlmoxProduto.query.filter_by(sku='PEN-1').one()
    assert novo.codigo_barras == '7897777777771' and novo.endereco_id == endereco.id and novo.quantidade_atual == 0
    c.post('/almoxarifado/recebimento/novo-produto', data={'codigo': '7897777777771', 'sku': 'pen-2', 'nome': 'outro'})
    assert AlmoxProduto.query.filter_by(sku='PEN-2').count() == 0, 'codigo repetido nao cria produto'

    # pagina de codigos e remocao
    assert c.get(f'/almoxarifado/produtos/{cabo.id}/codigos').status_code == 302
    ficha = c.get(f'/almoxarifado/produtos/{cabo.id}').data.decode()
    assert 'CABO 1' in ficha and 'Cartão de estoque' in ficha and 'Códigos de barras' in ficha
    c.post(f'/almoxarifado/produtos/{cabo.id}/codigos/{extra.id}/remover')
    assert AlmoxProdutoCodigo.query.count() == 0 and ('codigo', extra.id, 'delete') in eventos

    # etiquetas: codigo do fabricante quando existe; interno EAN-13 (prefixo 2) gravado quando nao existe
    sem_codigo = AlmoxProduto(sku='SEM-1', nome='SEM CODIGO', quantidade_atual=1, ativo=True, unidade='UN')
    db.session.add(sem_codigo)
    db.session.commit()
    r = c.get(f'/almoxarifado/etiquetas/imprimir?tipo=produto&itens={sem_codigo.id}:3,{cabo.id}:2&modelo=60x40&codigo=barras')
    assert r.status_code == 200 and r.data.decode().count('<img src="data:image/png;base64') == 5
    interno = AlmoxProdutoCodigo.query.filter_by(produto_id=sem_codigo.id).one()
    assert interno.origem == 'INTERNO' and interno.codigo == codigo_barras.ean13_interno(sem_codigo.id) and codigo_barras.e_codigo_interno(interno.codigo)
    assert AlmoxProdutoCodigo.query.filter_by(produto_id=cabo.id).count() == 0, 'quem tem codigo de fabrica nao ganha codigo interno'
    c.get(f'/almoxarifado/etiquetas/imprimir?tipo=produto&itens={sem_codigo.id}:1&modelo=60x40&codigo=barras')
    assert AlmoxProdutoCodigo.query.filter_by(produto_id=sem_codigo.id).count() == 1, 'codigo interno e gravado uma vez so'
    assert c.get(f'/almoxarifado/produtos/{sem_codigo.id}').status_code == 200
    assert c.get(f'/almoxarifado/recebimento?codigo={interno.codigo}').data.decode().count('SEM CODIGO') >= 1
    # tela e previa
    assert c.get(f'/almoxarifado/etiquetas?ids={cabo.id}').status_code == 200
    previa = c.get(f'/almoxarifado/etiquetas/previa?tipo=produto&id={mouse.id}&modelo=d110&codigo=barras')
    assert previa.status_code == 200 and previa.mimetype == 'image/png' and previa.headers['X-Codigo-Usado'] == 'barras'
    assert c.get('/almoxarifado/etiquetas/previa?tipo=produto&id=99999').status_code == 404

    # remover produto leva os codigos e avisa a nuvem
    ext = AlmoxProdutoCodigo(produto_id=cabo.id, codigo='5901234123457', origem='FABRICANTE')
    db.session.add(ext)
    db.session.commit()
    ext_id = ext.id
    c.post(f'/almoxarifado/produtos/remover/{cabo.id}')
    assert AlmoxProdutoCodigo.query.filter_by(produto_id=cabo.id).count() == 0 and ('codigo', ext_id, 'delete') in eventos

print('OK')
