import re
import sys
import types
import unittest
from unittest import mock

import versao


class VersaoTests(unittest.TestCase):
    def test_formato_do_git(self):
        numero, commit, data = versao.calcular_do_git()
        self.assertRegex(numero, r'^\d+\.\d+\.\d+$')
        self.assertRegex(data, r'^\d{2}/\d{2}/\d{4}$')

    def test_sem_git_usa_a_data(self):
        with mock.patch.object(versao, '_git', return_value=''):
            numero, commit, data = versao.calcular_do_git()
        self.assertRegex(numero, r'^1\.0\.\d{6}$')

    def test_numero_sobe_com_os_commits(self):
        with mock.patch.object(versao, '_git', side_effect=lambda *a: '412' if a[0] == 'rev-list' else 'abc1234'):
            self.assertEqual(versao.calcular_do_git()[0], '1.0.412')

    def test_build_gerado_nao_e_desenvolvimento(self):
        falso = types.SimpleNamespace(NUMERO='1.0.99', COMMIT='abc1234', DATA='01/01/2027')
        with mock.patch.dict(sys.modules, {'versao_gerada': falso}):
            info = versao.informacoes()
        self.assertFalse(info['desenvolvimento'])
        self.assertEqual(info['texto'], 'Versão 1.0.99 · 01/01/2027 · abc1234')

    def test_sem_build_marca_desenvolvimento(self):
        with mock.patch.dict(sys.modules, {'versao_gerada': None}):
            info = versao.informacoes()
        self.assertTrue(info['desenvolvimento'])
        self.assertIn('desenvolvimento', info['texto'])

    def test_build_e_instalador_estao_ligados(self):
        build = open('build_seguro.py', encoding='utf-8').read()
        iss = open('meu_instalador.iss', encoding='utf-8').read()
        self.assertIn('versao.iss', build)
        self.assertIn('versao_gerada.py', build)
        self.assertIn("'--hidden-import', 'versao_gerada'", build)
        self.assertIn('versao.py', build)
        self.assertIn('#include "blindado\\versao.iss"', iss)
        self.assertNotIn('#define VersaoApp "1.0.0"', iss)


if __name__ == '__main__':
    unittest.main()
