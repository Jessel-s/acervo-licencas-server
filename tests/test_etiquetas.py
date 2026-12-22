"""Motor unico de etiquetas: catalogo, tamanho real, escolha do codigo que cabe e paginacao das folhas A4."""
import os
import subprocess
import sys
import unittest

import etiquetas as E


PRODUTO = {'codigo': 'CABO-HDMI-2M', 'subtitulo': 'CABO HDMI 2 METROS PRETO', 'rodape': 'UN · A-03-02-B',
           'qr_dados': 'CABO-HDMI-2M', 'barras_dados': 'CABO-HDMI-2M'}


class EtiquetasTest(unittest.TestCase):
    def test_catalogo_tem_padrao_e_chaves_unicas(self):
        chaves = [m.chave for m in E.MODELOS]
        self.assertEqual(len(chaves), len(set(chaves)))
        self.assertIn(E.PADRAO, chaves)
        self.assertEqual((E.modelo('d110').largura, E.modelo('d110').altura), (40, 30))
        self.assertEqual(E.modelo('nao-existe').chave, E.PADRAO)

    def test_imagem_sai_no_tamanho_real_de_cada_modelo(self):
        for m in E.MODELOS:
            for pedido in E.TIPOS_CODIGO:
                imagem, usado = E.renderizar(m, PRODUTO, pedido)
                self.assertEqual(imagem.size, m.px, (m.chave, pedido))
                self.assertIn(usado, E.TIPOS_CODIGO)

    def test_codigo_que_nao_cabe_vira_qr(self):
        self.assertEqual(E.renderizar(E.modelo('25x25'), PRODUTO, 'barras')[1], 'qr')
        self.assertEqual(E.renderizar(E.modelo('d110'), PRODUTO, 'barras')[1], 'qr')          # SKU longo: barras finas demais
        self.assertEqual(E.renderizar(E.modelo('100x50'), PRODUTO, 'ambos')[1], 'ambos')
        self.assertEqual(E.renderizar(E.modelo('d110'), {**PRODUTO, 'barras_dados': None}, 'barras')[1], 'qr')

    def test_numero_curto_cabe_em_barras_no_padrao(self):
        conteudo = E.conteudo_ativo('00012', 'Notebook', 'https://x/ativo/00012')
        self.assertEqual(E.renderizar(E.modelo('d110'), conteudo, 'barras')[1], 'barras')

    def test_texto_muito_longo_nao_estoura(self):
        conteudo = {**PRODUTO, 'subtitulo': 'PRODUTO COM NOME ABSURDAMENTE GRANDE ' * 5}
        imagem, _ = E.renderizar(E.modelo('30x20'), conteudo, 'qr')
        self.assertEqual(imagem.size, E.modelo('30x20').px)

    def test_folha_a4_agrupa_por_pagina(self):
        m = E.modelo('a4-21')
        paginas = E.paginas(m, list(range(50)))
        self.assertEqual([len(p) for p in paginas], [21, 21, 8])
        self.assertEqual(len(E.paginas(E.modelo('d110'), list(range(3)))), 3)
        geo = E.geometria_folha(m)
        self.assertGreaterEqual(geo['margem_esq'], 0)
        for chave in ('a4-14', 'a4-21', 'a4-65'):
            g = E.geometria_folha(E.modelo(chave))
            mm = E.modelo(chave)
            self.assertLessEqual(g['margem_sup'] + g['linhas'] * mm.altura, 297)
            self.assertLessEqual(2 * g['margem_esq'] + g['colunas'] * mm.largura + (g['colunas'] - 1) * g['intervalo_h'], 210.01)


class RotasDoAcervoTests(unittest.TestCase):
    def test_etiquetas_do_acervo_em_banco_temporario(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, os.path.join(raiz, 'tests', 'cenario_etiquetas_acervo.py')],
                           capture_output=True, text=True, cwd=raiz, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn('OK', r.stdout)


if __name__ == '__main__':
    unittest.main()
