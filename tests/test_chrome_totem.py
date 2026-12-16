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


if __name__ == '__main__':
    unittest.main()
