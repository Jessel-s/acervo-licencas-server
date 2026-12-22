"""Inventario por contagem do almoxarifado: cenario completo em banco temporario e migracao do banco existente."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import banco_local
from models import db

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CenarioInventarioTests(unittest.TestCase):
    def test_rotas_em_banco_temporario(self):
        resultado = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_inventario.py')],
                                   capture_output=True, text=True, cwd=RAIZ, timeout=240)
        self.assertEqual(resultado.returncode, 0, resultado.stdout[-1500:] + resultado.stderr[-2500:])
        self.assertIn('OK', resultado.stdout)


class MigracaoTests(unittest.TestCase):
    def test_banco_existente_ganha_as_tabelas_novas_sem_perder_dados(self):
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, 'antigo.db')
        con = sqlite3.connect(caminho)
        con.execute('CREATE TABLE almox_produtos (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, nome TEXT NOT NULL, categoria TEXT, '
                    'quantidade_atual INTEGER, estoque_minimo INTEGER, custo_unitario REAL)')
        con.execute("INSERT INTO almox_produtos (sku, nome, quantidade_atual) VALUES ('X', 'PRODUTO X', 4)")
        con.commit()
        con.close()
        resumo = banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))
        self.assertEqual(resumo['acao'], 'atualizado')
        con = sqlite3.connect(caminho)
        tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({'almox_inventarios', 'almox_inventario_itens', 'almox_enderecos'} <= tabelas)
        self.assertEqual(con.execute('SELECT sku, quantidade_atual, ativo, unidade FROM almox_produtos').fetchall(),
                         [('X', 4, 1, 'UN')])
        indices = {r[1] for r in con.execute('PRAGMA index_list(almox_inventario_itens)')}
        self.assertIn('ix_almox_inv_itens_inv', indices)
        con.close()


if __name__ == '__main__':
    unittest.main()
