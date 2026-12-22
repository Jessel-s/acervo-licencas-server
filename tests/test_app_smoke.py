import unittest

import app
from tests import banco_temporario


def setUpModule():
    banco_temporario.ativar()


def tearDownModule():
    banco_temporario.desativar()


class AppSmokeTests(unittest.TestCase):
    protected_routes = (
        '/',
        '/inventario',
        '/sessoes',
        '/sessoes/registrar',
        '/sessoes/devolucao',
        '/historico/devolucoes',
        '/historico_geral',
        '/manutencao/dashboard',
        '/manutencao/historico',
        '/almoxarifado/',
        '/almoxarifado/produtos',
        '/agendamentos/historico',
    )

    def setUp(self):
        self.client = app.app.test_client()

    def test_protected_pages_redirect_to_login_without_session(self):
        for route in self.protected_routes:
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 302)
                self.assertIn('/login', response.headers['Location'])

    def test_admin_can_load_operational_pages(self):
        admin_session = {
            'user_id': 1,
            'username': 'admin',
            'perm_movimentacao': 1,
            'perm_cadastro': 1,
            'perm_config': 1,
            'perm_kiosk': 1,
            'perm_chamados': 1,
            'perm_ajuda': 1,
            'perm_almoxarifado': 1,
            'modules': {
                'iot': True,
                'helpdesk': True,
                'storeroom': True,
            },
        }
        with self.client.session_transaction() as session:
            session.update(admin_session)

        for route in self.protected_routes:
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200)

    def test_telas_novas_abrem_com_dados(self):
        """Almoxarifado e Manutencao: abre cada tela (incluindo fichas) contra o banco temporario com dados."""
        from models import AlmoxProduto, Problema, db
        with app.app.app_context():
            chamado = Problema(notebook_id='00002', tipo_problema='Tela', descricao='Tela quebrada', status='Aberto', responsavel='admin', data_registro='2026-12-20T10:00:00')
            db.session.add(chamado)
            db.session.commit()
            chamado_id = chamado.id
            produto_id = AlmoxProduto.query.filter_by(sku='BAT-1').first().id
        with self.client.session_transaction() as session:
            session.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1,
                            'perm_config': 1, 'perm_kiosk': 1, 'perm_chamados': 1, 'perm_ajuda': 1,
                            'perm_almoxarifado': 1, 'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})
        rotas = ('/problemas', f'/problemas/{chamado_id}', '/manutencao/dashboard', '/manutencao/historico',
                 '/almoxarifado/', '/almoxarifado/produtos', f'/almoxarifado/produtos/{produto_id}',
                 '/almoxarifado/fornecedores', '/almoxarifado/notas', '/almoxarifado/historico', '/inventario')
        for rota in rotas:
            with self.subTest(rota=rota):
                resposta = self.client.get(rota, environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
                self.assertEqual(resposta.status_code, 200, rota)

    def test_telas_do_acervo_mostram_situacao_atencao_e_com_quem(self):
        from models import Ativo, Historico, db
        with app.app.app_context():
            db.session.add(Ativo(id='00009', numero_carrinho=9, tipo='Tablet', modelo='IPAD', status='Em uso', localizacao='SALA 1'))
            db.session.add(Historico(id_etiqueta='00009', acao='Saída/Empréstimo', usuario_movimentacao='admin', responsavel='MARIA', obs='x'))
            db.session.commit()
        with self.client.session_transaction() as session:
            session.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1,
                            'perm_chamados': 1, 'perm_almoxarifado': 1, 'modules': {'helpdesk': True, 'storeroom': True}})
        ficha = self.client.get('/historico/00009', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(ficha.status_code, 200)
        self.assertIn('Com MARIA', ficha.get_data(as_text=True))
        self.assertIn('Linha do tempo', ficha.get_data(as_text=True))
        inv = self.client.get('/inventario', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertIn('MARIA', inv.get_data(as_text=True))
        painel = self.client.get('/', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertIn('Atenção hoje', painel.get_data(as_text=True))
        cad = self.client.get('/cadastro', environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
        self.assertIn('<option value="TABLET">', cad.get_data(as_text=True))
        self.assertIn('<option value="SALA 1">', cad.get_data(as_text=True))

    def test_availability_api_returns_items_for_authenticated_user(self):
        with self.client.session_transaction() as session:
            session.update({
                'user_id': 1,
                'username': 'admin',
                'perm_movimentacao': 1,
            })

        response = self.client.get(
            '/api/disponibilidade?data=2026-08-28&'
            'hora_inicio=17:00&hora_fim=21:00'
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIsInstance(payload, dict)
        self.assertIn('items', payload)
        self.assertIsInstance(payload['items'], list)
        if payload['items']:
            self.assertIn('id', payload['items'][0])
            self.assertIn('status_visual', payload['items'][0])

    def test_sync_status_api_returns_queue_state(self):
        with self.client.session_transaction() as session:
            session.update({'user_id': 1, 'username': 'admin'})

        response = self.client.get('/api/sincronizacao/status')

        self.assertEqual(response.status_code, 200)
        self.assertIn('pending_count', response.get_json())
        self.assertIn('is_synced', response.get_json())

    def test_asset_edit_page_builds_cancel_link(self):
        with self.client.session_transaction() as session:
            session.update({
                'user_id': 1,
                'username': 'admin',
                'perm_cadastro': 1,
            })

        response = self.client.get('/editar/99999')

        self.assertNotEqual(response.status_code, 500)


if __name__ == '__main__':
    unittest.main()
