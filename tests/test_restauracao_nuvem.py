"""Restauracao da nuvem: so com banco vazio, com copia antes, sem erro quebrando a tela."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import auth
import restauracao_nuvem as rn
import restaurar_supabase

NUVEM = {t: [] for t in restaurar_supabase.RESTORE_TABLES}


def nuvem_com_dados():
    linhas = {t: [] for t in restaurar_supabase.RESTORE_TABLES}
    linhas['ativos'] = [dict(id='NB-001', numero_carrinho=1, tipo='NOTEBOOK', modelo='X', numero_serie='S', data_compra=None,
                             status='Disponível', localizacao=None, observacoes=None, data_cadastro='2026-01-01')]
    linhas['configuracoes_sistema'] = [dict(chave='totem_fixado', valor='1')]
    return linhas


class RestaurarAgoraTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = Path(self.pasta.name) / 'novo.db'
        self.backup = mock.patch.object(rn, 'create_restore_backup')
        self.backup_mock = self.backup.start()

    def tearDown(self):
        self.backup.stop()
        self.pasta.cleanup()

    def _quantos(self, tabela):
        con = sqlite3.connect(self.caminho)
        try:
            return con.execute(f'SELECT COUNT(*) FROM {tabela}').fetchone()[0]
        finally:
            con.close()

    def test_banco_vazio_recebe_os_dados_da_nuvem(self):
        with mock.patch.object(rn, 'get_cloud_rows', return_value=nuvem_com_dados()):
            resultado = rn.restaurar_agora(caminho=self.caminho)
        self.assertEqual(resultado['status'], 'restaurado')
        self.assertIn('1 equipamento(s)', resultado['mensagem'])
        self.assertEqual(self._quantos('notebooks'), 1)

    def test_banco_com_dados_nao_e_tocado(self):
        with mock.patch.object(rn, 'get_cloud_rows', return_value=nuvem_com_dados()):
            rn.restaurar_agora(caminho=self.caminho)
            baixar = mock.Mock(return_value=nuvem_com_dados())
            with mock.patch.object(rn, 'get_cloud_rows', baixar):
                segunda = rn.restaurar_agora(caminho=self.caminho)
        self.assertEqual(segunda['status'], 'banco_com_dados')
        baixar.assert_not_called()
        self.assertEqual(self._quantos('notebooks'), 1)

    def test_nuvem_vazia_nao_grava_nada(self):
        with mock.patch.object(rn, 'get_cloud_rows', return_value=dict(NUVEM)):
            resultado = rn.restaurar_agora(caminho=self.caminho)
        self.assertEqual(resultado['status'], 'nuvem_vazia')
        self.assertFalse(self.caminho.exists())

    def test_sem_internet_ou_login_vira_mensagem_e_nao_erro(self):
        with mock.patch.object(rn, 'get_cloud_rows', side_effect=RuntimeError('sem internet')):
            resultado = rn.restaurar_agora(caminho=self.caminho)
        self.assertEqual(resultado['status'], 'erro')
        self.assertIn('sem internet', resultado['mensagem'])

    def test_configuracao_local_existente_nao_impede_a_restauracao(self):
        con = sqlite3.connect(self.caminho)
        con.executescript(restaurar_supabase.LOCAL_SCHEMA)
        con.execute("INSERT INTO configuracoes_sistema (chave, valor) VALUES ('totem_fixado', '0')")
        con.commit(); con.close()
        with mock.patch.object(rn, 'get_cloud_rows', return_value=nuvem_com_dados()):
            resultado = rn.restaurar_agora(caminho=self.caminho)
        self.assertEqual(resultado['status'], 'restaurado')

    def test_avisa_uma_unica_vez(self):
        rn._estado['aviso'] = {'mensagem': 'ok', 'categoria': 'success'}
        self.assertEqual(rn.pegar_aviso()['mensagem'], 'ok')
        self.assertIsNone(rn.pegar_aviso())


class LigacoesTests(unittest.TestCase):
    def test_login_com_conta_da_central_dispara_a_restauracao(self):
        auth._login_falhas.clear()
        cliente = app.app.test_client()
        antes = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        resultado = {'user_id': 'u', 'email': 'a@b.com', 'access_token': 'a', 'refresh_token': 'r',
                     'profile': {'colegio_id': 'c', 'papel': 'admin_geral'}}
        try:
            with mock.patch('app.get_license_info', return_value=('VALID', 100, {})), \
                 mock.patch.object(auth, '_entrar_com_supabase', return_value=resultado), \
                 mock.patch.object(auth, 'SupabaseSessionStore'), \
                 mock.patch('restauracao_nuvem.iniciar_em_segundo_plano') as iniciar:
                cliente.post('/login', data={'username': 'a@b.com', 'password': 'x'})
            iniciar.assert_called_once()
        finally:
            app.app.config['WTF_CSRF_ENABLED'] = antes
            auth._login_falhas.clear()

    def test_botao_existe_e_a_rota_exige_token_e_login(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(raiz, 'templates', 'configuracoes.html'), encoding='utf-8') as arquivo:
            html = arquivo.read()
        self.assertIn("url_for('settings.restaurar_nuvem')", html)
        cliente = app.app.test_client()
        self.assertEqual(cliente.post('/configuracoes/restaurar_nuvem').status_code, 400)  # sem token de seguranca
        antes = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        try:
            resposta = cliente.post('/configuracoes/restaurar_nuvem')  # com token, mas sem login
        finally:
            app.app.config['WTF_CSRF_ENABLED'] = antes
        self.assertEqual(resposta.status_code, 302)
        self.assertIn('/login', resposta.headers['Location'])

    def test_rota_manual_mostra_a_mensagem_do_resultado(self):
        cliente = app.app.test_client()
        with cliente.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_config': 1})
        antes = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        try:
            with mock.patch('restauracao_nuvem.restaurar_agora', return_value={'status': 'banco_com_dados', 'mensagem': 'Já tem dados.'}):
                resposta = cliente.post('/configuracoes/restaurar_nuvem')
            self.assertEqual(resposta.status_code, 302)
            with cliente.session_transaction() as sessao:
                self.assertIn('Já tem dados.', [m for _, m in sessao.get('_flashes', [])])
        finally:
            app.app.config['WTF_CSRF_ENABLED'] = antes


if __name__ == '__main__':
    unittest.main()


class SobreBancoRecemInstaladoTests(unittest.TestCase):
    """Como na reinstalacao: o banco ja existe (criado pelo proprio sistema), mas esta vazio."""

    def test_restaura_em_cima_do_banco_criado_pelo_sistema(self):
        from banco_local import preparar_banco
        from models import db
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / 'patrimonio_ti.db'
            preparar_banco(str(caminho), db.metadata, os.path.join(pasta, 'bk'))
            linhas = nuvem_com_dados()
            linhas['usuarios'] = [dict(source_id='1', username='admin@x.com', password='hash', perm_movimentacao=1, perm_cadastro=1,
                                       perm_config=1, perm_kiosk=1, perm_chamados=1, perm_ajuda=1, perm_almoxarifado=1, last_login=None)]
            linhas['agendamentos'] = [dict(source_id='7', solicitante='ANA', data_uso='2026-12-21', periodo='Matutino', quantidade=1,
                                           finalidade='SALA', itens_reservados='NB-001', horario_retirada='08:00',
                                           horario_devolucao='10:00', data_devolucao='2026-12-23', status='Agendado',
                                           data_criacao='x', registrado_por='a', codigo_reserva='AG000007')]
            with mock.patch.object(rn, 'get_cloud_rows', return_value=linhas), mock.patch.object(rn, 'create_restore_backup'):
                resultado = rn.restaurar_agora(caminho=caminho)
            self.assertEqual(resultado['status'], 'restaurado', resultado)
            con = sqlite3.connect(caminho)
            try:
                reserva = con.execute('SELECT codigo_reserva, data_devolucao FROM agendamentos').fetchall()
                usuarios = con.execute('SELECT username FROM usuarios').fetchall()
            finally:
                con.close()
            self.assertEqual(reserva, [('AG000007', '2026-12-23')])
            self.assertEqual(usuarios, [('admin@x.com',)])
