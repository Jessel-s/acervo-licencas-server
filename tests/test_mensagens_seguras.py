import unittest

from mensagens import mensagem_segura


class MensagensSegurasTest(unittest.TestCase):
    def test_texto_digitado_nao_vira_html(self):
        saida = mensagem_segura('Produto <script>alert(1)</script> <img src=x onerror=alert(1)>')
        self.assertNotIn('<script', saida)
        self.assertNotIn('<img', saida)
        self.assertIn('&lt;script&gt;', saida)

    def test_negrito_e_quebra_de_linha_continuam(self):
        saida = mensagem_segura('Saída de <b>2 equipamento(s)</b> para <b>Ana</b><br>Itens: NB1')
        self.assertEqual(saida, 'Saída de <b>2 equipamento(s)</b> para <b>Ana</b><br>Itens: NB1')

    def test_nome_com_marca_dentro_do_negrito_fica_inofensivo(self):
        saida = mensagem_segura('Recebido <b>1x <script>x</script></b>')
        self.assertNotIn('<script', saida)
        self.assertIn('<b>', saida)

    def test_estilo_simples_passa_e_estilo_perigoso_nao(self):
        ok = mensagem_segura('<div style="border: 2px solid #2bb5c4; padding: 10px;">oi</div>')
        self.assertIn('<div style="border: 2px solid #2bb5c4; padding: 10px;">', ok)
        ruim = mensagem_segura('<div style="background:url(javascript:alert(1))">oi</div>')
        self.assertNotIn('<div', ruim)

    def test_atributo_de_evento_nao_passa(self):
        saida = mensagem_segura('<b onclick="alert(1)">x</b>')
        self.assertNotIn('<b onclick', saida)

    def test_aspas_e_vazio(self):
        self.assertEqual(mensagem_segura(None), '')
        self.assertIn('&quot;', mensagem_segura('a "b"'))


if __name__ == '__main__':
    unittest.main()
