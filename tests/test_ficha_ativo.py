import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

from inventory import montar_ficha_do_ativo


def _nb(status):
    return NS(id='00001', status=status)


def _log(acao, responsavel='-', dias=0, obs=''):
    d = (datetime.now() - timedelta(days=dias)).isoformat()
    return {'acao': acao, 'data': d, 'formatted_data': d[:16], 'responsavel': responsavel, 'obs': obs, 'usuario_movimentacao': 'admin'}


def _chamado(i, status='Aberto', dias=2, resolvido=False):
    ini = datetime.now() - timedelta(days=dias)
    fim = (ini + timedelta(days=1)).isoformat() if resolvido else None
    return NS(id=i, status=status, data_registro=ini.isoformat(), data_resolucao=fim, tipo_problema='TELA',
              descricao='QUEBRADA', responsavel='admin', parecer_tecnico='TROCOU' if resolvido else None, tecnico='joao')


class FichaDoAtivoTests(unittest.TestCase):
    def test_disponivel(self):
        f = montar_ficha_do_ativo(_nb('Disponível'), [], [_log('Cadastro')])
        self.assertEqual(f['situacao']['titulo'], 'Disponível')
        self.assertEqual(f['resumo']['saidas'], 0)

    def test_em_uso_mostra_com_quem(self):
        f = montar_ficha_do_ativo(_nb('Em uso'), [], [_log('Saída/Empréstimo', 'ANA', 0), _log('Cadastro', dias=5)])
        self.assertEqual(f['situacao']['titulo'], 'Com ANA')
        self.assertEqual(f['resumo']['saidas'], 1)

    def test_manutencao_com_chamado_aberto(self):
        f = montar_ficha_do_ativo(_nb('Em manutenção'), [_chamado(7)], [])
        self.assertEqual(f['situacao']['titulo'], 'Em manutenção')
        self.assertIn('#7', f['situacao']['detalhe'])
        self.assertEqual(f['resumo']['abertos'], 1)

    def test_resumo_custo_e_dias(self):
        pecas = [NS(quantidade=2, custo_unitario=10.0), NS(quantidade=1, custo_unitario=None)]
        f = montar_ficha_do_ativo(_nb('Disponível'), [_chamado(1, 'Resolvido', dias=3, resolvido=True)], [], pecas)
        self.assertEqual(f['resumo']['custo_pecas'], 20.0)
        self.assertEqual(f['resumo']['dias_parado'], 1.0)

    def test_linha_do_tempo_mistura_e_ordena(self):
        f = montar_ficha_do_ativo(_nb('Disponível'), [_chamado(1, 'Resolvido', dias=3, resolvido=True)],
                                  [_log('Devolução', 'ANA', 0), _log('Saída/Empréstimo', 'ANA', 4)])
        titulos = [e['titulo'] for e in f['linha_do_tempo']]
        self.assertEqual(titulos[0], 'Devolução')
        self.assertIn('Chamado #1 aberto', titulos)
        self.assertIn('Chamado #1 resolvido', titulos)
        datas = [e['quando'] for e in f['linha_do_tempo']]
        self.assertEqual(datas, sorted(datas, reverse=True))

    def test_datas_invalidas_nao_quebram(self):
        c = _chamado(1)
        c.data_registro = 'lixo'
        f = montar_ficha_do_ativo(_nb('Disponível'), [c], [{'acao': 'X', 'data': 'abc', 'formatted_data': 'abc'}])
        self.assertEqual(len(f['linha_do_tempo']), 2)


if __name__ == '__main__':
    unittest.main()
