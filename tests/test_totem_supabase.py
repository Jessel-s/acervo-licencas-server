"""Desbloqueio e saida do totem com contas do Supabase (criadas pela Central).

Contas da Central existem so no Supabase, nao na lista de usuarios locais. Antes, as telas do
totem so conferiam a lista local e o administrador de um cliente novo nao conseguia sair do totem.
"""
import os
import unittest
from unittest import mock

import app
import auth


def _resultado(papel='admin_geral', colegio='cliente-a', email='admin@cliente.com'):
    return {
        'user_id': 'uid-1', 'email': email,
        'access_token': 'acesso', 'refresh_token': 'renovacao',
        'profile': {'colegio_id': colegio, 'papel': papel},
    }


class TotemComContaDoSupabaseTests(unittest.TestCase):
    def setUp(self):
        auth._login_falhas.clear()
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.cliente = app.app.test_client()
        self.colegio_anterior = os.environ.get('COLEGIO_ID')
        os.environ['COLEGIO_ID'] = 'cliente-a'
        # Sem gravar tokens em disco durante os testes.
        self._store = mock.patch.object(auth, 'SupabaseSessionStore')
        self._store.start()

    def tearDown(self):
        self._store.stop()
        auth._login_falhas.clear()
        app.app.config['WTF_CSRF_ENABLED'] = self.csrf_anterior
        if self.colegio_anterior is None:
            os.environ.pop('COLEGIO_ID', None)
        else:
            os.environ['COLEGIO_ID'] = self.colegio_anterior

    def _post(self, rota, usuario='admin@cliente.com', senha='segredo123'):
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})):
            return self.cliente.post(rota, json={'username': usuario, 'password': senha}).get_json()

    def test_administrador_do_supabase_sai_do_totem(self):
        with mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado('admin_geral')):
            corpo = self._post('/api/kiosk_exit')
        self.assertTrue(corpo['success'])
        with self.cliente.session_transaction() as sessao:
            self.assertTrue(sessao['perm_config'])
            self.assertEqual(sessao['colegio_id'], 'cliente-a')

    def test_conta_sem_ser_administrador_nao_sai_do_totem(self):
        with mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado('professor')):
            corpo = self._post('/api/kiosk_exit')
        self.assertFalse(corpo['success'])
        self.assertIn('Administradores', corpo['msg'])
        with self.cliente.session_transaction() as sessao:
            self.assertNotIn('user_id', sessao)

    def test_conta_de_outro_cliente_e_recusada_na_saida_e_no_desbloqueio(self):
        for rota in ('/api/kiosk_exit', '/api/kiosk_unlock'):
            with self.subTest(rota=rota), \
                 mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado(colegio='cliente-b')):
                corpo = self._post(rota)
            self.assertFalse(corpo['success'])
            self.assertIn('outro cliente', corpo['msg'])

    def test_desbloqueio_aceita_conta_valida_do_supabase(self):
        with mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado('gestor_colegio')):
            corpo = self._post('/api/kiosk_unlock')
        self.assertTrue(corpo['success'])

    def test_senha_errada_no_supabase_continua_recusada(self):
        with mock.patch.object(auth, 'sign_in_with_supabase', side_effect=Exception('Invalid login credentials')):
            for rota in ('/api/kiosk_exit', '/api/kiosk_unlock'):
                with self.subTest(rota=rota):
                    self.assertFalse(self._post(rota, 'ninguem@x.com', 'errada')['success'])

    def test_supabase_indisponivel_cai_para_usuario_local(self):
        usuario = mock.Mock(id=7, username='local', perm_config=1, perm_movimentacao=1, perm_cadastro=1,
                            perm_kiosk=1, perm_chamados=1, perm_ajuda=1, perm_almoxarifado=1)
        with mock.patch.object(auth, 'sign_in_with_supabase', side_effect=Exception('sem internet')), \
             mock.patch.object(auth, 'Usuario') as classe_usuario, \
             mock.patch.object(auth, 'db'), \
             mock.patch.object(auth, 'check_password_hash', return_value=True):
            classe_usuario.query.filter_by.return_value.first.return_value = usuario
            corpo = self._post('/api/kiosk_exit', 'local', 'senha-local')
        self.assertTrue(corpo['success'])

    def test_login_normal_continua_funcionando_pelo_mesmo_caminho(self):
        with mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado('admin_geral')), \
             mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})):
            resposta = self.cliente.post('/login', data={'username': 'admin@cliente.com', 'password': 'segredo123'})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers['Location'].endswith('/'))


if __name__ == '__main__':
    unittest.main()
