import unittest
from unittest import mock

import app
import auth


class EsqueciSenhaTests(unittest.TestCase):
    def setUp(self):
        auth._reset_tentativas.clear()
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.app.test_client()

    def tearDown(self):
        app.app.config['WTF_CSRF_ENABLED'] = True
        auth._reset_tentativas.clear()

    def test_tela_abre_sem_login_e_login_tem_link(self):
        self.assertEqual(self.client.get('/login/esqueci-senha').status_code, 200)
        html = self.client.get('/login').get_data(as_text=True)
        self.assertIn('Esqueci minha senha', html)
        self.assertIn('pw-eye', html)

    def test_resposta_neutra_e_envia_email_minusculo(self):
        with mock.patch.object(auth, 'request_password_reset') as envio:
            r = self.client.post('/login/esqueci-senha', data={'email': ' Fulano@Empresa.com '})
        envio.assert_called_once_with('fulano@empresa.com')
        self.assertIn('Se este e-mail estiver cadastrado', r.get_data(as_text=True))

    def test_email_inexistente_ou_erro_generico_tem_mesma_resposta(self):
        with mock.patch.object(auth, 'request_password_reset', side_effect=Exception('User not found')):
            r = self.client.post('/login/esqueci-senha', data={'email': 'nao@existe.com'})
        self.assertIn('Se este e-mail estiver cadastrado', r.get_data(as_text=True))

    def test_email_invalido_nao_chama_supabase(self):
        with mock.patch.object(auth, 'request_password_reset') as envio:
            r = self.client.post('/login/esqueci-senha', data={'email': 'sem-arroba'})
        envio.assert_not_called()
        self.assertIn('Informe o e-mail de acesso', r.get_data(as_text=True))

    def test_sem_internet_avisa(self):
        with mock.patch.object(auth, 'request_password_reset', side_effect=Exception('Connection refused')):
            r = self.client.post('/login/esqueci-senha', data={'email': 'a@b.com'})
        self.assertIn('Sem internet', r.get_data(as_text=True))

    def test_limite_do_supabase_avisa_para_aguardar(self):
        with mock.patch.object(auth, 'request_password_reset', side_effect=Exception('email rate limit exceeded')):
            r = self.client.post('/login/esqueci-senha', data={'email': 'a@b.com'})
        self.assertIn('Aguarde 1 minuto', r.get_data(as_text=True))

    def test_limite_local_bloqueia_apos_tres_pedidos(self):
        with mock.patch.object(auth, 'request_password_reset') as envio:
            for _ in range(3):
                self.client.post('/login/esqueci-senha', data={'email': 'a@b.com'})
            r = self.client.post('/login/esqueci-senha', data={'email': 'a@b.com'})
        self.assertEqual(envio.call_count, 3)
        self.assertIn('Muitos pedidos', r.get_data(as_text=True))

    def test_janela_do_limite_expira(self):
        for i in range(3):
            self.assertTrue(auth._reset_pode_pedir(agora=100.0 + i))
        self.assertFalse(auth._reset_pode_pedir(agora=200.0))
        self.assertTrue(auth._reset_pode_pedir(agora=100.0 + auth._RESET_JANELA_SEGUNDOS + 5))

    def test_supabase_login_nao_passa_endereco_de_retorno(self):
        import supabase_login
        cliente = mock.Mock()
        with mock.patch.object(supabase_login, 'get_supabase_client', return_value=cliente):
            supabase_login.request_password_reset('a@b.com')
        cliente.auth.reset_password_for_email.assert_called_once_with('a@b.com')


if __name__ == '__main__':
    unittest.main()
