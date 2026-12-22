"""Almoxarifado Fase 1: cadastro completo, enderecos, etiquetas, leitura por codigo e movimentacao com motivo."""
import os
import subprocess
import sys
import unittest

import codigo_barras
from storeroom import montar_codigo_endereco

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CodigoDeBarrasTests(unittest.TestCase):
    def test_digito_verificador_do_exemplo_conhecido(self):
        # Exemplo classico "PJJ123C": com inicio A o digito e 54; com inicio B (o nosso, 104) a soma sobe 1 -> 55
        self.assertEqual(codigo_barras.valores('PJJ123C')[-2], 55)

    def test_cada_simbolo_soma_onze_modulos_e_a_parada_treze(self):
        for texto in ('ABC-123', 'A-03-02-B', '7891000100103'):
            larguras = [int(n) for v in codigo_barras.valores(texto)[:-1] for n in codigo_barras.PADROES[v]]
            self.assertEqual(sum(larguras), 11 * len(codigo_barras.valores(texto)[:-1]))
        self.assertEqual(sum(int(n) for n in codigo_barras.PADROES[codigo_barras.PARADA]), 13)

    def test_texto_invalido_e_recusado(self):
        for texto in ('', 'AÇÃO'):
            with self.assertRaises(ValueError):
                codigo_barras.valores(texto)

    def test_svg_tem_barras(self):
        self.assertIn('<rect', codigo_barras.svg('ABC-123'))

    def test_leitor_decodifica_o_que_geramos(self):
        try:
            from pyzbar.pyzbar import decode
        except Exception:
            self.skipTest('leitor de teste (pyzbar) indisponivel')
        from PIL import Image, ImageDraw
        for texto in ('CABO-HDMI-2M', 'A-03-02-B', '7891000100103'):
            larguras, modulo, silencio = codigo_barras.modulos(texto), 3, codigo_barras.ZONA_SILENCIO
            imagem = Image.new('L', ((sum(larguras) + 2 * silencio) * modulo, 120), 255)
            desenho, x = ImageDraw.Draw(imagem), silencio
            for i, w in enumerate(larguras):
                if i % 2 == 0:
                    desenho.rectangle([x * modulo, 0, (x + w) * modulo - 1, 119], fill=0)
                x += w
            self.assertEqual([r.data.decode() for r in decode(imagem)], [texto])


class EnderecoTests(unittest.TestCase):
    def test_codigo_montado_com_as_partes_preenchidas(self):
        self.assertEqual(montar_codigo_endereco('a', '03', '02', 'b', ''), 'A-03-02-B')
        self.assertEqual(montar_codigo_endereco(' dep 1 ', None, '', '', ''), 'DEP1')
        self.assertEqual(montar_codigo_endereco('', '', '', '', ''), '')


class CenarioCompletoTests(unittest.TestCase):
    def test_rotas_em_banco_temporario(self):
        resultado = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_almoxarifado.py')],
                                   capture_output=True, text=True, cwd=RAIZ, timeout=180)
        self.assertEqual(resultado.returncode, 0, resultado.stdout[-1500:] + resultado.stderr[-2500:])
        self.assertIn('OK', resultado.stdout)


if __name__ == '__main__':
    unittest.main()
