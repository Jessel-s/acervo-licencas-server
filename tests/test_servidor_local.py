"""Porta HTTP so deste computador (127.0.0.1:8081): o Chrome do sistema nao precisa de certificado."""
import socket
import unittest
import urllib.request
from unittest import mock

import app
import navegador_totem


def _porta_livre():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class EnderecoLocalTests(unittest.TestCase):
    def test_endereco_local_e_http_somente_em_127_0_0_1(self):
        self.assertEqual(navegador_totem.URL_LOCAL, 'http://127.0.0.1:8081')
        self.assertEqual(navegador_totem.endereco_do_sistema(True, True), 'http://127.0.0.1:8081/kiosk')
        self.assertEqual(navegador_totem.endereco_do_sistema(False, True), 'http://127.0.0.1:8081/')

    def test_sem_servidor_local_o_endereco_e_o_https_de_antes(self):
        self.assertEqual(navegador_totem.endereco_do_sistema(True, False), 'https://127.0.0.1:8080/kiosk')

    def test_chrome_local_nao_recebe_a_flag_de_certificado(self):
        for kiosk in (True, False):
            with self.subTest(kiosk=kiosk):
                argumentos, url = navegador_totem.montar_argumentos(kiosk, 'qualquer.pem', local=True)
                self.assertTrue(url.startswith('http://127.0.0.1:8081'))
                self.assertFalse(any('ignore-certificate-errors' in a for a in argumentos))
                self.assertIn(r'--user-data-dir=C:\ChromeTotem', argumentos)

    def test_abrir_chrome_usa_o_endereco_local_quando_o_servidor_esta_ativo(self):
        with mock.patch.object(navegador_totem, 'localizar_chrome', return_value='chrome.exe'), \
             mock.patch.object(navegador_totem, 'fechar_chrome_do_totem'), \
             mock.patch.object(navegador_totem.time, 'sleep'), \
             mock.patch.object(navegador_totem, 'servidor_local_ativo', return_value=True), \
             mock.patch('subprocess.Popen') as abrir:
            navegador_totem.abrir_chrome(True, 'cert.pem')
        argumentos = abrir.call_args[0][0]
        self.assertEqual(argumentos[-1], 'http://127.0.0.1:8081/kiosk')

    def test_abrir_chrome_volta_ao_https_com_certificado_se_a_porta_local_estiver_ocupada(self):
        with mock.patch.object(navegador_totem, 'localizar_chrome', return_value='chrome.exe'), \
             mock.patch.object(navegador_totem, 'fechar_chrome_do_totem'), \
             mock.patch.object(navegador_totem.time, 'sleep'), \
             mock.patch.object(navegador_totem, 'servidor_local_ativo', return_value=False), \
             mock.patch.object(navegador_totem, 'impressao_digital_do_certificado', return_value='HASH'), \
             mock.patch('subprocess.Popen') as abrir:
            navegador_totem.abrir_chrome(True, 'cert.pem')
        argumentos = abrir.call_args[0][0]
        self.assertEqual(argumentos[-1], 'https://127.0.0.1:8080/kiosk')
        self.assertIn('--ignore-certificate-errors-spki-list=HASH', argumentos)


class ServidorLocalAtivoTests(unittest.TestCase):
    def test_detecta_porta_aberta_e_fechada(self):
        with socket.socket() as servidor:
            servidor.bind(('127.0.0.1', 0))
            servidor.listen(1)
            self.assertTrue(navegador_totem.servidor_local_ativo(servidor.getsockname()[1]))
        self.assertFalse(navegador_totem.servidor_local_ativo(_porta_livre()))


class IniciarServidorLocalTests(unittest.TestCase):
    def test_sobe_somente_em_127_0_0_1_e_atende_o_sistema(self):
        porta = _porta_livre()
        with mock.patch.object(app, 'PORTA_LOCAL', porta):
            servidor = app.iniciar_servidor_local()
        self.assertIsNotNone(servidor)
        try:
            self.assertEqual(servidor.server_address[0], '127.0.0.1')  # nunca 0.0.0.0: a rede nao alcanca
            with mock.patch('app.get_license_info', return_value=('VALID', 100, {'kiosk': True})):
                with urllib.request.urlopen(f'http://127.0.0.1:{porta}/login', timeout=10) as resposta:
                    self.assertEqual(resposta.status, 200)
        finally:
            servidor.shutdown()
            servidor.server_close()

    def test_porta_ocupada_nao_derruba_o_sistema(self):
        with socket.socket() as ocupante:
            ocupante.bind(('127.0.0.1', 0))
            ocupante.listen(1)
            with mock.patch.object(app, 'PORTA_LOCAL', ocupante.getsockname()[1]):
                self.assertIsNone(app.iniciar_servidor_local())


if __name__ == '__main__':
    unittest.main()
