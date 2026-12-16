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

    def test_offline_nunca_bloqueia_por_tempo(self):
        # 30 dias de ferias, 1 ano... sem internet o sistema segue liberado.
        old_date = datetime.now(timezone.utc) - timedelta(days=400)

        self.db.salvar_estado(
            serial_pdv='PDV-TESTE-001',
            chave_ativacao='LIC-TESTE-123',
            colegio_id='colegio-123',
            status='ativa',
            ultima_checagem=old_date,
            ultima_validacao_sucesso=old_date,
            bloqueado=0,
        )

        self.assertTrue(self.manager.validar_licenca_local())

    # ---- Erro do servidor x licenca realmente invalida ----
    def _estado(self, dias):
        quando = datetime.now(timezone.utc) - timedelta(days=dias)
        self.db.salvar_estado(
            serial_pdv='PDV-TESTE-001', chave_ativacao='LIC-TESTE-123', colegio_id='colegio-123',
            status='ativa', ultima_checagem=quando, ultima_validacao_sucesso=quando, bloqueado=0,
        )

    def _resposta(self, status, corpo):
        class R:
            status_code = status
            text = str(corpo)

            def json(self_inner):
                if isinstance(corpo, Exception):
                    raise corpo
                return corpo
        return R()

    def _verificar_com(self, resposta=None, erro=None):
        self.manager.supabase_url = 'https://exemplo.supabase.co'
        efeito = {'side_effect': erro} if erro else {'return_value': resposta}
        with patch.object(self.manager, '_online_status', return_value=True), \
                patch('licenca_manager.requests.post', **efeito):
            return self.manager.verificar()

    def test_aviso_comeca_com_sete_dias_sem_confirmar(self):
        from licenca_manager import DIAS_AVISO_SEM_CONFIRMAR
        self.assertEqual(DIAS_AVISO_SEM_CONFIRMAR, 7)
        self._estado(6)
        self.assertTrue(self.manager.validar_licenca_local())

    def test_nunca_ativado_ou_recusado_pelo_servidor_nao_entra_offline(self):
        self.assertFalse(self.manager.validar_licenca_local())  # sem estado: nunca ativou
        self.db.salvar_estado(
            serial_pdv='PDV-TESTE-001', chave_ativacao='LIC-TESTE-123', colegio_id='colegio-123',
            status='expirada', ultima_checagem=datetime.now(timezone.utc),
            ultima_validacao_sucesso=None, bloqueado=1,
        )
        self.assertFalse(self.manager.validar_licenca_local())

    def test_erro_500_do_servidor_nao_bloqueia_dentro_da_tolerancia(self):
        self._estado(1)
        self.assertTrue(self._verificar_com(self._resposta(500, {'ok': False, 'mensagem': 'Erro interno'})))

    def test_erro_500_com_valid_false_tambem_e_so_indisponibilidade(self):
        self._estado(1)
        self.assertTrue(self._verificar_com(self._resposta(500, {'ok': False, 'valid': False})))

    def test_funcao_ausente_ou_projeto_pausado_nao_bloqueia(self):
        self._estado(1)
        self.assertTrue(self._verificar_com(self._resposta(404, {'code': 'NOT_FOUND'})))
        self.assertTrue(self._verificar_com(self._resposta(401, {'msg': 'Invalid JWT'})))
        self.assertTrue(self._verificar_com(self._resposta(200, ValueError('html'))))

    def test_tempo_esgotado_nao_bloqueia_dentro_da_tolerancia(self):
        self._estado(2)
        self.assertTrue(self._verificar_com(erro=TimeoutError('timeout')))

    def test_volta_de_ferias_com_internet_fora_continua_trabalhando(self):
        self._estado(30)
        self.assertTrue(self._verificar_com(erro=TimeoutError('sem internet')))
        self.assertTrue(self._verificar_com(self._resposta(500, {'ok': False})))
        self.assertEqual(self.manager.dias_sem_confirmar(), 30)

    def test_licenca_vencida_ou_revogada_bloqueia_na_hora(self):
        self._estado(0)
        self.assertFalse(self._verificar_com(self._resposta(200, {'ok': True, 'valid': False})))
        estado = self.db.get_estado('PDV-TESTE-001', 'LIC-TESTE-123')
        self.assertEqual(estado['bloqueado'], 1)
        self.assertIsNone(estado['ultima_validacao_sucesso'])
        # sem internet logo depois: NAO volta a liberar pela tolerancia
        self.assertFalse(self.manager.validar_licenca_local())

    def test_licenca_nao_encontrada_ou_de_outro_colegio_bloqueia(self):
        self._estado(0)
        self.assertFalse(self._verificar_com(self._resposta(404, {'ok': False, 'valid': False})))
        self._estado(0)
        self.assertFalse(self._verificar_com(self._resposta(403, {'ok': False, 'valid': False})))

    def test_confirmacao_valida_renova_a_data(self):
        self._estado(5)
        self.assertTrue(self._verificar_com(self._resposta(200, {'ok': True, 'valid': True, 'data_expiracao': None})))
        self.assertEqual(self.manager.dias_sem_confirmar(), 0)

    def test_dias_sem_confirmar(self):
        self.assertEqual(self.manager.dias_sem_confirmar(), 0)
        self._estado(3)
        self.assertEqual(self.manager.dias_sem_confirmar(), 3)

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
