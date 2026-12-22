import os
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock

from sqlalchemy import Column, Integer, MetaData, String, Table

from banco_local import ErroAtualizacaoBanco, preparar_banco


def metadata_v1():
    m = MetaData()
    Table('ativos', m, Column('id', String, primary_key=True), Column('modelo', String))
    return m


def metadata_v2():
    """Versao nova do sistema: ativos ganhou a coluna 'cor' e surgiu a tabela 'avisos'."""
    m = MetaData()
    Table('ativos', m, Column('id', String, primary_key=True), Column('modelo', String), Column('cor', String))
    Table('avisos', m, Column('id', Integer, primary_key=True), Column('texto', String))
    return m


class BancoLocalTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.caminho = os.path.join(self.pasta, 'patrimonio_ti.db')
        self.backups = os.path.join(self.pasta, 'backups')

    def tearDown(self):
        shutil.rmtree(self.pasta, ignore_errors=True)

    def _tabelas(self):
        c = sqlite3.connect(self.caminho)
        try:
            return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            c.close()

    def _colunas(self, tabela):
        c = sqlite3.connect(self.caminho)
        try:
            return [r[1] for r in c.execute(f'PRAGMA table_info({tabela})')]
        finally:
            c.close()

    def _banco_antigo(self):
        preparar_banco(self.caminho, metadata_v1(), self.backups, migracoes=[])  # banco "de antes" das migracoes
        c = sqlite3.connect(self.caminho)
        c.execute("INSERT INTO ativos (id, modelo) VALUES ('00001', 'Dell')")
        c.commit()
        c.close()

    def test_instalacao_nova_cria_as_tabelas_sem_backup(self):
        resumo = preparar_banco(self.caminho, metadata_v2(), self.backups)
        self.assertEqual(resumo['acao'], 'criado')
        self.assertEqual(self._tabelas() - {'sqlite_sequence'}, {'ativos', 'avisos'})
        self.assertFalse(os.path.exists(self.backups))

    def test_banco_ja_atual_nao_muda_nada(self):
        preparar_banco(self.caminho, metadata_v2(), self.backups)
        resumo = preparar_banco(self.caminho, metadata_v2(), self.backups)
        self.assertEqual(resumo['acao'], 'nada')
        self.assertIsNone(resumo['backup'])

    def test_versao_nova_acrescenta_coluna_e_tabela_com_backup_e_sem_perder_dados(self):
        self._banco_antigo()
        resumo = preparar_banco(self.caminho, metadata_v2(), self.backups)
        self.assertEqual(resumo['acao'], 'atualizado')
        self.assertEqual(resumo['colunas'], ['ativos.cor'])
        self.assertTrue(os.path.isfile(resumo['backup']))
        self.assertIn('avisos', self._tabelas())
        c = sqlite3.connect(self.caminho)
        self.assertEqual(c.execute("SELECT id, modelo, cor FROM ativos").fetchall(), [('00001', 'Dell', None)])
        c.close()
        # o backup guarda o banco como era antes
        b = sqlite3.connect(resumo['backup'])
        self.assertNotIn('cor', [r[1] for r in b.execute('PRAGMA table_info(ativos)')])
        b.close()

    def test_migracao_numerada_roda_uma_unica_vez(self):
        self._banco_antigo()
        chamadas = []

        def passo(con):
            chamadas.append(1)
            con.exec_driver_sql("UPDATE ativos SET modelo = 'ATUALIZADO'")
        lista = [('padroniza modelo', passo)]
        preparar_banco(self.caminho, metadata_v1(), self.backups, migracoes=lista)
        preparar_banco(self.caminho, metadata_v1(), self.backups, migracoes=lista)
        self.assertEqual(len(chamadas), 1)

    def test_falha_devolve_o_backup_e_nao_perde_dados(self):
        self._banco_antigo()

        def passo_quebrado(con):
            con.exec_driver_sql("UPDATE ativos SET modelo = 'METADE'")
            raise RuntimeError('erro proposital')
        with self.assertRaises(ErroAtualizacaoBanco):
            preparar_banco(self.caminho, metadata_v2(), self.backups, migracoes=[('quebra', passo_quebrado)])
        self.assertEqual(self._colunas('ativos'), ['id', 'modelo'])  # coluna nova desfeita
        c = sqlite3.connect(self.caminho)
        self.assertEqual(c.execute('SELECT modelo FROM ativos').fetchall(), [('Dell',)])
        c.close()


class AvisoAoUsuarioTests(unittest.TestCase):
    def test_aviso_nao_quebra_mesmo_sem_janela(self):
        import app
        with unittest.mock.patch('ctypes.windll', create=True) as windll:
            windll.user32.MessageBoxW.side_effect = OSError('sem tela')
            app.mostrar_aviso_ao_usuario('Acervo TI', 'texto')  # nao deve levantar excecao


class ModelosReaisTests(unittest.TestCase):
    def test_banco_novo_com_os_modelos_reais_tem_todas_as_tabelas(self):
        import models
        pasta = tempfile.mkdtemp()
        try:
            caminho = os.path.join(pasta, 'novo.db')
            resumo = preparar_banco(caminho, models.db.metadata, os.path.join(pasta, 'b'))
            self.assertEqual(resumo['acao'], 'criado')
            c = sqlite3.connect(caminho)
            tabelas = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            c.close()
            for esperada in ('notebooks', 'usuarios', 'historico', 'problemas', 'agendamentos',
                             'almox_produtos', 'almox_movimentacoes', 'sessoes_uso', 'configuracoes_sistema'):
                self.assertIn(esperada, tabelas)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()


class ColunaDataDevolucaoTests(unittest.TestCase):
    """Banco de uma versao antiga (sem data_devolucao) e atualizado sozinho, sem perder reservas."""

    def test_banco_antigo_ganha_a_coluna_e_mantem_as_reservas(self):
        import sqlite3
        import tempfile
        from banco_local import preparar_banco
        from models import db
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, 'antigo.db')
            preparar_banco(caminho, db.metadata, os.path.join(pasta, 'bk'))
            con = sqlite3.connect(caminho)
            con.execute('ALTER TABLE agendamentos DROP COLUMN data_devolucao')
            con.execute("INSERT INTO agendamentos (solicitante, data_uso, horario_retirada, horario_devolucao, status, data_criacao) "
                        "VALUES ('ANA', '2026-12-21', '08:00', '10:00', 'Agendado', 'x')")
            con.commit(); con.close()

            resumo = preparar_banco(caminho, db.metadata, os.path.join(pasta, 'bk'))

            self.assertIn('agendamentos.data_devolucao', resumo['colunas'])
            con = sqlite3.connect(caminho)
            try:
                linha = con.execute('SELECT solicitante, data_devolucao FROM agendamentos').fetchall()
            finally:
                con.close()
            self.assertEqual(linha, [('ANA', None)])


class IndicesDeDesempenhoTests(unittest.TestCase):
    def test_banco_existente_recebe_os_indices_com_backup_e_sem_perder_dados(self):
        import tempfile
        import banco_local
        from models import db
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, 'p.db')
        backups = os.path.join(pasta, 'backups')
        # banco "antigo": tabelas dos modelos sem os indices e sem a migracao aplicada
        c = sqlite3.connect(caminho)
        c.execute('CREATE TABLE historico (id INTEGER PRIMARY KEY, id_etiqueta TEXT, acao TEXT, usuario_movimentacao TEXT, responsavel TEXT, data TEXT, obs TEXT)')
        c.execute("INSERT INTO historico (id_etiqueta, acao, data) VALUES ('00001', 'Cadastro', '2026-01-01')")
        c.commit(); c.close()
        resumo = banco_local.preparar_banco(caminho, db.metadata, backups)
        self.assertEqual(resumo['acao'], 'atualizado')
        self.assertTrue(os.path.isfile(resumo['backup']))
        c = sqlite3.connect(caminho)
        nomes = {r[1] for r in c.execute("PRAGMA index_list(historico)")}
        self.assertIn('ix_historico_data', nomes)
        self.assertEqual(c.execute('SELECT COUNT(*) FROM historico').fetchone()[0], 1)
        c.close()
        # segunda vez: nada a fazer
        self.assertEqual(banco_local.preparar_banco(caminho, db.metadata, backups)['acao'], 'nada')

    def test_instalacao_nova_ja_nasce_com_os_indices(self):
        import tempfile
        import banco_local
        from models import db
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, 'n.db')
        banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'b'))
        c = sqlite3.connect(caminho)
        for nome, tabela, _ in banco_local.INDICES_DE_DESEMPENHO:
            self.assertIn(nome, {r[1] for r in c.execute(f'PRAGMA index_list({tabela})')}, nome)
        c.close()
