"""Cenario dos indicadores, da ficha do produto e do catalogo/historico novos, em banco temporario."""
import os
import sys
import tempfile
from datetime import datetime, timedelta

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import estoque_indicadores as ind  # noqa: E402
from models import AlmoxMovimentacao, AlmoxProduto, Usuario, db  # noqa: E402

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))
aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True


def dias_atras(n, formato='%Y-%m-%dT%H:%M:%S'):
    return (datetime.now() - timedelta(days=n)).strftime(formato)


with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True, perm_config=True,
                           perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    ok = AlmoxProduto(sku='OK-1', nome='PRODUTO OK', quantidade_atual=50, estoque_minimo=5, custo_unitario=10.0, ativo=True)
    baixo = AlmoxProduto(sku='BX-1', nome='PRODUTO BAIXO', quantidade_atual=3, estoque_minimo=5, custo_unitario=2.5, ativo=True)
    zero = AlmoxProduto(sku='ZR-1', nome='PRODUTO ZERO', quantidade_atual=0, estoque_minimo=5, custo_unitario=1.0, ativo=True)
    parado = AlmoxProduto(sku='PD-1', nome='PRODUTO PARADO', quantidade_atual=7, estoque_minimo=1, custo_unitario=4.0, ativo=True)
    inativo = AlmoxProduto(sku='IN-1', nome='PRODUTO INATIVO', quantidade_atual=99, estoque_minimo=1, custo_unitario=100.0, ativo=False)
    db.session.add_all([ok, baixo, zero, parado, inativo])
    db.session.commit()
    # historico do produto "ok": entrada de 100 ha 100 dias, saidas de 30 (ha 10 dias), 20 (ha 40 dias) -> saldo 50
    db.session.add_all([
        AlmoxMovimentacao(produto_id=ok.id, tipo='ENTRADA', quantidade=100, usuario='admin', motivo='Compra', documento='NF 1', data_movimentacao=dias_atras(100)),
        AlmoxMovimentacao(produto_id=ok.id, tipo='SAIDA', quantidade=20, usuario='admin', motivo='Consumo', data_movimentacao=dias_atras(40, '%Y-%m-%d %H:%M:%S')),
        AlmoxMovimentacao(produto_id=ok.id, tipo='SAIDA', quantidade=30, usuario='admin', motivo='Consumo', data_movimentacao=dias_atras(10)),
        AlmoxMovimentacao(produto_id=parado.id, tipo='ENTRADA', quantidade=7, usuario='admin', data_movimentacao=dias_atras(200)),
        AlmoxMovimentacao(produto_id=baixo.id, tipo='ENTRADA', quantidade=3, usuario='admin', data_movimentacao=dias_atras(2)),
    ])
    db.session.commit()

    # --- indicadores
    assert [ind.situacao(p) for p in (ok, baixo, zero)] == ['ok', 'low', 'zero']
    assert ind.nivel_percentual(zero) == 0 and ind.nivel_percentual(ok) == 100 and 0 < ind.nivel_percentual(baixo) < 100
    geral = ind.indicadores_gerais()
    assert geral['total_skus'] == 4 and geral['zerados'] == 1 and geral['baixos'] == 1, geral
    assert geral['total_itens'] == 50 + 3 + 0 + 7, geral      # inativos nao entram
    assert abs(geral['valor_estoque'] - (50 * 10 + 3 * 2.5 + 7 * 4)) < 0.001, geral
    assert [p.sku for p in ind.produtos_parados().all()] == ['PD-1'] and geral['parados'] == 1
    cons = ind.consumo(ok)
    assert (cons['s30'], cons['s60'], cons['s90']) == (30, 50, 50), cons
    assert cons['media_diaria'] == round(50 / 90, 2) and cons['cobertura_dias'] == int(50 / (50 / 90)) and cons['minimo_sugerido'] == 9
    assert ind.consumo(zero)['cobertura_dias'] is None and ind.consumo(zero)['minimo_sugerido'] is None
    linhas, truncado = ind.kardex(ok)
    assert [(l['delta'], l['saldo']) for l in linhas] == [(-30, 50), (-20, 80), (100, 100)] and not truncado

    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1, 'perm_kiosk': 1,
                  'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1, 'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    # --- ficha do produto
    html = c.get(f'/almoxarifado/produtos/{ok.id}').data.decode()
    assert 'PRODUTO OK' in html and 'Estoque ok' in html and 'Cartão de estoque' in html and 'R$ 500,00' in html
    assert 'Sugestão: estoque mínimo de <strong>9</strong>' in html
    assert 'Sem estoque' in c.get(f'/almoxarifado/produtos/{zero.id}').data.decode()
    assert c.get('/almoxarifado/produtos/99999').status_code == 302

    # --- painel
    painel = c.get('/almoxarifado/').data.decode()
    assert 'Valor em estoque' in painel and 'R$ 535,50' in painel and 'Sem estoque' in painel and 'estoque=parado' in painel

    # --- catalogo: filtros por situacao do estoque
    def skus(qs):
        h = c.get('/almoxarifado/produtos' + qs).data.decode()
        return sorted(x for x in ('OK-1', 'BX-1', 'ZR-1', 'PD-1', 'IN-1') if f'>{x}<' in h)
    assert skus('') == ['BX-1', 'OK-1', 'PD-1', 'ZR-1']
    assert skus('?estoque=zerado') == ['ZR-1'] and skus('?estoque=baixo') == ['BX-1'] and skus('?estoque=parado') == ['PD-1']
    assert skus('?estoque=ok') == ['OK-1', 'PD-1']
    assert 'Baixo' in c.get('/almoxarifado/produtos').data.decode()

    # --- historico: padrao dos ultimos 30 dias e resumo do periodo
    h = c.get('/almoxarifado/historico').data.decode()
    assert '<strong>2</strong> lançamento(s) no período' in h      # entrada de 3 (ha 2 dias) e saida de 30 (ha 10 dias)
    assert '+3' in h and '-30' in h
    h = c.get(f'/almoxarifado/historico?data_inicio={dias_atras(400, "%Y-%m-%d")}&data_fim={dias_atras(0, "%Y-%m-%d")}').data.decode()
    assert '<strong>5</strong> lançamento(s) no período' in h

print('OK')
