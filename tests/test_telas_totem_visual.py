"""Tela de agendamento e inicio do totem: sem teclado do Windows, lista de hora para baixo e icones desenhados (sem emoji)."""
import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(*partes):
    with open(os.path.join(RAIZ, *partes), encoding='utf-8') as arquivo:
        return arquivo.read()


EMOJIS = re.compile('[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]')


class AgendamentoTests(unittest.TestCase):
    def setUp(self):
        self.html = _ler('templates', 'agendamento.html')

    def test_reserva_nao_tem_link_de_retirada_rapida(self):
        self.assertNotIn('Retirar agora', self.html)

    def test_campos_de_data_e_hora_nao_chamam_teclado_na_tela(self):
        self.assertEqual(self.html.count("campo.inputMode = 'none'"), 2)
        self.assertNotIn("campo.inputMode = 'numeric'", self.html)

    def test_no_totem_o_teclado_do_windows_fica_desligado_nos_campos_de_texto(self):
        self.assertIn("if (modoPassos) document.querySelectorAll('input[type=\"text\"]:not([data-relogio])')", self.html)

    def test_lista_de_hora_e_calendario_abrem_sempre_para_baixo(self):
        self.assertNotIn("classList.add('acima')", self.html)
        self.assertNotIn("classList.add('centro')", self.html)
        self.assertEqual(self.html.count('abrirParaBaixo(painel);'), 2)
        self.assertEqual(self.html.count('liberarEspacoDoPainel(); }'), 2)

    def test_sem_emoji_na_tela(self):
        self.assertIsNone(EMOJIS.search(self.html))


class InicioDoTotemTests(unittest.TestCase):
    def setUp(self):
        self.html = _ler('templates', 'kiosk.html')

    def test_botoes_usam_icones_desenhados_e_nao_emoji(self):
        self.assertIsNone(EMOJIS.search(self.html))
        for icone in ('edit_calendar', 'event_available', 'bolt', 'assignment_return', 'report_problem', 'lock'):
            with self.subTest(icone=icone):
                self.assertIn(f'material-icons-round">{icone}<', self.html)

    def test_fonte_dos_icones_vem_do_proprio_sistema(self):
        self.assertIn("vendor/fonts/material-icons-round.css", self.html)
        self.assertTrue(os.path.exists(os.path.join(RAIZ, 'static', 'vendor', 'fonts', 'material-icons-round.woff2')))


class MensagensSemEmojiTests(unittest.TestCase):
    def test_mensagens_de_retirada_e_devolucao_sem_emoji(self):
        for arquivo in ('app.py', 'movements.py'):
            conteudo = _ler(arquivo)
            for trecho in re.findall(r"Retirada Liberada[^\n]{0,20}|Devolução Recebida[^\n]{0,20}", conteudo):
                with self.subTest(arquivo=arquivo, trecho=trecho):
                    self.assertIsNone(EMOJIS.search(trecho))


if __name__ == '__main__':
    unittest.main()


class CadastroPatrimonioTests(unittest.TestCase):
    def test_campo_patrimonio_diz_e_aceita_so_numeros(self):
        html = _ler('templates', 'cadastro.html')
        campo = html[html.index('name="id"'):html.index('</small>', html.index('name="id"'))]
        self.assertIn('só números', campo.lower())
        self.assertIn('inputmode="numeric"', campo)
        self.assertIn('pattern="[0-9]+"', campo)
        self.assertNotIn('NB001', campo)


class TecladoPretoCompartilhadoTests(unittest.TestCase):
    def test_agendamento_e_bloqueio_do_totem_usam_o_mesmo_teclado(self):
        agendamento = _ler('templates', 'agendamento.html')
        kiosk = _ler('templates', 'kiosk.html')
        self.assertIn('TecladoTotem.iniciar', agendamento)
        self.assertIn('TecladoTotem.iniciar', kiosk)
        self.assertIn('teclado-totem.js', kiosk)
        self.assertIn('teclado-totem.css', kiosk)

    def test_teclado_tem_minusculas_arroba_e_simbolos_para_o_login(self):
        js = _ler('static', 'teclado-totem.js')
        for trecho in ("'qwertyuiop'", "botao('@')", "'?123'", "'shift'"):
            self.assertIn(trecho, js)

    def test_teclado_fica_acima_da_tela_de_bloqueio(self):
        css = _ler('static', 'teclado-totem.css')
        self.assertIn('z-index: 2147483000', css)  # a tela de bloqueio usa 999999


class FonteDoTotemTests(unittest.TestCase):
    def test_totem_usa_inter_e_nao_a_fonte_de_zero_cortado(self):
        for caminho in (('static', 'totem-v3.css'), ('static', 'design-v2.css'), ('static', 'kiosk-popups.css'), ('templates', 'kiosk.html')):
            self.assertNotIn('Atkinson', _ler(*caminho), caminho)
        self.assertIn("'Inter'", _ler('static', 'design-v2.css'))
