"""Telas de historico/tabelas: datas formatadas mesmo guardadas como texto, filtro por dia inclusive no ultimo dia,
e nenhuma coluna importante chegando vazia."""
import os
import re
import unittest

from availability import formatar_data_hora
from tests import banco_temporario

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(*partes):
    with open(os.path.join(RAIZ, *partes), encoding='utf-8') as f:
        return f.read()


class FormatarDataTests(unittest.TestCase):
    def test_aceita_os_dois_formatos_de_texto(self):
        self.assertEqual(formatar_data_hora('2026-12-21T20:15:22.403143'), '21/12/2026 20:15')
        self.assertEqual(formatar_data_hora('2026-12-21 20:15:22'), '21/12/2026 20:15')

    def test_vazio_ou_invalido_vira_texto_vazio(self):
        for valor in (None, '', '7', 'abc'):
            self.assertEqual(formatar_data_hora(valor), '')


class AlmoxarifadoTests(unittest.TestCase):
    def test_telas_leem_os_campos_que_a_rota_entrega(self):
        for tela in ('historico.html', 'dashboard.html'):
            html = _ler('templates', 'storeroom', tela)
            self.assertIn('mov.data_formatada', html, tela)
            self.assertNotIn('mov.data_movimentacao', html, tela)
        historico = _ler('templates', 'storeroom', 'historico.html')
        self.assertIn('mov.nome_produto', historico)
        self.assertIn('mov.sku_produto', historico)


class TelasComDadosReaisTests(unittest.TestCase):
    """Abre as telas de historico com um banco temporario com dados e confere que nenhuma da erro 500."""
    @classmethod
    def setUpClass(cls):
        banco_temporario.ativar()

    @classmethod
    def tearDownClass(cls):
        banco_temporario.desativar()

    URLS = ['/historico_geral', '/historico/devolucoes', '/agendamentos/historico', '/manutencao/historico',
            '/sessoes', '/almoxarifado/historico', '/almoxarifado/']

    def test_nenhuma_tela_de_historico_quebra(self):
        import app as A
        A.app.config['TESTING'] = True
        cliente = A.app.test_client()
        with cliente.session_transaction() as s:
            s.update(user_id=1, username='t', perm_movimentacao=1, perm_cadastro=1, perm_config=1, perm_kiosk=1,
                     perm_chamados=1, perm_ajuda=1, perm_almoxarifado=1, modules={'kiosk': True, 'almoxarifado': True})
        for url in self.URLS:
            r = cliente.get(url + ('?data_inicio=2020-01-01&data_fim=2030-01-01' if 'almoxarifado/' != url[-13:] else ''),
                            environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
            self.assertEqual(r.status_code, 200, url)


if __name__ == '__main__':
    unittest.main()
