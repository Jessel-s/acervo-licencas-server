"""Auditoria das acoes do sistema: entrada, usuarios e configuracoes. Banco temporario; a fila de sincronizacao e simulada."""
import unittest
from unittest import mock

import app
import auditoria
from models import Historico, Usuario, db
from tests import banco_temporario
from werkzeug.security import generate_password_hash

SENHA = 'SenhaSecreta#2026'


def setUpModule():
    banco_temporario.ativar()
    with app.app.app_context():
        db.session.add(Usuario(id=2, username='ana', password=generate_password_hash(SENHA), perm_movimentacao=True))
        db.session.commit()


def tearDownModule():
    banco_temporario.desativar()


def registros(acao=None):
    with app.app.app_context():
        q = Historico.query.filter_by(id_etiqueta='SISTEMA')
        if acao:
            q = q.filter_by(acao=acao)
        return [(r.acao, r.usuario_movimentacao, r.obs) for r in q.order_by(Historico.id).all()]


class AuditoriaSistemaTests(unittest.TestCase):
    def setUp(self):
        app.app.config['WTF_CSRF_ENABLED'] = False
        app.app.config['TESTING'] = True
        app.app.config['AUDITORIA_SISTEMA_EM_TESTE'] = True
        self.addCleanup(app.app.config.pop, 'AUDITORIA_SISTEMA_EM_TESTE', None)
        self.fila = []
        for alvo in ('auditoria.enqueue_history', 'auth.enqueue_user', 'settings.enqueue_user', 'settings.enqueue_config'):
            p = mock.patch(alvo, lambda *a, **k: self.fila.append(alvo)); p.start(); self.addCleanup(p.stop)
        p = mock.patch('auth._entrar_com_supabase', return_value=None); p.start(); self.addCleanup(p.stop)
        p = mock.patch('auth.login_segundos_bloqueado', return_value=0); p.start(); self.addCleanup(p.stop)
        self.client = app.app.test_client()

    def _admin(self):
        with self.client.session_transaction() as s:
            s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1,
                      'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1,
                      'modules': {'storeroom': True, 'helpdesk': True, 'kiosk': True}})

    def test_login_certo_e_errado_sao_registrados_sem_senha(self):
        with mock.patch('app.get_license_info', return_value=('VALID', 30, {})):
            self.client.post('/login', data={'username': 'ana', 'password': 'errada123'}, environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
            self.client.post('/login', data={'username': 'ana', 'password': SENHA}, environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        recusados = registros('Login recusado')
        entradas = registros('Login')
        self.assertTrue(recusados and entradas)
        self.assertEqual(recusados[-1][1], 'ana')
        self.assertEqual(entradas[-1][1], 'ana')
        texto = str(registros())
        self.assertNotIn(SENHA, texto)
        self.assertNotIn('errada123', texto)

    def test_usuario_criado_alterado_removido(self):
        self._admin()
        self.client.post('/configuracoes/add_user', data={'username': 'beto', 'password': 'OutraSenha#99', 'perm_cadastro': 'on'})
        self.assertIn('beto', registros('Usuário criado')[-1][2])
        with app.app.app_context():
            uid = Usuario.query.filter_by(username='beto').first().id
        self.client.post(f'/configuracoes/edit_user/{uid}', data={'password': 'NovaSenha#123', 'perm_cadastro': 'on', 'perm_chamados': 'on'})
        alterado = registros('Usuário alterado')[-1][2]
        self.assertIn('senha alterada', alterado)
        self.assertIn('chamados', alterado)
        self.client.post(f'/configuracoes/remove_user/{uid}')
        self.assertIn('beto', registros('Usuário removido')[-1][2])
        texto = str(registros())
        for segredo in ('OutraSenha#99', 'NovaSenha#123'):
            self.assertNotIn(segredo, texto)

    def test_configuracao_alterada_e_mascarada(self):
        self._admin()
        self.client.post('/configuracoes/salvar_iot', data={'porta_serial_iot': 'COM7'})
        self.assertIn("'COM7'", registros('Configuração alterada')[-1][2])
        self.assertEqual(auditoria.mascarar('chave_secreta', 'abc'), '***')
        self.assertEqual(auditoria.mascarar('porta', 'COM7'), 'COM7')

    def test_falha_ao_registrar_nao_atrapalha(self):
        app.app.config['AUDITORIA_SISTEMA_EM_TESTE'] = True
        with app.app.app_context(), mock.patch('auditoria.novo_registro', side_effect=RuntimeError('x')):
            self.assertIsNone(auditoria.registrar_evento_sistema('Teste', 'x'))

    def test_aparece_na_tela_de_auditoria(self):
        self._admin()
        r = self.client.get('/historico_geral?data_inicio=2020-01-01&data_fim=2030-01-01&busca=SISTEMA', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(r.status_code, 200)


if __name__ == '__main__':
    unittest.main()
