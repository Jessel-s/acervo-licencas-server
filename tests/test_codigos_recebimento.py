"""EAN-13 (codigo do fabricante e codigo interno) e fluxo de recebimento."""
import os
import subprocess
import sys
import unittest

import codigo_barras as cb
import etiquetas as E

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Ean13Tests(unittest.TestCase):
    def test_digito_verificador(self):
        self.assertTrue(cb.ean13_valido('7891000100103'))
        self.assertTrue(cb.ean13_valido('5901234123457'))
        self.assertFalse(cb.ean13_valido('7891000100104'))
        self.assertFalse(cb.ean13_valido('78910001001'))
        self.assertFalse(cb.ean13_valido('ABCDEFGHIJKLM'))

    def test_codigo_interno_usa_prefixo_2_e_e_unico_por_produto(self):
        codigos = {cb.ean13_interno(i) for i in range(1, 500)}
        self.assertEqual(len(codigos), 499)
        for c in codigos:
            self.assertTrue(cb.ean13_valido(c) and c.startswith('2') and cb.e_codigo_interno(c))
        self.assertFalse(cb.e_codigo_interno('7891000100103'))
        self.assertEqual(cb.ean13_interno(123), '2000000001234')

    def test_simbologia_e_larguras(self):
        self.assertEqual(cb.simbologia('7891000100103'), 'EAN13')
        self.assertEqual(cb.simbologia('CABO-1'), 'CODE128')
        larguras = cb.modulos_ean13('7891000100103')
        self.assertEqual((sum(larguras), len(larguras)), (95, 59))
        with self.assertRaises(ValueError):
            cb.modulos_ean13('7891000100104')

    def test_leitor_decodifica_ean13_e_code128(self):
        try:
            from pyzbar.pyzbar import decode
        except Exception:
            self.skipTest('leitor de teste (pyzbar) indisponivel')
        for codigo, tipo in (('7891000100103', 'EAN13'), (cb.ean13_interno(77), 'EAN13'), ('00012', 'CODE128')):
            imagem, usado = E.renderizar(E.modelo('60x40'), {'titulo': 'X', 'destaque': 'A-01', 'qr_dados': 'x', 'barras_dados': codigo}, 'barras')
            self.assertEqual(usado, 'barras')
            self.assertEqual({(r.type, r.data.decode()) for r in decode(imagem)}, {(tipo, codigo)})

    def test_numero_legivel_do_ean(self):
        self.assertEqual(E._legivel('7891000100103'), '7 891000 100103')
        self.assertEqual(E._legivel('A-01'), 'A-01')


class RecebimentoTests(unittest.TestCase):
    def test_recebimento_e_codigos_em_banco_temporario(self):
        r = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_recebimento.py')], capture_output=True, text=True, cwd=RAIZ, timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn('OK', r.stdout)


class IndicadoresTests(unittest.TestCase):
    def test_indicadores_ficha_catalogo_e_historico_em_banco_temporario(self):
        r = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_indicadores.py')], capture_output=True, text=True, cwd=RAIZ, timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn('OK', r.stdout)


class NotasDeEntradaTests(unittest.TestCase):
    def test_fornecedores_e_recebimento_por_nota_em_banco_temporario(self):
        r = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_notas.py')], capture_output=True, text=True, cwd=RAIZ, timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn('OK', r.stdout)


class ManutencaoTests(unittest.TestCase):
    def test_chamados_fila_atendimento_pecas_e_reabertura_em_banco_temporario(self):
        r = subprocess.run([sys.executable, os.path.join(RAIZ, 'tests', 'cenario_manutencao.py')], capture_output=True, text=True, cwd=RAIZ, timeout=240)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn('OK', r.stdout)


if __name__ == '__main__':
    unittest.main()
