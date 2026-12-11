import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from database_local import LocalDatabase
from licenca_manager import LicencaManager


class LicencaManagerOfflineTests(unittest.TestCase):
    def setUp(self):
        self.db = LocalDatabase(':memory:')
        self.manager = LicencaManager(
            db=self.db,
            serial_pdv='PDV-TESTE-001',
            chave_ativacao='LIC-TESTE-123',
            colegio_id='colegio-123'
        )

    def test_offline_with_recent_valid_license_is_allowed(self):
        self.db.salvar_estado(
            serial_pdv='PDV-TESTE-001',
            chave_ativacao='LIC-TESTE-123',
            colegio_id='colegio-123',
            status='ativa',
            ultima_checagem=datetime.now(timezone.utc),
            ultima_validacao_sucesso=datetime.now(timezone.utc),
            bloqueado=0,
        )

        self.assertTrue(self.manager.validar_licenca_local())

    def test_offline_after_three_days_is_blocked(self):
        old_date = datetime.now(timezone.utc) - timedelta(days=4)

        self.db.salvar_estado(
            serial_pdv='PDV-TESTE-001',
            chave_ativacao='LIC-TESTE-123',
            colegio_id='colegio-123',
            status='ativa',
            ultima_checagem=old_date,
            ultima_validacao_sucesso=old_date,
            bloqueado=0,
        )

        self.assertFalse(self.manager.validar_licenca_local())

    def test_identificacao_do_computador_e_estavel_e_e_hash(self):
        from licenca_manager import obter_identificacao_computador

        a = obter_identificacao_computador()
        b = obter_identificacao_computador()
        self.assertEqual(a['hardware_id'], b['hardware_id'])
        self.assertRegex(a['hardware_id'], r'^[0-9a-f]{64}$')
        self.assertLessEqual(len(a['nome_computador']), 80)

    def test_validacao_online_envia_codigo_do_computador(self):
        enviado = {}

        class Resposta:
            status_code = 200

            def json(self):
                return {'valid': True, 'data_expiracao': None}

        def falso_post(url, json=None, headers=None, timeout=None):
            enviado.update(json)
            return Resposta()

        self.manager.supabase_url = 'https://exemplo.supabase.co'
        with patch('licenca_manager.requests.post', side_effect=falso_post):
            self.assertTrue(self.manager.validar_licenca_online()['valid'])
        self.assertRegex(enviado['hardware_id'], r'^[0-9a-f]{64}$')
        self.assertIn('nome_computador', enviado)

    def test_application_uses_supabase_license_when_configured(self):
        import app

        previous_enabled = app.app.config['SUPABASE_ENABLED']
        app.app.config['SUPABASE_ENABLED'] = True
        app._license_cache = {'time': 0, 'data': None}
        with patch('app.get_saas_license_info', return_value=('VALID', 0, {'iot': True})):
            try:
                self.assertEqual(app.get_license_info(force_revalidate=True)[0], 'VALID')
            finally:
                app.app.config['SUPABASE_ENABLED'] = previous_enabled
                app._license_cache = {'time': 0, 'data': None}


if __name__ == '__main__':
    unittest.main()
