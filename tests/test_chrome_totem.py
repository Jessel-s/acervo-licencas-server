import unittest
from unittest import mock

import app


class FecharChromeDoTotemTests(unittest.TestCase):
    def test_filtra_pela_pasta_do_totem_e_nao_usa_taskkill(self):
        with mock.patch('subprocess.run') as executar:
            app.fechar_chrome_do_totem(r'C:\ChromeTotem')
        argumentos = executar.call_args[0][0]
        self.assertEqual(argumentos[0], 'powershell')
        self.assertNotIn('taskkill', ' '.join(argumentos).lower())
        self.assertIn('*ChromeTotem*', argumentos[-1])

    def test_falha_ao_fechar_nao_derruba_o_sistema(self):
        with mock.patch('subprocess.run', side_effect=OSError('sem powershell')):
            app.fechar_chrome_do_totem(r'C:\ChromeTotem')  # nao deve levantar excecao



class ImpressaoDigitalDoCertificadoTests(unittest.TestCase):
    def test_formato_aceito_pelo_chrome_e_arquivo_inexistente(self):
        import base64
        import datetime
        import os
        import tempfile
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'teste')])
        agora = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(agora)
                .not_valid_after(agora + datetime.timedelta(days=1)).sign(chave, hashes.SHA256()))
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, 'cert.pem')
        with open(caminho, 'wb') as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        try:
            hash_a = app.impressao_digital_do_certificado(caminho)
            self.assertEqual(len(base64.b64decode(hash_a)), 32)  # SHA-256
            self.assertEqual(hash_a, app.impressao_digital_do_certificado(caminho))  # estavel
        finally:
            os.remove(caminho)
            os.rmdir(pasta)
        self.assertIsNone(app.impressao_digital_do_certificado(os.path.join(pasta, 'nao_existe.pem')))


class ArgumentosDoChromeTests(unittest.TestCase):
    """Os dois caminhos (inicializacao e botao Fixar Totem) usam os mesmos argumentos."""

    def _certificado(self):
        import datetime, os, tempfile
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'teste')])
        agora = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(agora)
                .not_valid_after(agora + datetime.timedelta(days=1)).sign(chave, hashes.SHA256()))
        pasta = tempfile.mkdtemp()
        caminho = os.path.join(pasta, 'cert.pem')
        with open(caminho, 'wb') as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        self.addCleanup(lambda: (os.remove(caminho), os.rmdir(pasta)))
        return caminho

    def test_totem_e_modo_normal_confiam_no_certificado_local(self):
        import navegador_totem
        caminho = self._certificado()
        for kiosk in (True, False):
            with self.subTest(kiosk=kiosk):
                argumentos, _ = navegador_totem.montar_argumentos(kiosk, caminho)
                self.assertTrue(any(a.startswith('--ignore-certificate-errors-spki-list=') for a in argumentos))
                self.assertIn(r'--user-data-dir=C:\ChromeTotem', argumentos)

    def test_kiosk_abre_a_tela_do_totem_em_tela_cheia(self):
        import navegador_totem
        argumentos, url = navegador_totem.montar_argumentos(True, escala='0.75')
        self.assertEqual(url, 'https://127.0.0.1:8080/kiosk')
        self.assertIn('--kiosk', argumentos)
        self.assertIn('--force-device-scale-factor=0.75', argumentos)

    def test_modo_normal_nao_usa_tela_cheia(self):
        import navegador_totem
        argumentos, url = navegador_totem.montar_argumentos(False)
        self.assertEqual(url, 'https://127.0.0.1:8080/')
        self.assertNotIn('--kiosk', argumentos)

    def test_abrir_chrome_fecha_so_o_chrome_do_totem(self):
        import navegador_totem
        with mock.patch.object(navegador_totem, 'localizar_chrome', return_value='chrome.exe'), \
             mock.patch.object(navegador_totem, 'servidor_local_ativo', return_value=True), \
             mock.patch.object(navegador_totem, 'fechar_chrome_do_totem') as fechar, \
             mock.patch.object(navegador_totem.time, 'sleep'), \
             mock.patch('subprocess.Popen') as abrir, \
             mock.patch('subprocess.run') as executar:
            self.assertTrue(navegador_totem.abrir_chrome(True))
        fechar.assert_called_once()
        executar.assert_not_called()  # nenhum taskkill generico
        self.assertEqual(abrir.call_args[0][0][0], 'chrome.exe')

    def test_sem_chrome_instalado_devolve_falso(self):
        import navegador_totem
        with mock.patch.object(navegador_totem, 'localizar_chrome', return_value=None):
            self.assertFalse(navegador_totem.abrir_chrome(True))

    def test_botao_fixar_totem_nao_usa_taskkill(self):
        import inspect
        import settings
        self.assertNotIn('taskkill', inspect.getsource(settings.fixar_totem).lower())


if __name__ == '__main__':
    unittest.main()
