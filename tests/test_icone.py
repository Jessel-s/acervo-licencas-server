"""O icone do programa precisa ser um desenho quadrado e nitido (antes era um papel de parede 3000x2000)."""
import os
import unittest

from PIL import Image

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class IconeTests(unittest.TestCase):
    def test_favicon_e_quadrado_e_leve(self):
        caminho = os.path.join(RAIZ, 'static', 'favicon.png')
        with Image.open(caminho) as imagem:
            self.assertEqual(imagem.width, imagem.height)
            self.assertGreaterEqual(imagem.width, 256)
        self.assertLess(os.path.getsize(caminho), 200_000)

    def test_ico_tem_os_tamanhos_do_windows(self):
        with Image.open(os.path.join(RAIZ, 'static', 'icone_acervo.ico')) as ico:
            tamanhos = {tamanho[0] for tamanho in ico.info['sizes']}
        self.assertTrue({16, 32, 48, 256} <= tamanhos, tamanhos)


if __name__ == '__main__':
    unittest.main()
