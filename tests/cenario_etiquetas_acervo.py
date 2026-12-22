"""Cenario das etiquetas do Acervo (Inventario) em banco temporario. Aborta se o banco nao for o temporario."""
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
from models import Ativo, Usuario, db  # noqa: E402

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))
aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True

with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True, perm_config=True,
                           perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    db.session.add(Ativo(id='00012', tipo='Notebook'))
    db.session.add(Ativo(id='00013', tipo='Tablet'))
    db.session.commit()
    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1,
                  'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1,
                  'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    assert c.get('/inventario').status_code == 200

    # sem selecao: volta ao inventario
    assert c.post('/etiquetas', data={}).status_code == 302
    r = c.post('/etiquetas', data={'selected_ids': ['00012', '00013']})
    html = r.data.decode()
    assert r.status_code == 200 and 'name="modelo"' in html and '<option value="d110" selected' in html and html.count('name="selected_ids"') == 2

    for modelo in ('d110', '30x20', '60x40', '100x50', 'a4-21'):
        for codigo in ('qr', 'barras', 'ambos'):
            r = c.post('/gerar_qr', data={'selected_ids': ['00012', '00013'], 'modelo': modelo, 'codigo': codigo, 'copias': 2})
            assert r.status_code == 200 and r.data.decode().count('<img src="data:image/png;base64') == 4, (modelo, codigo, r.status_code)
    r = c.post('/gerar_qr', data={'selected_ids': ['00012'], 'modelo': 'inexistente'})
    assert r.status_code == 200 and 'Padrão 40' in r.data.decode()
    r = c.post('/gerar_qr', data={'selected_ids': ['00012'], 'modelo': '25x25', 'codigo': 'barras'})
    assert 'saíram em QR' in r.data.decode()

    r = c.get('/download_qr/00012')
    assert r.status_code == 200 and r.mimetype == 'image/png' and r.data[:4] == b'\x89PNG'
    r = c.get('/download_qr/00012?modelo=60x40&codigo=barras')
    assert r.status_code == 200 and r.mimetype == 'image/png'

print('OK')
