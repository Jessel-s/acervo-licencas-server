"""Politica de conteudo, QR com login, senha minima de 8 e sessao parada. Banco temporario."""
import time
import unittest
from unittest import mock

import app
from tests import banco_temporario

LOCAL = {'REMOTE_ADDR': '127.0.0.1'}


def setUpModule():
    banco_temporario.ativar()


def tearDownModule():
    banco_temporario.desativar()


def _logar(client, extra=None):
    with client.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1,
                  'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1,
                  'modules': {'storeroom': True, 'helpdesk': True, 'kiosk': True}})
        s.update(extra or {})


class SegurancaReforcadaTests(unittest.TestCase):
    def setUp(self):
        app.app.config['WTF_CSRF_ENABLED'] = False
        app.app.config['TESTING'] = True
        self.client = app.app.test_client()

    def test_politica_de_conteudo_bloqueia_o_que_vem_de_fora(self):
        r = self.client.get('/login', environ_overrides=LOCAL)
        csp = r.headers['Content-Security-Policy']
        for trecho in ("default-src 'self'", "object-src 'none'", "form-action 'self'", "base-uri 'self'", "frame-ancestors 'self'", "connect-src 'self'"):
            self.assertIn(trecho, csp)
        self.assertNotIn('http://', csp)
        self.assertNotIn('https://', csp)

    def test_qr_exige_login(self):
        r = self.client.get('/api/gerar_qr/ABC', environ_overrides=LOCAL)
        self.assertEqual(r.status_code, 302)
        _logar(self.client)
        r = self.client.get('/api/gerar_qr/ABC', environ_overrides=LOCAL)
        self.assertEqual((r.status_code, r.mimetype), (200, 'image/png'))
        self.assertEqual(self.client.get('/api/gerar_qr/' + 'A' * 300, environ_overrides=LOCAL).status_code, 400)

    def test_senha_precisa_de_8_caracteres(self):
        _logar(self.client)
        with mock.patch('settings.enqueue_user'):
            r = self.client.post('/configuracoes/add_user', data={'username': 'curta', 'password': '1234567'}, environ_overrides=LOCAL)
        self.assertIn('pelo menos 8', r.get_data(as_text=True))
        with mock.patch('settings.enqueue_user'):
            r = self.client.post('/configuracoes/add_user', data={'username': 'longa', 'password': '12345678'}, environ_overrides=LOCAL)
        self.assertEqual(r.status_code, 302)

    def test_sessao_parada_por_12h_expira(self):
        _logar(self.client, {'ultimo_acesso': time.time() - 13 * 3600})
        r = self.client.get('/inventario', environ_overrides=LOCAL)
        self.assertEqual(r.status_code, 302)
        self.assertIn('/login', r.headers['Location'])
        with self.client.session_transaction() as s:
            self.assertNotIn('user_id', s)

    def test_sessao_recente_continua_e_totem_nao_expira(self):
        _logar(self.client, {'ultimo_acesso': time.time() - 3600})
        self.assertEqual(self.client.get('/inventario', environ_overrides=LOCAL).status_code, 200)
        _logar(self.client, {'ultimo_acesso': time.time() - 30 * 3600})
        r = self.client.get('/api/sincronizacao/status', environ_overrides=LOCAL)
        self.assertEqual(r.status_code, 200)



class SqlDoSupabaseTests(unittest.TestCase):
    def test_script_de_endurecimento_cobre_as_tres_funcoes(self):
        sql = open('supabase/sql/2026-12-22_endurecer_funcoes.sql', encoding='utf-8').read()
        schema = open('supabase/schema.sql', encoding='utf-8').read()
        for funcao in ('current_user_colegio_id()', 'user_has_role(public.user_role)', 'set_updated_at()'):
            self.assertIn(f'function public.{funcao.split("(")[0]}(', schema)
            self.assertIn(f'alter function public.{funcao} set search_path', sql)
            self.assertIn(f'revoke execute on function public.{funcao} from public, anon', sql)
        self.assertNotIn('drop ', sql.lower())


if __name__ == '__main__':
    unittest.main()
