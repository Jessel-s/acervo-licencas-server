"""Depois de entrar, volta para a tela que a pessoa tentou abrir (ex.: o totem), nao sempre ao painel."""
import os
import unittest
from unittest import mock

import app
import auth

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resultado(papel='admin_geral', colegio='cliente-a'):
    return {'user_id': 'uid-1', 'email': 'admin@cliente.com', 'access_token': 'a', 'refresh_token': 'r',
            'profile': {'colegio_id': colegio, 'papel': papel}}


class DestinoAposLoginTests(unittest.TestCase):
    def _destino(self, next_url, host='127.0.0.1:8081'):
        with app.app.test_request_context('/login', base_url=f'http://{host}'):
            return auth._destino_apos_login(next_url)

    def test_aceita_telas_do_proprio_sistema(self):
        self.assertEqual(self._destino('http://127.0.0.1:8081/kiosk'), '/kiosk')
        self.assertEqual(self._destino('/inventario?x=1'), '/inventario?x=1')

    def test_recusa_outro_site_e_enderecos_estranhos(self):
        for ruim in ('https://site-malicioso.com/kiosk', '//site-malicioso.com', '/\\site-malicioso.com',
                     'javascript:alert(1)', '', None):
            with self.subTest(destino=ruim):
                self.assertIsNone(self._destino(ruim))

    def test_nao_volta_para_o_proprio_login(self):
        for tela in ('/login', '/logout', '/login/esqueci-senha'):
            with self.subTest(tela=tela):
                self.assertIsNone(self._destino(f'http://127.0.0.1:8081{tela}'))


class LoginVoltaParaOTotemTests(unittest.TestCase):
    def setUp(self):
        auth._login_falhas.clear()
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.cliente = app.app.test_client()
        self.colegio_anterior = os.environ.get('COLEGIO_ID')
        os.environ['COLEGIO_ID'] = 'cliente-a'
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

    def _entrar_pelo_totem(self, modulos, destino='/kiosk'):
        with mock.patch('app.get_license_info', return_value=('VALID', 100, modulos)), \
             mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado()):
            primeira = self.cliente.get(destino, base_url='http://127.0.0.1:8081')
            self.assertEqual(primeira.status_code, 302)
            self.assertIn('/login', primeira.headers['Location'])
            return self.cliente.post('/login', data={'username': 'admin@cliente.com', 'password': 'segredo123'},
                                     base_url='http://127.0.0.1:8081')

    def test_administrador_do_supabase_cai_no_totem_e_nao_no_painel(self):
        resposta = self._entrar_pelo_totem({'kiosk': True})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers['Location'].endswith('/kiosk'), resposta.headers['Location'])

    def test_sem_modulo_do_totem_vai_ao_painel(self):
        resposta = self._entrar_pelo_totem({'kiosk': False})
        self.assertTrue(resposta.headers['Location'].endswith('/'), resposta.headers['Location'])
        self.assertFalse(resposta.headers['Location'].endswith('/kiosk'))

    def test_login_direto_continua_indo_ao_painel(self):
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})), \
             mock.patch.object(auth, 'sign_in_with_supabase', return_value=_resultado()):
            resposta = self.cliente.post('/login', data={'username': 'admin@cliente.com', 'password': 'segredo123'})
        self.assertTrue(resposta.headers['Location'].endswith('/'))
        self.assertFalse(resposta.headers['Location'].endswith('/kiosk'))


class LoginNoTotemTamanhoTests(unittest.TestCase):
    def test_login_compensa_a_escala_do_chrome_do_totem_so_em_tela_cheia(self):
        with open(os.path.join(RAIZ, 'templates', 'login.html'), encoding='utf-8') as arquivo:
            html = arquivo.read()
        self.assertIn("(display-mode: fullscreen)", html)
        self.assertIn("escala < 1", html)
        self.assertIn("style.zoom", html)


if __name__ == '__main__':
    unittest.main()
