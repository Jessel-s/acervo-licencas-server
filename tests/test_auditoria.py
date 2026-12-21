"""Auditoria de ativos: data preenchida, devolucao prevista/efetiva, acoes registradas."""
import unittest
from types import SimpleNamespace
from unittest import mock

import auditoria


def reg(id_, acao, data, etiqueta='00001', **extra):
    dados = dict(id=id_, id_etiqueta=etiqueta, acao=acao, data=data, usuario_movimentacao='ana',
                 responsavel='Turma 7', obs='x')
    dados.update(extra)
    return SimpleNamespace(**dados)


class MontarLinhasTests(unittest.TestCase):
    def linhas(self, registros, sessoes=()):
        with mock.patch.object(auditoria, '_previsoes_das_saidas', return_value=dict(sessoes)), \
             mock.patch.object(auditoria, '_devolucoes_por_equipamento') as dev:
            from availability import parse_datetime_value
            dev.return_value = {'00001': [parse_datetime_value('2026-12-21 15:00:00')]}
            return auditoria.montar_linhas(registros)

    def test_data_sempre_preenchida_nos_dois_formatos(self):
        linhas = self.linhas([reg(1, 'Cadastro', '2026-12-21T10:30:00'), reg(2, 'Cadastro', '2026-12-21 10:31:05')])
        self.assertEqual(linhas[0]['data_formatada'], '21/12/2026 10:30:00')
        self.assertEqual(linhas[1]['data_formatada'], '21/12/2026 10:31:05')

    def test_saida_mostra_previsao_e_devolucao(self):
        from availability import parse_datetime_value
        linhas = self.linhas([reg(1, 'Saída/Empréstimo', '2026-12-21 09:00:00')],
                             sessoes={1: parse_datetime_value('2026-12-21 14:00:00')})
        self.assertEqual(linhas[0]['previsao'], '21/12/2026 14:00')
        self.assertEqual(linhas[0]['devolvido_em'], '21/12/2026 15:00')
        self.assertFalse(linhas[0]['pendente'])

    def test_saida_sem_devolucao_fica_ainda_em_uso(self):
        linhas = self.linhas([reg(1, 'Saída/Empréstimo', '2026-12-21 16:00:00')])
        self.assertTrue(linhas[0]['pendente'])
        self.assertEqual(linhas[0]['devolvido_em'], '')

    def test_responsavel_traco_vira_vazio(self):
        self.assertEqual(self.linhas([reg(1, 'Edição', '2026-12-21 10:00:00', responsavel='-')])[0]['responsavel'], '')


if __name__ == '__main__':
    unittest.main()
