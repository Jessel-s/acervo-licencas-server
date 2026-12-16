import csv
import io
import os
import sqlite3
import tempfile
import unittest
import zipfile

from exportar_dados import gerar_zip_de_dados


class ExportarDadosTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = os.path.join(self.pasta, 'banco.db')
        c = sqlite3.connect(self.caminho)
        c.execute('CREATE TABLE notebooks (patrimonio TEXT, modelo TEXT, obs TEXT)')
        c.execute("INSERT INTO notebooks VALUES ('00001', 'Dell Inspiron ção', '=CMD()')")
        c.execute('CREATE TABLE usuarios (id INTEGER, username TEXT, password_hash TEXT)')
        c.execute("INSERT INTO usuarios VALUES (1, 'admin', 'segredo123')")
        c.execute('CREATE TABLE configuracoes_sistema (chave TEXT, valor TEXT)')
        c.execute("INSERT INTO configuracoes_sistema VALUES ('x', 'y')")
        c.execute('CREATE TABLE alembic_version (v TEXT)')
        c.commit()
        c.close()
        self.pacote = zipfile.ZipFile(io.BytesIO(gerar_zip_de_dados(self.caminho)))

    def tearDown(self):
        try:
            os.remove(self.caminho)
            os.rmdir(self.pasta)
        except OSError:
            pass

    def test_tabelas_do_cliente_saem_e_internas_nao(self):
        nomes = set(self.pacote.namelist())
        self.assertEqual(nomes, {'LEIAME.txt', 'notebooks.csv', 'usuarios.csv'})

    def test_senha_nao_sai(self):
        texto = self.pacote.read('usuarios.csv').decode('utf-8-sig')
        self.assertNotIn('segredo123', texto)
        self.assertNotIn('password_hash', texto)
        self.assertIn('admin', texto)

    def test_acentos_e_protecao_de_formula(self):
        linhas = list(csv.reader(io.StringIO(self.pacote.read('notebooks.csv').decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(linhas[1][1], 'Dell Inspiron ção')
        self.assertEqual(linhas[1][2], "'=CMD()")

    def test_nao_altera_o_banco(self):
        c = sqlite3.connect(self.caminho)
        self.assertEqual(c.execute('SELECT COUNT(*) FROM notebooks').fetchone()[0], 1)
        c.close()


if __name__ == '__main__':
    unittest.main()
