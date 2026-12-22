"""Cenario da Manutencao (chamados): fila, atendimento, pecas, resolucao e reabertura, em banco temporario."""
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine  # noqa: E402

import app as aplicacao  # noqa: E402
import banco_local  # noqa: E402
import maintenance  # noqa: E402
from models import (Ativo, AlmoxMovimentacao, AlmoxProduto, Problema, ProblemaAndamento, ProblemaPeca, Usuario, db)  # noqa: E402

pasta = tempfile.mkdtemp()
caminho = os.path.join(pasta, 'temporario.db')
banco_local.preparar_banco(caminho, db.metadata, os.path.join(pasta, 'backups'))

eventos = []
for nome in ('enqueue_asset', 'enqueue_history', 'enqueue_issue', 'enqueue_issue_progress', 'enqueue_issue_part',
             'enqueue_storeroom_movement', 'enqueue_storeroom_product'):
    setattr(maintenance, nome, (lambda n: (lambda obj, *a, **k: eventos.append((n, getattr(obj, 'id', None)))))(nome))

aplicacao.app.config['WTF_CSRF_ENABLED'] = False
aplicacao.app.config['TESTING'] = True

with aplicacao.app.app_context():
    db.engines[None].dispose()
    db._app_engines[aplicacao.app][None] = create_engine(f'sqlite:///{caminho}')
    assert str(db.engine.url).endswith('temporario.db'), 'banco errado: ' + str(db.engine.url)
    db.session.add(Usuario(id=1, username='admin', password='x', perm_movimentacao=True, perm_cadastro=True, perm_config=True,
                           perm_kiosk=True, perm_chamados=True, perm_ajuda=True, perm_almoxarifado=True))
    db.session.add_all([Ativo(id='00001', numero_carrinho=1, tipo='Notebook', modelo='DELL', status='Disponível', localizacao='LAB'),
                        Ativo(id='00002', numero_carrinho=2, tipo='Notebook', modelo='LENOVO', status='Disponível', localizacao='LAB')])
    bateria = AlmoxProduto(sku='BAT-1', nome='BATERIA', quantidade_atual=5, custo_unitario=10.0, ativo=True, unidade='UN')
    db.session.add(bateria)
    db.session.commit()
    bat_id = bateria.id

    c = aplicacao.app.test_client()
    with c.session_transaction() as s:
        s.update({'user_id': 1, 'username': 'admin', 'perm_movimentacao': 1, 'perm_cadastro': 1, 'perm_config': 1, 'perm_kiosk': 1,
                  'perm_chamados': 1, 'perm_ajuda': 1, 'perm_almoxarifado': 1, 'modules': {'iot': True, 'helpdesk': True, 'storeroom': True}})

    # --- abertura: ativo vai para manutencao, linha de abertura, sincronizacao
    r = c.post('/manutencao/novo', data={'patrimonio': '1', 'local_incidente': 'lab', 'prioridade': 'Alta', 'categoria': 'hardware',
                                         'tipo_problema': 'tela quebrada', 'descricao': 'rachada'})
    p1 = Problema.query.one()
    assert r.status_code == 302 and f'/problemas/{p1.id}' in r.headers['Location']
    assert p1.status == 'Aberto' and p1.notebook_id == '00001' and p1.tecnico is None
    assert db.session.get(Ativo, '00001').status == 'Em manutenção'
    assert [a.tipo for a in ProblemaAndamento.query.all()] == ['Abertura']
    assert ('enqueue_issue', p1.id) in eventos and any(e[0] == 'enqueue_issue_progress' for e in eventos)

    # --- chamado duplicado para o mesmo ativo e recusado
    r = c.post('/manutencao/novo', data={'patrimonio': '00001', 'local_incidente': 'lab', 'prioridade': 'Normal', 'categoria': 'x', 'tipo_problema': 'outro', 'descricao': 'outro'})
    assert Problema.query.count() == 1 and f'/problemas/{p1.id}' in r.headers['Location']
    r = c.post('/notebook/00001/reportar_problema', data={'local_incidente': 'x', 'prioridade': 'Normal', 'categoria': 'x', 'tipo_problema': 'o', 'descricao': 'o'})
    assert Problema.query.count() == 1
    assert 'Modelo: DELL' in c.get('/notebook/00001/reportar_problema').data.decode()

    # --- fila e ficha
    fila = c.get('/problemas').data.decode()
    assert 'Na fila' in fila and 'Em atendimento' in fila and 'TELA QUEBRADA' in fila and 'Assumir' in fila
    assert 'Assumir chamado' in c.get(f'/problemas/{p1.id}').data.decode()

    # --- assumir
    c.post(f'/problemas/{p1.id}/assumir')
    db.session.expire_all()
    p1 = db.session.get(Problema, p1.id)
    assert p1.status == 'Em atendimento' and p1.tecnico == 'admin' and p1.data_inicio
    assert 'Início' in [a.tipo for a in ProblemaAndamento.query.all()]
    c.post(f'/problemas/{p1.id}/assumir')                                  # repetido: sem efeito
    assert [a.tipo for a in ProblemaAndamento.query.all()].count('Início') == 1

    # --- nota
    c.post(f'/problemas/{p1.id}/nota', data={'texto': 'peça pedida'})
    c.post(f'/problemas/{p1.id}/nota', data={'texto': '  '})
    assert [a.texto for a in ProblemaAndamento.query.filter_by(tipo='Nota').all()] == ['peça pedida']

    # --- pecas: almoxarifado baixa estoque; sem saldo recusa; avulso so registra custo
    c.post(f'/problemas/{p1.id}/peca', data={'produto_id': bat_id, 'quantidade': 2})
    assert db.session.get(AlmoxProduto, bat_id).quantidade_atual == 3
    mov = AlmoxMovimentacao.query.one()
    assert (mov.tipo, mov.quantidade, mov.motivo, mov.documento, mov.destino_id) == ('SAIDA', 2, 'Manutenção', f'CHAMADO #{p1.id}', '00001')
    c.post(f'/problemas/{p1.id}/peca', data={'produto_id': bat_id, 'quantidade': 10})
    assert db.session.get(AlmoxProduto, bat_id).quantidade_atual == 3 and ProblemaPeca.query.count() == 1
    c.post(f'/problemas/{p1.id}/peca', data={'descricao': 'frete', 'custo_unitario': '15.5', 'quantidade': 1})
    c.post(f'/problemas/{p1.id}/peca', data={'descricao': '', 'custo_unitario': '5', 'quantidade': 1})   # sem descricao: recusa
    pecas = ProblemaPeca.query.order_by(ProblemaPeca.id).all()
    assert [(x.descricao, x.quantidade, x.custo_unitario) for x in pecas] == [('BATERIA', 2, 10.0), ('FRETE', 1, 15.5)]
    assert ('enqueue_issue_part', pecas[0].id) in eventos and ('enqueue_storeroom_movement', mov.id) in eventos
    assert 'R$ 35,50' in c.get(f'/problemas/{p1.id}').data.decode()

    # --- ativo com dois chamados em aberto (dado antigo): resolver o 1o nao libera o equipamento
    db.session.add(Problema(notebook_id='00001', tipo_problema='TECLADO', descricao='X', status='Aberto', prioridade='Normal', categoria='Hardware', local_incidente='LAB', responsavel='admin'))
    db.session.commit()
    p2 = Problema.query.filter_by(tipo_problema='TECLADO').one()
    c.post(f'/problemas/{p1.id}/resolver', data={'parecer_tecnico': 'tela trocada'})
    db.session.expire_all()
    p1 = db.session.get(Problema, p1.id)
    assert p1.status == 'Resolvido' and p1.parecer_tecnico == 'TELA TROCADA' and isinstance(p1.data_resolucao, str) and p1.data_resolucao
    assert db.session.get(Ativo, '00001').status == 'Em manutenção'
    c.post(f'/problemas/{p2.id}/resolver', data={'parecer_tecnico': 'ok'})
    db.session.expire_all()
    assert db.session.get(Ativo, '00001').status == 'Disponível'
    c.post(f'/problemas/{p2.id}/resolver', data={'parecer_tecnico': 'de novo'})        # ja resolvido: sem efeito
    assert [a.tipo for a in ProblemaAndamento.query.filter_by(problema_id=p2.id).all()] == ['Resolução']

    # --- resolvido nao recebe peca nem nota; reabrir
    c.post(f'/problemas/{p1.id}/peca', data={'produto_id': bat_id, 'quantidade': 1})
    c.post(f'/problemas/{p1.id}/nota', data={'texto': 'tarde demais'})
    assert db.session.get(AlmoxProduto, bat_id).quantidade_atual == 3 and ProblemaAndamento.query.filter_by(tipo='Nota').count() == 1
    c.post(f'/problemas/{p2.id}/reabrir', data={'motivo': 'voltou a falhar'})          # p2 sem tecnico: volta para a fila
    db.session.expire_all()
    assert db.session.get(Problema, p2.id).status in ('Aberto', 'Em atendimento') and db.session.get(Ativo, '00001').status == 'Em manutenção'
    c.post(f'/problemas/{p1.id}/reabrir', data={'motivo': 'outra vez'})                # ativo ja tem p2 em aberto: recusa
    db.session.expire_all()
    assert db.session.get(Problema, p1.id).status == 'Resolvido'
    c.post(f'/problemas/{p2.id}/reabrir', data={'motivo': 'x'})                         # nao esta resolvido: recusa
    assert ProblemaAndamento.query.filter_by(tipo='Reabertura').count() == 1

    # --- telas
    painel = c.get('/manutencao/dashboard').data.decode()
    assert 'Tempo médio para resolver' in painel and 'Atrasados' in painel and 'Chamados nos últimos 6 meses' in painel
    hist = c.get('/manutencao/historico?data_inicio=2020-01-01&data_fim=2099-12-31').data.decode()
    assert 'chamado(s) no período' in hist and f'#{p1.id}' in hist
    assert c.get('/manutencao/historico').status_code == 200
    ficha = c.get(f'/problemas/{p1.id}').data.decode()
    assert 'Reabrir' in ficha and 'TELA TROCADA' in ficha and 'Peças e custos' in ficha
    assert c.get('/problemas/9999').status_code == 302
    assert c.get('/problemas').status_code == 200

print('OK')
