"""Senhas nao podem ficar gravadas no navegador do totem nem ser preenchidas sozinhas."""
import glob
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import navegador_totem

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CamposDeSenhaTests(unittest.TestCase):
    def test_todo_campo_de_senha_impede_o_preenchimento_automatico(self):
        encontrados = 0
        for caminho in glob.glob(os.path.join(RAIZ, 'templates', '*.html')):
            with open(caminho, encoding='utf-8') as arquivo:
                html = arquivo.read()
            for campo in re.findall(r'<input[^>]*type="password"[^>]*>', html):
                encontrados += 1
                with self.subTest(arquivo=os.path.basename(caminho), campo=campo[:60]):
                    self.assertRegex(campo, r'autocomplete="(new-password|off)"')
        self.assertGreaterEqual(encontrados, 4)  # login, bloqueio do totem, criar e editar usuario

    def test_login_nao_deixa_o_navegador_oferecer_usuario_salvo(self):
        with open(os.path.join(RAIZ, 'templates', 'login.html'), encoding='utf-8') as arquivo:
            html = arquivo.read()
        self.assertIn('<form method="POST" autocomplete="off">', html)
        self.assertRegex(html, r'id="username"[^>]*autocomplete="off"')


class PerfilDoChromeDoTotemTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.pasta, ignore_errors=True))
        self.preferencias = os.path.join(self.pasta, 'Default', 'Preferences')

    def _ler(self):
        with open(self.preferencias, encoding='utf-8') as arquivo:
            return json.load(arquivo)

    def test_cria_o_arquivo_quando_o_perfil_e_novo(self):
        self.assertTrue(navegador_totem.desativar_gerenciador_de_senhas(self.pasta))
        dados = self._ler()
        self.assertFalse(dados['credentials_enable_service'])
        self.assertFalse(dados['profile']['password_manager_enabled'])
        self.assertFalse(dados['autofill']['profile_enabled'])
        self.assertFalse(dados['autofill']['credit_card_enabled'])

    def test_mantem_as_outras_configuracoes_do_perfil(self):
        os.makedirs(os.path.dirname(self.preferencias))
        with open(self.preferencias, 'w', encoding='utf-8') as arquivo:
            json.dump({'profile': {'name': 'Totem', 'password_manager_enabled': True}, 'zoom': {'x': 1}}, arquivo)
        navegador_totem.desativar_gerenciador_de_senhas(self.pasta)
        dados = self._ler()
        self.assertEqual(dados['profile']['name'], 'Totem')
        self.assertEqual(dados['zoom'], {'x': 1})
        self.assertFalse(dados['profile']['password_manager_enabled'])

    def test_arquivo_ilegivel_nao_e_sobrescrito(self):
        os.makedirs(os.path.dirname(self.preferencias))
        with open(self.preferencias, 'w', encoding='utf-8') as arquivo:
            arquivo.write('{ isto nao e json')
        mensagens = []
        self.assertFalse(navegador_totem.desativar_gerenciador_de_senhas(self.pasta, mensagens.append))
        with open(self.preferencias, encoding='utf-8') as arquivo:
            self.assertEqual(arquivo.read(), '{ isto nao e json')
        self.assertTrue(mensagens)

    def test_abrir_chrome_desliga_o_gerenciador_antes_de_abrir(self):
        ordem = []
        with mock.patch.object(navegador_totem, 'localizar_chrome', return_value='chrome.exe'), \
             mock.patch.object(navegador_totem, 'fechar_chrome_do_totem', side_effect=lambda *a, **k: ordem.append('fecha')), \
             mock.patch.object(navegador_totem, 'desativar_gerenciador_de_senhas', side_effect=lambda *a, **k: ordem.append('senhas')), \
             mock.patch.object(navegador_totem.time, 'sleep'), \
             mock.patch.object(navegador_totem, 'servidor_local_ativo', return_value=True), \
             mock.patch('subprocess.Popen', side_effect=lambda *a, **k: ordem.append('abre')):
            navegador_totem.abrir_chrome(True)
        self.assertEqual(ordem, ['fecha', 'senhas', 'abre'])


if __name__ == '__main__':
    unittest.main()
