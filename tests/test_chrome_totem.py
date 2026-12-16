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


if __name__ == '__main__':
    unittest.main()
