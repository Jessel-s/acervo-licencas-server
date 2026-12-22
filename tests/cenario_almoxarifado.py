"""Cenario do almoxarifado (Fase 1) executado em processo separado, SEMPRE em um banco temporario.

Chamado por tests/test_almoxarifado_fase1.py. Aborta antes de gravar qualquer coisa se, por algum motivo,
o banco em uso nao for o temporario (nunca toca no banco de desenvolvimento nem na fila de sincronizacao).
"""
import os
import re
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import storeroom  # noqa: E402
from models import AlmoxEndereco, AlmoxMovimentacao, AlmoxProduto, Usuario, db  # noqa: E402

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))

# Nada de fila de sincronizacao real: os envios viram registros em memoria.
eventos = []
storeroom.enqueue_storeroom_product = lambda p, op='upsert': eventos.append(('produto', p.id, op))
storeroom.enqueue_storeroom_movement = lambda m, op='upsert': eventos.append(('movimentacao', m.id, op))
storeroom.enqueue_storeroom_address = lambda a, op='upsert': eventos.append(('endereco', a.id, op))

aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True

with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)

    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True,
                           perm_config=True, perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    db.session.commit()
    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1,
                  'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1,
                  'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    # --- endereco: codigo montado e sem repeticao
    r = c.post('/almoxarifado/enderecos/novo', data={'deposito': 'a', 'corredor': '03', 'prateleira': '02', 'nivel': 'b'})
    assert r.status_code == 302
    endereco = AlmoxEndereco.query.one()
    assert endereco.codigo == 'A-03-02-B' and endereco.ativo is True
    c.post('/almoxarifado/enderecos/novo', data={'deposito': 'A', 'corredor': '03', 'prateleira': '02', 'nivel': 'B'})
    assert AlmoxEndereco.query.count() == 1, 'endereco repetido nao pode ser criado'
    c.post('/almoxarifado/enderecos/novo', data={})
    assert AlmoxEndereco.query.count() == 1, 'endereco vazio nao pode ser criado'

    # --- produto completo
    r = c.post('/almoxarifado/produtos/novo', data={
        'sku': 'zz-teste-9', 'nome': 'cabo hdmi', 'categoria': 'Cabos', 'estoque_minimo': 2, 'quantidade_inicial': 10,
        'unidade': 'un', 'codigo_barras': '7891000100103', 'marca': 'acme', 'fornecedor': 'loja x',
        'estoque_maximo': 50, 'endereco_id': endereco.id})
    assert r.status_code == 302
    p = AlmoxProduto.query.one()
    assert (p.sku, p.unidade, p.codigo_barras, p.marca, p.estoque_maximo, p.ativo) == (
        'ZZ-TESTE-9', 'UN', '7891000100103', 'ACME', 50, True)
    assert p.endereco.codigo == 'A-03-02-B'
    inicial = AlmoxMovimentacao.query.one()
    assert inicial.motivo == 'Estoque inicial' and inicial.quantidade == 10

    # --- movimentacao com motivo, documento e setor (e motivo invalido e ignorado)
    c.post('/almoxarifado/movimentar', data={'produto_id': p.id, 'tipo': 'SAIDA', 'quantidade': 3, 'motivo': 'Consumo',
                                            'documento': 'req 77', 'setor': 'financeiro'})
    c.post('/almoxarifado/movimentar', data={'produto_id': p.id, 'tipo': 'ENTRADA', 'quantidade': 1, 'motivo': 'Qualquer'})
    saida, entrada = AlmoxMovimentacao.query.order_by(AlmoxMovimentacao.id)[1:3]
    assert (saida.motivo, saida.documento, saida.setor) == ('Consumo', 'REQ 77', 'FINANCEIRO')
    assert entrada.motivo is None
    db.session.refresh(p)
    assert p.quantidade_atual == 8

    # --- leitura pelo codigo de barras na movimentacao
    c.post('/almoxarifado/movimentar', data={'busca_produto': '7891000100103', 'tipo': 'SAIDA', 'quantidade': 1})
    db.session.refresh(p)
    assert p.quantidade_atual == 7

    # --- produto inativo nao movimenta e some da lista padrao
    c.post(f'/almoxarifado/produtos/editar/{p.id}', data={'nome': 'cabo hdmi', 'categoria': 'Cabos', 'estoque_minimo': 2,
                                                          'unidade': 'UN', 'ativo': '0', 'codigo_barras': '7891000100103'})
    db.session.refresh(p)
    assert p.ativo is False
    c.post('/almoxarifado/movimentar', data={'produto_id': p.id, 'tipo': 'SAIDA', 'quantidade': 1})
    db.session.refresh(p)
    assert p.quantidade_atual == 7, 'produto inativo nao pode ser movimentado'
    assert b'ZZ-TESTE-9' not in c.get('/almoxarifado/produtos').data
    assert b'ZZ-TESTE-9' in c.get('/almoxarifado/produtos?situacao=inativos').data
    c.post(f'/almoxarifado/produtos/editar/{p.id}', data={'nome': 'cabo hdmi', 'categoria': 'Cabos', 'estoque_minimo': 2,
                                                          'unidade': 'UN', 'ativo': '1', 'endereco_id': endereco.id, 'codigo_barras': '7891000100103'})

    # --- leitura de codigos
    r = c.get('/almoxarifado/ler?codigo=7891000100103')
    assert f'produto={p.id}' in r.headers['Location']
    r = c.get('/almoxarifado/ler?codigo=END:A-03-02-B')
    assert r.headers['Location'].endswith(f'/almoxarifado/enderecos/{endereco.id}')
    r = c.get('/almoxarifado/ler?codigo=NAO-EXISTE')
    assert r.headers['Location'].endswith('/almoxarifado/')

    # --- telas
    for url in ('/almoxarifado/', f'/almoxarifado/?produto={p.id}', '/almoxarifado/produtos', '/almoxarifado/enderecos',
                f'/almoxarifado/enderecos/{endereco.id}', '/almoxarifado/etiquetas', '/almoxarifado/etiquetas?tipo=endereco',
                '/almoxarifado/historico', '/almoxarifado/relatorio_baixo_estoque'):
        r = c.get(url)
        assert r.status_code in (200, 302), (url, r.status_code)
    historico = c.get('/almoxarifado/historico').data.decode()
    assert 'REQ 77' in historico and 'FINANCEIRO' in historico and 'Consumo' in historico

    # --- etiquetas
    for modelo in ('d110', '25x25', '100x50', 'a4-21'):
        for codigo in ('qr', 'barras', 'ambos'):
            r = c.get(f'/almoxarifado/etiquetas/imprimir?tipo=produto&ids={p.id}&modelo={modelo}&codigo={codigo}&copias=2')
            html = r.data.decode()
            assert r.status_code == 200 and html.count('<img src="data:image/png;base64') == 2, (modelo, codigo, r.status_code)
    r = c.get(f'/almoxarifado/etiquetas/imprimir?tipo=endereco&ids={endereco.id}&modelo=a4-65&codigo=qr&copias=3')
    assert r.status_code == 200 and r.data.decode().count('<img src="data:image/png;base64') == 3
    assert c.get(f'/almoxarifado/etiquetas/imprimir?tipo=produto&ids={p.id}&modelo=inexistente').status_code == 200   # volta ao padrao
    assert 'name="modelo"' in c.get('/almoxarifado/etiquetas').data.decode()
    assert c.get('/almoxarifado/etiquetas/imprimir?tipo=produto&ids=').status_code == 302
    assert c.get(f'/almoxarifado/produtos/imprimir_qr/{p.id}').status_code == 302

    # --- sincronizacao: cada alteracao entrou na fila
    tipos = {e[0] for e in eventos}
    assert tipos == {'produto', 'movimentacao', 'endereco'}, tipos

print('OK')
