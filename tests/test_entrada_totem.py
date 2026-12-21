"""Entrada sem senha ao fixar/soltar o Totem: bilhete de uso unico e vencimento."""
import unittest
from unittest import mock

import app
import entrada_totem
import navegador_totem


class BilheteTests(unittest.TestCase):
    def test_bilhete_vale_uma_vez_so(self):
        b = entrada_totem.emitir({'user_id': 3, 'username': 'adm', 'csrf_token': 'x', 'next_url': '/y'})
        dados = entrada_totem.consumir(b)
        self.assertEqual(dados, {'user_id': 3, 'username': 'adm'})
        self.assertIsNone(entrada_totem.consumir(b))

    def test_bilhete_vencido_ou_inventado_nao_entra(self):
        self.assertIsNone(entrada_totem.consumir('inventado'))
        self.assertIsNone(entrada_totem.consumir(None))
        b = entrada_totem.emitir({'user_id': 1})
        with mock.patch.object(entrada_totem.time, 'monotonic', return_value=10**9):
            self.assertIsNone(entrada_totem.consumir(b))


class RotaTests(unittest.TestCase):
    def setUp(self):
        app.app.config['TESTING'] = True
        self.cliente = app.app.test_client()

    def test_bilhete_abre_a_sessao_e_vai_ao_totem_sem_pedir_senha(self):
        b = entrada_totem.emitir({'user_id': 9, 'username': 'adm', 'perm_config': 1})
        r = self.cliente.get(f'/entrar_totem/{b}?destino=kiosk', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers['Location'].endswith('/kiosk'))
        with self.cliente.session_transaction() as s:
            self.assertEqual(s.get('user_id'), 9)

    def test_de_fora_da_maquina_nao_funciona_e_o_bilhete_nao_e_gasto(self):
        b = entrada_totem.emitir({'user_id': 9})
        r = self.cliente.get(f'/entrar_totem/{b}', environ_overrides={'REMOTE_ADDR': '10.0.0.5'})
        self.assertIn('/login', r.headers['Location'])
        with self.cliente.session_transaction() as s:
            self.assertIsNone(s.get('user_id'))

    def test_bilhete_invalido_cai_no_login_normal(self):
        r = self.cliente.get('/entrar_totem/errado?destino=kiosk', environ_overrides={'REMOTE_ADDR': '127.0.0.1'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        with self.cliente.session_transaction() as s:
            self.assertIsNone(s.get('user_id'))


class ChromeTests(unittest.TestCase):
    def test_endereco_com_bilhete_para_o_totem_e_para_o_painel(self):
        _, url = navegador_totem.montar_argumentos(True, local=True, bilhete='abc')
        self.assertTrue(url.endswith('/entrar_totem/abc?destino=kiosk'))
        _, url = navegador_totem.montar_argumentos(False, local=True, bilhete='abc')
        self.assertTrue(url.endswith('/entrar_totem/abc?destino=painel'))

    def test_sem_bilhete_nada_muda(self):
        _, url = navegador_totem.montar_argumentos(True, local=True)
        self.assertTrue(url.endswith('/kiosk'))


if __name__ == '__main__':
    unittest.main()
