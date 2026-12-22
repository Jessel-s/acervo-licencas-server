"""Troca o banco do app por um banco TEMPORARIO (com alguns dados) durante um teste.

Assim os testes de tela nunca dependem do banco de desenvolvimento nem o alteram.
Uso:  setUpModule -> banco_temporario.ativar()   /   tearDownModule -> banco_temporario.desativar()
"""
import os
import shutil
import tempfile
from datetime import datetime

from sqlalchemy import create_engine

import app as aplicacao
import banco_local
from models import Ativo, AlmoxProduto, Problema, Usuario, db

_estado = {}


def ativar():
    pasta = tempfile.mkdtemp(prefix='teste_acervo_')
    caminho = os.path.join(pasta, 'temporario.db')
    banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))
    with aplicacao.app.app_context():
        _estado['original'] = db._app_engines[aplicacao.app][None]
        db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
        assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
        db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True,
                               perm_config=True, perm_kiosk=True, perm_chamados=True, perm_ajuda=True,
                               perm_almoxarifado=True))
        db.session.add_all([
            Ativo(id='00001', numero_carrinho=1, tipo='Notebook', modelo='DELL', status='Disponível', localizacao='LAB'),
            Ativo(id='00002', numero_carrinho=2, tipo='Notebook', modelo='LENOVO', status='Em manutenção', localizacao='LAB'),
            AlmoxProduto(sku='BAT-1', nome='BATERIA', quantidade_atual=5, custo_unitario=10.0, ativo=True, unidade='UN'),
        ])
        db.session.commit()
    _estado['pasta'] = pasta


def desativar():
    with aplicacao.app.app_context():
        db.session.remove()
        db.engine.dispose()
        db._app_engines[aplicacao.app][None] = _estado.pop('original')
    shutil.rmtree(_estado.pop('pasta', ''), ignore_errors=True)
