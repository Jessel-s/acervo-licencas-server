"""Encerrar o sistema pelo menu: so administrador, com token de seguranca, e sem derrubar os testes."""
import re
import unittest
from unittest import mock

import app


class EncerrarSistemaTests(unittest.TestCase):
    def setUp(self):
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.cliente = app.app.test_client()

    def tearDown(self):
        app.app.config['WTF_CSRF_ENABLED'] = self.csrf_anterior

    def _entrar(self, administrador):
        with self.cliente.session_transaction() as sessao:
            sessao['user_id'] = 1
            sessao['username'] = 'teste'
            sessao['supabase_auth'] = True  # conta da Central: nao consulta a lista de usuarios locais
            sessao['perm_config'] = 1 if administrador else 0
            sessao['perm_ajuda'] = 1

    def _post(self):
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})), \
             mock.patch('threading.Thread') as processo:
            resposta = self.cliente.post('/desligar_sistema')
        return resposta, processo

    def test_sem_login_nao_encerra(self):
        resposta, processo = self._post()
        self.assertEqual(resposta.status_code, 302)
        processo.assert_not_called()

    def test_quem_nao_e_administrador_nao_encerra(self):
        self._entrar(administrador=False)
        resposta, processo = self._post()
        self.assertNotEqual(resposta.status_code, 200)
        processo.assert_not_called()

    def test_administrador_encerra_e_ve_mensagem_clara(self):
        self._entrar(administrador=True)
        resposta, processo = self._post()
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('Sistema encerrado', resposta.get_data(as_text=True))
        processo.assert_called_once()  # o encerramento real roda numa thread (aqui simulada)

    def test_exige_token_de_seguranca(self):
        app.app.config['WTF_CSRF_ENABLED'] = True
        self._entrar(administrador=True)
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})), \
             mock.patch('threading.Thread') as processo:
            resposta = self.cliente.post('/desligar_sistema')
        self.assertEqual(resposta.status_code, 400)
        processo.assert_not_called()

    def test_menu_do_administrador_tem_o_item_encerrar_sistema(self):
        self._entrar(administrador=True)
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})):
            pagina = self.cliente.get('/').get_data(as_text=True)
        self.assertIn('confirmarDesligamento()', pagina)
        self.assertIn('Encerrar sistema', pagina)

    def test_menu_de_quem_nao_e_administrador_nao_tem_o_item(self):
        self._entrar(administrador=False)
        with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})):
            pagina = self.cliente.get('/', follow_redirects=True).get_data(as_text=True)
        self.assertNotIn('confirmarDesligamento()', pagina)

    def test_javascript_envia_o_token_da_tag_meta(self):
        with open('static/script.js', encoding='utf-8') as arquivo:
            codigo = arquivo.read()
        funcao = codigo[codigo.index('window.confirmarDesligamento'):codigo.index('GLOBAL LOADER CONTROLS')]
        self.assertTrue(re.search(r'meta\[name="csrf-token"\]', funcao))
        self.assertNotIn("input[name=\"csrf_token\"]')", funcao.split('const meta')[0])


if __name__ == '__main__':
    unittest.main()
