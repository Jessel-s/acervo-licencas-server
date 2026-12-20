"""Abrir o atalho com o sistema ja rodando deve trazer a tela de volta (e nao sair em silencio)."""
import inspect
import unittest
from unittest import mock

import app


class AbrirNavegadorDoSistemaTests(unittest.TestCase):
    def test_totem_fixado_abre_o_chrome_em_modo_totem(self):
        with mock.patch.object(app, 'totem_esta_fixado', return_value=True), \
             mock.patch('platform.system', return_value='Windows'), \
             mock.patch.object(app, 'abrir_chrome', return_value=True) as abrir:
            app.abrir_navegador_do_sistema('cert.pem')
        abrir.assert_called_once()
        self.assertTrue(abrir.call_args[0][0])
        self.assertEqual(abrir.call_args[0][1], 'cert.pem')

    def test_totem_solto_abre_o_painel_normal(self):
        with mock.patch.object(app, 'totem_esta_fixado', return_value=False), \
             mock.patch('platform.system', return_value='Windows'), \
             mock.patch.object(app, 'abrir_chrome', return_value=True) as abrir:
            app.abrir_navegador_do_sistema('cert.pem')
        self.assertFalse(abrir.call_args[0][0])

    def test_sem_chrome_usa_o_navegador_padrao(self):
        with mock.patch.object(app, 'totem_esta_fixado', return_value=False), \
             mock.patch('platform.system', return_value='Windows'), \
             mock.patch.object(app, 'servidor_local_ativo', return_value=False), \
             mock.patch.object(app, 'abrir_chrome', return_value=False), \
             mock.patch('webbrowser.open') as padrao:
            app.abrir_navegador_do_sistema('cert.pem')
        padrao.assert_called_once_with('https://127.0.0.1:8080/')

    def test_sem_chrome_com_servidor_local_usa_o_endereco_local(self):
        with mock.patch.object(app, 'totem_esta_fixado', return_value=True), \
             mock.patch('platform.system', return_value='Windows'), \
             mock.patch.object(app, 'servidor_local_ativo', return_value=True), \
             mock.patch.object(app, 'abrir_chrome', return_value=False), \
             mock.patch('webbrowser.open') as padrao:
            app.abrir_navegador_do_sistema('cert.pem')
        padrao.assert_called_once_with('http://127.0.0.1:8081/kiosk')

    def test_falha_na_leitura_da_configuracao_abre_o_modo_normal(self):
        with mock.patch.object(app.db.session, 'get', side_effect=RuntimeError('banco indisponivel')):
            self.assertFalse(app.totem_esta_fixado())

    def test_segunda_abertura_traz_a_tela_de_volta_em_vez_de_sair_em_silencio(self):
        codigo = inspect.getsource(app)
        trecho = codigo[codigo.index('GetLastError() == 183'):]
        trecho = trecho[:trecho.index('sys.exit(0)')]
        self.assertIn('abrir_navegador_do_sistema(', trecho)


if __name__ == '__main__':
    unittest.main()
