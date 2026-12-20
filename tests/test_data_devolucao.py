"""Reserva com data de retirada + data de devolucao (pode durar mais de um dia)."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import app
import email_cupom
import sync_queue
from availability import (data_fim_do_agendamento, formatar_data_br, montar_momento,
                          periodo_do_agendamento, periodos_se_sobrepoem)

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def reserva(data_uso='2026-12-21', retirada='08:00', devolucao='10:00', data_devolucao=None, itens='X1', **extra):
    return SimpleNamespace(data_uso=data_uso, horario_retirada=retirada, horario_devolucao=devolucao,
                           data_devolucao=data_devolucao, itens_reservados=itens, status='Agendado', **extra)


class RegrasDePeriodoTests(unittest.TestCase):
    def test_reserva_antiga_sem_data_de_devolucao_vale_no_mesmo_dia(self):
        antiga = reserva(data_devolucao=None)
        self.assertEqual(data_fim_do_agendamento(antiga), '2026-12-21')
        self.assertEqual(periodo_do_agendamento(antiga), (montar_momento('2026-12-21', '08:00'), montar_momento('2026-12-21', '10:00')))

    def test_reserva_de_varios_dias(self):
        longa = reserva(data_devolucao='2026-12-23', devolucao='17:00')
        self.assertEqual(periodo_do_agendamento(longa)[1], montar_momento('2026-12-23', '17:00'))

    def test_pedido_no_meio_de_reserva_longa_conflita(self):
        longa = periodo_do_agendamento(reserva(data_devolucao='2026-12-23', devolucao='17:00'))
        pedido = (montar_momento('2026-12-22', '09:00'), montar_momento('2026-12-22', '11:00'))
        self.assertTrue(periodos_se_sobrepoem(*pedido, *longa))

    def test_pedido_depois_da_devolucao_nao_conflita(self):
        longa = periodo_do_agendamento(reserva(data_devolucao='2026-12-23', devolucao='17:00'))
        pedido = (montar_momento('2026-12-23', '17:30'), montar_momento('2026-12-23', '18:30'))
        self.assertFalse(periodos_se_sobrepoem(*pedido, *longa))

    def test_tolerancia_de_dez_minutos_continua(self):
        a = (montar_momento('2026-12-21', '08:00'), montar_momento('2026-12-21', '12:00'))
        ok = (montar_momento('2026-12-21', '11:50'), montar_momento('2026-12-21', '14:00'))
        ruim = (montar_momento('2026-12-21', '11:40'), montar_momento('2026-12-21', '14:00'))
        self.assertFalse(periodos_se_sobrepoem(*ok, *a))
        self.assertTrue(periodos_se_sobrepoem(*ruim, *a))

    def test_dados_invalidos_nao_quebram(self):
        self.assertIsNone(periodo_do_agendamento(reserva(data_uso='lixo')))
        self.assertEqual(formatar_data_br('2026-12-23'), '23/12/2026')


class _Coluna:
    def __eq__(self, outro): return True
    def __le__(self, outro): return True
    def __lt__(self, outro): return True
    def __ge__(self, outro): return True
    __hash__ = None


class DisponibilidadeComPeriodoTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        with self.client.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1})

    def _api(self, reservas, **parametros):
        falso = type('Agendamento', (), {
            'status': _Coluna(), 'data_uso': _Coluna(),
            'query': SimpleNamespace(filter=lambda *a, **k: SimpleNamespace(all=lambda: reservas)),
        })
        with mock.patch.object(app, 'Agendamento', falso), mock.patch.object(app, 'limpar_reservas_expiradas'):
            resposta = self.client.get('/api/disponibilidade', query_string=parametros)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_json()['items']

    def test_equipamento_de_reserva_longa_fica_reservado_nos_dias_do_meio(self):
        livres = self._api([], data='2026-12-22', hora_inicio='09:00', hora_fim='11:00')
        if not livres:
            self.skipTest('banco de desenvolvimento sem equipamentos')
        alvo = livres[0]['id']
        longa = reserva(data_devolucao='2026-12-23', devolucao='17:00', itens=alvo)

        meio = self._api([longa], data='2026-12-22', hora_inicio='09:00', hora_fim='11:00')
        depois = self._api([longa], data='2026-12-24', hora_inicio='09:00', hora_fim='11:00')

        self.assertEqual({i['id']: i['status_visual'] for i in meio}[alvo], 'reservado')
        self.assertEqual({i['id']: i['status_visual'] for i in depois}[alvo], livres[0]['status_visual'])

    def test_pedido_de_varios_dias_pega_reserva_que_comeca_no_meio(self):
        livres = self._api([], data='2026-12-21', hora_inicio='09:00', hora_fim='11:00')
        if not livres:
            self.skipTest('banco de desenvolvimento sem equipamentos')
        alvo = livres[0]['id']
        no_meio = reserva(data_uso='2026-12-22', devolucao='10:00', itens=alvo, retirada='08:00')
        itens = self._api([no_meio], data='2026-12-21', data_fim='2026-12-23', hora_inicio='09:00', hora_fim='17:00')
        self.assertEqual({i['id']: i['status_visual'] for i in itens}[alvo], 'reservado')


class ReservaEnviadaTests(unittest.TestCase):
    def test_sincronizacao_leva_a_data_de_devolucao(self):
        captura = {}
        fila = mock.Mock()
        fila.enqueue.side_effect = lambda tipo, ident, op, payload: captura.update(payload)
        ag = SimpleNamespace(id=7, solicitante='ANA', data_uso='2026-12-21', periodo='Matutino', quantidade=1, finalidade='SALA',
                             itens_reservados='X1', horario_retirada='08:00', horario_devolucao='10:00', data_devolucao='2026-12-23',
                             status='Agendado', data_criacao='x', registrado_por='admin', codigo_reserva='AG000001')
        with mock.patch.object(sync_queue, 'SyncQueue', return_value=fila):
            sync_queue.enqueue_booking(ag, queue_path=':memory:')
        self.assertEqual(captura['data_devolucao'], '2026-12-23')

    def test_cupom_por_email_mostra_a_data_quando_devolve_em_outro_dia(self):
        outro_dia = SimpleNamespace(codigo_reserva='AG000001', solicitante='ANA', finalidade='SALA', data_uso='2026-12-21',
                                    horario_retirada='08:00', horario_devolucao='10:00', data_devolucao='2026-12-23')
        mesmo_dia = SimpleNamespace(**{**outro_dia.__dict__, 'data_devolucao': '2026-12-21'})
        self.assertEqual(email_cupom._devolucao_para_o_cupom(outro_dia), '23/12/2026 10:00')
        self.assertEqual(email_cupom._devolucao_para_o_cupom(mesmo_dia), '10:00')


class FormularioETelasTests(unittest.TestCase):
    def _ler(self, *p):
        with open(os.path.join(RAIZ, *p), encoding='utf-8') as f:
            return f.read()

    def test_formulario_de_reserva_tem_os_quatro_campos(self):
        html = self._ler('templates', 'agendamento.html')
        for campo in ('name="data_uso"', 'name="horario_retirada"', 'name="data_devolucao"', 'name="horario_devolucao"'):
            self.assertIn(campo, html)
        self.assertIn('data_fim=${dataFim}', html)

    def test_cupom_impresso_mostra_a_data_de_devolucao(self):
        self.assertIn('data_devolucao != data_uso', self._ler('templates', 'ticket_58mm.html'))

    def test_devolucao_antes_da_retirada_e_recusada_sem_gravar(self):
        cliente = app.app.test_client()
        with cliente.session_transaction() as sessao:
            sessao.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_config': 1})
        antes = app.app.config['WTF_CSRF_ENABLED']
        app.app.config['WTF_CSRF_ENABLED'] = False
        try:
            with mock.patch('movements.extrair_ids_limpos', return_value=['X1']), \
                 mock.patch.object(app.db.session, 'add') as adicionar, mock.patch.object(app.db.session, 'commit') as gravar:
                resposta = cliente.post('/agendamento', data={
                    'modo': 'reserva', 'itens_selecionados': 'X1', 'solicitante': 'ANA', 'finalidade': 'SALA',
                    'data_uso': '2099-12-22', 'horario_retirada': '10:00',
                    'data_devolucao': '2099-12-21', 'horario_devolucao': '18:00'})
            self.assertEqual(resposta.status_code, 302)
            with cliente.session_transaction() as sessao:
                mensagens = [m for _, m in sessao.get('_flashes', [])]
            self.assertTrue(any('Devolução inválida' in m for m in mensagens), mensagens)
            adicionar.assert_not_called()
            gravar.assert_not_called()
        finally:
            app.app.config['WTF_CSRF_ENABLED'] = antes


if __name__ == '__main__':
    unittest.main()
