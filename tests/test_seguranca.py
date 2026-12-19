import unittest
from unittest import mock

import app
import auth


class RotasIotExigemLoginTests(unittest.TestCase):
    """A API do totem/fechadura nao pode responder a quem nao entrou no sistema."""

    rotas = (
        ('get', '/api/iot/validar_reserva/AG000001'),
        ('post', '/api/iot/confirmar_saida'),
        ('post', '/api/iot/devolucao_lote'),
    )

    def setUp(self):
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.app.test_client()

    def tearDown(self):
        app.app.config['WTF_CSRF_ENABLED'] = self.csrf_anterior

    def test_sem_sessao_responde_401_em_json(self):
        for metodo, rota in self.rotas:
            with self.subTest(rota=rota):
                resposta = getattr(self.client, metodo)(rota, json={'agendamento_id': 1, 'ids': ['00001']} if metodo == 'post' else None)
                self.assertEqual(resposta.status_code, 401)
                corpo = resposta.get_json()
                self.assertFalse(corpo['sucesso'])
                self.assertFalse(corpo['autorizado'])

    def test_rotas_antigas_sem_uso_foram_removidas(self):
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'modules': {'iot': True}})
        for rota in ('/api/iot/confirmar_devolucao', '/api/iot/devolucao_avulsa/00001'):
            with self.subTest(rota=rota):
                self.assertEqual(self.client.post(rota, json={}).status_code, 404)

    def test_com_sessao_a_consulta_funciona(self):
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_kiosk': 1, 'modules': {'iot': True}})
        resposta = self.client.get('/api/iot/validar_reserva/CODIGO-QUE-NAO-EXISTE')
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(resposta.get_json()['autorizado'])

    def test_post_sem_token_csrf_e_recusado(self):
        app.app.config['WTF_CSRF_ENABLED'] = True
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_kiosk': 1, 'modules': {'iot': True}})
        for metodo, rota in self.rotas[1:]:
            with self.subTest(rota=rota):
                self.assertEqual(self.client.post(rota, json={'ids': ['00001']}).status_code, 400)


class LicencaBloqueadaTests(unittest.TestCase):
    """Com a licenca vencida: renovar destrava sozinho e a exportacao de dados e so de administrador."""

    def setUp(self):
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.app.test_client()

    def tearDown(self):
        app.app.config['WTF_CSRF_ENABLED'] = self.csrf_anterior

    def test_exportar_sem_login_vai_para_o_login_e_nao_entrega_nada(self):
        with mock.patch('app.get_license_info', return_value=('EXPIRED', 0, {})):
            resposta = self.client.get('/licenca/exportar')
        self.assertEqual(resposta.status_code, 302)
        self.assertIn('/login', resposta.headers['Location'])

    def test_exportar_sem_ser_administrador_e_negado(self):
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 5, 'username': 'comum', 'perm_config': False})
        with mock.patch('app.get_license_info', return_value=('EXPIRED', 0, {})):
            resposta = self.client.get('/licenca/exportar')
        self.assertEqual(resposta.status_code, 302)
        self.assertNotIn('zip', resposta.headers.get('Content-Type', ''))

    def test_administrador_baixa_o_zip_mesmo_bloqueado(self):
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_config': True})
        with mock.patch('app.get_license_info', return_value=('EXPIRED', 0, {})), \
             mock.patch('exportar_dados.gerar_zip_de_dados', return_value=b'PK-teste'), \
             mock.patch('os.path.isfile', return_value=True):
            resposta = self.client.get('/licenca/exportar')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.mimetype, 'application/zip')
        self.assertIn('acervo-ti-dados-', resposta.headers['Content-Disposition'])

    def test_ja_renovei_com_licenca_confirmada_vai_para_o_login(self):
        with mock.patch('app.get_license_info', return_value=('VALID', 300, {})) as gli:
            resposta = self.client.post('/licenca/verificar')
        self.assertEqual(resposta.status_code, 302)
        self.assertIn('/login', resposta.headers['Location'])
        gli.assert_any_call(force_revalidate=True)

    def test_ja_renovei_sem_confirmacao_volta_para_a_ativacao(self):
        with mock.patch('app.get_license_info', return_value=('EXPIRED', 0, {})):
            resposta = self.client.post('/licenca/verificar')
        self.assertEqual(resposta.status_code, 302)
        self.assertIn('/ativacao', resposta.headers['Location'])


class CabecalhosDeSegurancaTests(unittest.TestCase):
    def test_paginas_e_api_trazem_os_cabecalhos(self):
        cliente = app.app.test_client()
        for rota in ('/login', '/api/iot/validar_reserva/X', '/static/script.js'):
            with self.subTest(rota=rota):
                h = cliente.get(rota).headers
                self.assertEqual(h['X-Frame-Options'], 'SAMEORIGIN')
                self.assertEqual(h['X-Content-Type-Options'], 'nosniff')
                self.assertIn("frame-ancestors 'self'", h['Content-Security-Policy'])
                self.assertEqual(h['Referrer-Policy'], 'same-origin')
                self.assertIn('camera=(self)', h['Permissions-Policy'])


class LimiteDeTentativasTests(unittest.TestCase):
    def setUp(self):
        auth._login_falhas.clear()
        self.csrf_anterior = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False

    def tearDown(self):
        auth._login_falhas.clear()
        app.app.config['WTF_CSRF_ENABLED'] = self.csrf_anterior

    def _contexto(self, ip='10.0.0.5'):
        return app.app.test_request_context('/', environ_base={'REMOTE_ADDR': ip})

    def test_bloqueia_na_quinta_falha_do_mesmo_usuario_e_computador(self):
        with self._contexto():
            for _ in range(auth.LOGIN_MAX_POR_USUARIO - 1):
                auth.login_registrar_falha('Maria')
                self.assertEqual(auth.login_segundos_bloqueado('maria'), 0)
            auth.login_registrar_falha('MARIA')
            espera = auth.login_segundos_bloqueado('maria')
            self.assertGreater(espera, 0)
            self.assertLessEqual(espera, auth.LOGIN_JANELA_SEGUNDOS + 1)

    def test_outro_computador_nao_e_afetado(self):
        with self._contexto('10.0.0.5'):
            for _ in range(auth.LOGIN_MAX_POR_USUARIO):
                auth.login_registrar_falha('maria')
        with self._contexto('10.0.0.9'):
            self.assertEqual(auth.login_segundos_bloqueado('maria'), 0)

    def test_acerto_zera_as_falhas_do_usuario(self):
        with self._contexto():
            for _ in range(auth.LOGIN_MAX_POR_USUARIO - 1):
                auth.login_registrar_falha('maria')
            auth.login_limpar_falhas('maria')
            for _ in range(auth.LOGIN_MAX_POR_USUARIO - 1):
                auth.login_registrar_falha('maria')
            self.assertEqual(auth.login_segundos_bloqueado('maria'), 0)

    def test_libera_depois_da_janela(self):
        with self._contexto():
            for _ in range(auth.LOGIN_MAX_POR_USUARIO):
                auth.login_registrar_falha('maria')
            self.assertGreater(auth.login_segundos_bloqueado('maria'), 0)
            adiante = auth._agora() + auth.LOGIN_JANELA_SEGUNDOS + 5
            with mock.patch.object(auth, '_agora', return_value=adiante):
                self.assertEqual(auth.login_segundos_bloqueado('maria'), 0)

    def test_varios_usuarios_do_mesmo_computador_tambem_sao_limitados(self):
        with self._contexto():
            for i in range(auth.LOGIN_MAX_POR_ORIGEM):
                auth.login_registrar_falha(f'usuario{i}')
            self.assertGreater(auth.login_segundos_bloqueado('quem-nunca-errou'), 0)

    def test_desbloqueio_do_totem_bloqueia_apos_tentativas_erradas(self):
        cliente = app.app.test_client()
        ultima = None
        for _ in range(auth.LOGIN_MAX_POR_USUARIO + 1):
            ultima = cliente.post('/api/kiosk_unlock', json={'username': 'nao-existe-xyz', 'password': 'errada'}).get_json()
        self.assertFalse(ultima['success'])
        self.assertIn('Muitas tentativas', ultima['msg'])

    def test_saida_do_totem_bloqueia_apos_tentativas_erradas(self):
        cliente = app.app.test_client()
        for _ in range(auth.LOGIN_MAX_POR_USUARIO):
            cliente.post('/api/kiosk_exit', json={'username': 'nao-existe-xyz', 'password': 'errada'})
        corpo = cliente.post('/api/kiosk_exit', json={'username': 'nao-existe-xyz', 'password': 'errada'}).get_json()
        self.assertIn('Muitas tentativas', corpo['msg'])

    def test_tela_de_login_bloqueia_apos_tentativas_erradas(self):
        cliente = app.app.test_client()
        html = ''
        # Sem rede: o teste nunca deve falar com o Supabase de verdade.
        with mock.patch.object(auth, 'sign_in_with_supabase', side_effect=Exception('Invalid login credentials')), \
                mock.patch('app.get_license_info', return_value=('VALID', 30, {})):
            for _ in range(auth.LOGIN_MAX_POR_USUARIO + 1):
                html = cliente.post('/login', data={'username': 'nao-existe-xyz', 'password': 'errada'}).get_data(as_text=True)
        self.assertIn('Muitas tentativas', html)



class SemDependenciaDeInternetTests(unittest.TestCase):
    """As telas nao podem carregar bibliotecas, fontes ou icones de sites externos."""

    def test_templates_e_css_nao_apontam_para_cdn(self):
        import glob
        import re
        proibidos = re.compile(r'https?://(fonts\.(googleapis|gstatic)\.com|cdn\.[\w.]+|cdnjs\.[\w.]+|unpkg\.com|code\.jquery\.com|ajax\.googleapis\.com)')
        arquivos = glob.glob('templates/**/*.html', recursive=True) + glob.glob('static/*.css') + glob.glob('static/*.js')
        achados = []
        for caminho in arquivos:
            with open(caminho, encoding='utf-8') as f:
                for numero, linha in enumerate(f, 1):
                    if proibidos.search(linha):
                        achados.append(f'{caminho}:{numero}')
        self.assertEqual(achados, [])

    def test_arquivos_locais_referenciados_existem(self):
        import glob
        import os
        import re
        faltando = []
        for caminho in glob.glob('templates/**/*.html', recursive=True):
            with open(caminho, encoding='utf-8') as f:
                for ref in re.findall(r"filename='(vendor/[^']+)'", f.read()):
                    if not os.path.exists(os.path.join('static', ref)):
                        faltando.append(f'{caminho}: {ref}')
        self.assertEqual(faltando, [])



class ModuloIotTests(unittest.TestCase):
    """O carrinho inteligente (fechadura) e modulo a parte: desligado por padrao."""

    def test_desligado_por_padrao_e_liga_so_com_a_variavel(self):
        with mock.patch.dict('os.environ', {}, clear=False) as ambiente:
            ambiente.pop('MODULO_IOT', None)
            self.assertFalse(app.modulos_da_instalacao()['iot'])
        for valor in ('1', 'true', 'SIM', 'on'):
            with mock.patch.dict('os.environ', {'MODULO_IOT': valor}):
                self.assertTrue(app.modulos_da_instalacao()['iot'], valor)
        for valor in ('0', '', 'nao', 'false'):
            with mock.patch.dict('os.environ', {'MODULO_IOT': valor}):
                self.assertFalse(app.modulos_da_instalacao()['iot'], valor)

    def test_outros_modulos_seguem_ligados(self):
        modulos = app.modulos_da_instalacao()
        self.assertTrue(modulos['helpdesk'] and modulos['storeroom'])

    def test_totem_funciona_sem_a_fechadura(self):
        """O totem (reserva/retirada/devolucao) e produto base; so a fechadura e modulo a parte."""
        with mock.patch.dict('os.environ', {'MODULO_IOT': '0'}):
            modulos = app.modulos_da_instalacao()
        self.assertTrue(modulos['kiosk'])
        self.assertFalse(modulos['iot'])
        cliente = app.app.test_client()
        with cliente.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_kiosk': 1, 'perm_config': 1, 'modules': modulos})
        with mock.patch('app.get_license_info', return_value=('VALID', 300, modulos)):
            resposta = cliente.get('/kiosk')
        self.assertEqual(resposta.status_code, 200)

    def test_sem_modulo_o_relay_nem_tenta_a_placa(self):
        import utils
        from flask import session
        with app.app.test_request_context():
            session['modules'] = {'iot': False}
            self.assertFalse(utils.trigger_iot_relay(force_open=False))


if __name__ == '__main__':
    unittest.main()


class FormulariosTemCsrfTests(unittest.TestCase):
    """Todo formulario POST das telas precisa levar o token de seguranca (senao da 'Bad Request')."""

    # Telas antigas que nenhuma rota usa mais (nao sao exibidas).
    SEM_USO = {'add_cliente.html', 'movimentacao.html'}

    def test_formularios_post_enviam_csrf(self):
        import glob
        import os
        import re
        pasta = os.path.join(os.path.dirname(app.__file__), 'templates')
        faltando = []
        for caminho in glob.glob(os.path.join(pasta, '**', '*.html'), recursive=True):
            if os.path.basename(caminho) in self.SEM_USO:
                continue
            with open(caminho, encoding='utf-8') as arquivo:
                conteudo = arquivo.read()
            for forma in re.finditer(r'<form\b[^>]*>(.*?)</form>', conteudo, re.S | re.I):
                abertura = re.match(r'<form\b[^>]*>', forma.group(0), re.I).group(0)
                if re.search(r'method\s*=\s*["\']?post', abertura, re.I) and 'csrf' not in forma.group(0).lower():
                    faltando.append(os.path.relpath(caminho, pasta))
        self.assertEqual(faltando, [])
