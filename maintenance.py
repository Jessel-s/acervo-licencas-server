from flask import Blueprint, current_app, render_template, request, redirect, url_for, flash, session
from datetime import datetime, timedelta
from sqlalchemy import func
import logging

from models import db, Problema, ProblemaAndamento, ProblemaPeca, Ativo, Historico, AlmoxProduto, AlmoxMovimentacao
from auth import login_required, permission_required
from auditoria import novo_registro
from availability import LIMITE_LINHAS, filtrar_por_dias, formatar_data_hora, limitar_linhas, parse_datetime_value
from sync_queue import (enqueue_asset, enqueue_history, enqueue_issue, enqueue_issue_part, enqueue_issue_progress,
                        enqueue_storeroom_movement, enqueue_storeroom_product)

maintenance_bp = Blueprint('maintenance', __name__)


def _queue_asset_sync(asset):
    try:
        enqueue_asset(asset)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do ativo %s.', asset.id)


def _queue_issue_sync(issue):
    try:
        enqueue_issue(issue)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do chamado %s.', issue.id)


def _queue_history_sync(record):
    try:
        enqueue_history(record)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do historico %s.', record.id)

def _queue_progress_sync(entry):
    try:
        enqueue_issue_progress(entry)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do andamento %s.', entry.id)


def _queue_part_sync(part):
    try:
        enqueue_issue_part(part)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente da peca %s.', part.id)


STATUS_FILA = 'Aberto'
STATUS_ATENDIMENTO = 'Em atendimento'
STATUS_RESOLVIDO = 'Resolvido'
DIAS_ATRASO = 3          # chamado parado na fila ou em atendimento por mais que isto aparece como atrasado


def _agora():
    return datetime.now().isoformat(timespec='seconds')


def _usuario():
    return session.get('username', 'Sistema')


def _registrar_andamento(problema, tipo, texto=None):
    entrada = ProblemaAndamento(problema_id=problema.id, tipo=tipo, texto=(texto or None), usuario=_usuario(), data=_agora())
    db.session.add(entrada)
    return entrada


def _chamado_aberto_do_ativo(notebook_id, ignorar_id=None):
    """Outro chamado ainda nao resolvido do mesmo ativo (ou None)."""
    consulta = Problema.query.filter(Problema.notebook_id == notebook_id, Problema.status != STATUS_RESOLVIDO)
    if ignorar_id:
        consulta = consulta.filter(Problema.id != ignorar_id)
    return consulta.order_by(Problema.id).first()


def _dias_desde(valor):
    momento = parse_datetime_value(valor)
    return (datetime.now() - momento).days if momento else None


def _duracao(inicio, fim):
    a, b = parse_datetime_value(inicio), parse_datetime_value(fim)
    if not a or not b:
        return None
    return max(0, int((b - a).total_seconds() // 60))


def formatar_minutos(minutos):
    if minutos is None:
        return '-'
    if minutos >= 1440:
        return f'{minutos // 1440}d {(minutos % 1440) // 60}h'
    horas, resto = divmod(minutos, 60)
    return f'{horas}h {resto}m' if horas else f'{resto}m'


def _abrir_chamado(notebook_id, local_incidente, categoria, prioridade, tipo_problema, descricao):
    """Cria o chamado, a linha de abertura e coloca o ativo (se houver) em manutencao. O chamador faz commit e a fila de sync."""
    problema = Problema(notebook_id=notebook_id, local_incidente=local_incidente, categoria=categoria, prioridade=prioridade,
                        tipo_problema=tipo_problema, descricao=descricao, responsavel=_usuario(), status=STATUS_FILA)
    db.session.add(problema)
    db.session.flush()
    abertura = _registrar_andamento(problema, 'Abertura', f'{tipo_problema} - {descricao}'.strip(' -'))
    registro = None
    if notebook_id:
        Ativo.query.filter_by(id=notebook_id).update({'status': 'Em manutenção'})
        registro = novo_registro('Manutenção Aberta', notebook_id, f'{tipo_problema} - {descricao}'.strip(' -'), operador=_usuario())
    return problema, abertura, registro


def _sincronizar_abertura(problema, abertura, registro):
    _queue_issue_sync(problema)
    _queue_progress_sync(abertura)
    if registro:
        _queue_history_sync(registro)
    if problema.notebook_id:
        ativo = db.session.get(Ativo, problema.notebook_id)
        if ativo:
            _queue_asset_sync(ativo)


def _com_data_formatada(linha):
    """Devolve a linha como dicionário, com data_fmt no formato dd/mm/aaaa hh:mm."""
    d = linha._asdict()
    bruto = str(d.get('data_fmt') or '')
    try:
        d['data_fmt'] = datetime.fromisoformat(bruto).strftime('%d/%m/%Y %H:%M')
    except ValueError:
        d['data_fmt'] = bruto
    return d


@maintenance_bp.route('/manutencao/dashboard')
@permission_required('perm_chamados')
def dashboard():
    nao_resolvido = Problema.status != STATUS_RESOLVIDO
    abertos = Problema.query.filter(Problema.status == STATUS_FILA).count()
    em_atendimento = Problema.query.filter(Problema.status == STATUS_ATENDIMENTO).count()
    criticos = Problema.query.filter(nao_resolvido, Problema.prioridade.in_(['Alta', 'Crítica'])).count()
    resolvidos = Problema.query.filter_by(status=STATUS_RESOLVIDO).count()
    corte_atraso = (datetime.now() - timedelta(days=DIAS_ATRASO)).strftime('%Y-%m-%d')
    atrasados = Problema.query.filter(nao_resolvido, func.substr(Problema.data_registro, 1, 10) < corte_atraso).count()

    cat_data = db.session.query(Problema.categoria, func.count(Problema.id).label('qtd')).filter(nao_resolvido).group_by(Problema.categoria).all()
    prio_data = db.session.query(Problema.prioridade, func.count(Problema.id).label('qtd')).filter(nao_resolvido).group_by(Problema.prioridade).all()

    # Tempo medio de atendimento (abertura -> resolucao) dos resolvidos nos ultimos 90 dias.
    corte_90 = (datetime.now() - timedelta(days=90)).strftime('%Y-%m-%d')
    resolvidos_90 = Problema.query.filter(Problema.status == STATUS_RESOLVIDO, func.substr(Problema.data_resolucao, 1, 10) >= corte_90).all()
    duracoes = [d for d in (_duracao(p.data_registro, p.data_resolucao) for p in resolvidos_90) if d is not None]
    tma = formatar_minutos(int(sum(duracoes) / len(duracoes))) if duracoes else '-'

    # Tendencia: abertos x resolvidos nos ultimos 6 meses.
    hoje = datetime.now().replace(day=1)
    meses = []
    for k in range(5, -1, -1):
        mes, ano = hoje.month - k, hoje.year
        while mes <= 0:
            mes, ano = mes + 12, ano - 1
        meses.append(f'{ano:04d}-{mes:02d}')
    abertos_mes = dict(db.session.query(func.substr(Problema.data_registro, 1, 7), func.count(Problema.id)).group_by(func.substr(Problema.data_registro, 1, 7)).all())
    resolvidos_mes = dict(db.session.query(func.substr(Problema.data_resolucao, 1, 7), func.count(Problema.id)).filter(Problema.status == STATUS_RESOLVIDO).group_by(func.substr(Problema.data_resolucao, 1, 7)).all())
    tendencia = [{'mes': f'{m[5:]}/{m[:4]}', 'abertos': abertos_mes.get(m, 0), 'resolvidos': resolvidos_mes.get(m, 0)} for m in meses]

    # Ativos que mais quebram (ultimos 180 dias).
    corte_180 = (datetime.now() - timedelta(days=180)).strftime('%Y-%m-%d')
    ranking = db.session.query(Problema.notebook_id, func.count(Problema.id).label('qtd')).filter(
        Problema.notebook_id.isnot(None), func.substr(Problema.data_registro, 1, 10) >= corte_180).group_by(Problema.notebook_id).having(func.count(Problema.id) > 1).order_by(func.count(Problema.id).desc()).limit(5).all()
    modelos = dict(db.session.query(Ativo.id, Ativo.modelo).filter(Ativo.id.in_([r[0] for r in ranking])).all()) if ranking else {}
    mais_quebram = [{'ativo': r[0], 'modelo': modelos.get(r[0]) or '', 'qtd': r[1]} for r in ranking]

    # Custo de pecas lancadas nos ultimos 30 dias.
    corte_30 = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
    custo_30 = db.session.query(func.coalesce(func.sum(ProblemaPeca.quantidade * func.coalesce(ProblemaPeca.custo_unitario, 0)), 0.0)).filter(func.substr(ProblemaPeca.data, 1, 10) >= corte_30).scalar() or 0.0

    recentes = db.session.query(
        Problema.id, Problema.local_incidente, Problema.notebook_id, Problema.categoria,
        Problema.prioridade, Problema.tipo_problema, Problema.status,
        Problema.data_registro.label('data_fmt')
    ).filter(nao_resolvido).order_by(Problema.data_registro.desc()).limit(5).all()
    recentes = [_com_data_formatada(r) for r in recentes]

    return render_template('helpdesk_dashboard.html',
                           abertos=abertos, em_atendimento=em_atendimento, criticos=criticos, resolvidos=resolvidos,
                           atrasados=atrasados, dias_atraso=DIAS_ATRASO, tma=tma, custo_30=custo_30,
                           cat_data=[row._asdict() for row in cat_data], prio_data=[row._asdict() for row in prio_data],
                           tendencia=tendencia, mais_quebram=mais_quebram, recentes=recentes)


@maintenance_bp.route('/problemas')
@permission_required('perm_chamados')
def problemas():
    # As datas sao lidas como texto puro: um dado corrompido numa coluna de data nao pode derrubar a tela.
    from sqlalchemy import cast, Text
    chamados_query = db.session.query(
        Problema.id, Problema.notebook_id, Problema.tipo_problema, Problema.descricao,
        cast(Problema.data_registro, Text).label('data_registro_raw'),
        cast(Problema.data_resolucao, Text).label('data_resolucao_raw'),
        Problema.responsavel, Problema.status, Problema.prioridade,
        Problema.categoria, Problema.parecer_tecnico, Problema.local_incidente, Problema.tecnico
    ).order_by(Problema.id.desc()).all()

    chamados = [p._asdict() for p in chamados_query]
    for p in chamados:
        p['data_formatada'] = formatar_data_hora(p.get('data_registro_raw'))
        p['dias_aberto'] = _dias_desde(p.get('data_registro_raw')) if p.get('status') != STATUS_RESOLVIDO else None
        p['atrasado'] = p['dias_aberto'] is not None and p['dias_aberto'] >= DIAS_ATRASO

    ordem_prioridade = {'Crítica': 0, 'Alta': 1, 'Normal': 2, 'Baixa': 3}
    por_urgencia = lambda p: (ordem_prioridade.get(p.get('prioridade'), 2), -(p['id']))
    fila = sorted([p for p in chamados if p.get('status') not in (STATUS_RESOLVIDO, STATUS_ATENDIMENTO)], key=por_urgencia)
    atendimento = sorted([p for p in chamados if p.get('status') == STATUS_ATENDIMENTO], key=por_urgencia)
    corte = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
    resolvidos = [p for p in chamados if p.get('status') == STATUS_RESOLVIDO and (str(p.get('data_resolucao_raw') or '9999')[:10] >= corte)][:60]
    return render_template('problemas.html', abertos=fila, atendimento=atendimento, resolvidos=resolvidos, dias_atraso=DIAS_ATRASO)


def _ler_novo_chamado():
    return (request.form.get('categoria', 'OUTROS').strip().upper(), request.form.get('prioridade', 'Normal').strip(),
            request.form.get('tipo_problema', '').strip().upper(), request.form.get('descricao', '').strip().upper())


def _aviso_chamado_existente(existente):
    flash(f'O ativo {existente.notebook_id} já tem o chamado #{existente.id} ({existente.status.lower()}). '
          f'Acompanhe esse chamado em vez de abrir outro.', 'warning')


@maintenance_bp.route('/manutencao/novo', methods=['GET', 'POST'])
@permission_required('perm_movimentacao')
def nova_manutencao():
    if request.method == 'POST':
        categoria, prioridade, tipo_problema, descricao = _ler_novo_chamado()
        local_incidente = request.form.get('local_incidente', 'NÃO INFORMADO').strip().upper() or 'NÃO INFORMADO'
        patrimonio = request.form.get('patrimonio', '').strip().upper()

        # Limpeza caso o leitor USB leia a URL completa do QR Code com teclado desconfigurado
        if 'ATIVO' in patrimonio or 'NOTEBOOK' in patrimonio:
            patrimonio = patrimonio.replace(';', '/').replace('\\', '/').replace('Ç', ':')
            patrimonio = patrimonio.split('/')[-1]

        notebook_id = None
        if patrimonio:
            if patrimonio.isdigit():
                patrimonio = patrimonio.zfill(5)
            if db.session.query(Ativo.id).filter_by(id=patrimonio).first():
                notebook_id = patrimonio
                existente = _chamado_aberto_do_ativo(notebook_id)
                if existente:
                    _aviso_chamado_existente(existente)
                    return redirect(url_for('maintenance.ver_chamado', problema_id=existente.id))
            else:
                flash(f'Aviso: O Patrimônio "{patrimonio}" não foi encontrado. O chamado foi aberto sem vínculo a um ativo.', 'warning')

        problema, abertura, registro = _abrir_chamado(notebook_id, local_incidente, categoria, prioridade, tipo_problema, descricao)
        db.session.commit()
        _sincronizar_abertura(problema, abertura, registro)

        flash('Chamado aberto com sucesso!<br><br>A equipe de TI foi notificada e o status do equipamento foi atualizado.', 'success')
        if request.args.get('kiosk'):
            return redirect(url_for('kiosk_home'))
        return redirect(url_for('maintenance.ver_chamado', problema_id=problema.id)) if session.get('perm_chamados') else redirect(url_for('dashboard'))

    return render_template('reportar_problema.html', notebook=None)


@maintenance_bp.route('/notebook/<string:notebook_id>/reportar_problema', methods=('GET', 'POST'))
@permission_required('perm_movimentacao')
def reportar_problema(notebook_id):
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5)

    ativo_linha = db.session.query(Ativo.localizacao, Ativo.modelo).filter_by(id=notebook_id).first()
    notebook_localizacao = ativo_linha[0] if ativo_linha else None
    if not ativo_linha:
        flash('Ativo não encontrado!', 'error')
        return redirect(url_for('inventory.inventario'))

    if request.method == 'POST':
        existente = _chamado_aberto_do_ativo(notebook_id)
        if existente:
            _aviso_chamado_existente(existente)
            if request.args.get('kiosk'):
                return redirect(url_for('maintenance.nova_manutencao', kiosk=1))
            return redirect(url_for('maintenance.ver_chamado', problema_id=existente.id) if session.get('perm_chamados') else url_for('inventory.historico', notebook_id=notebook_id))
        categoria, prioridade, tipo_problema, descricao = _ler_novo_chamado()
        local_incidente = request.form.get('local_incidente', notebook_localizacao).strip().upper()
        problema, abertura, registro = _abrir_chamado(notebook_id, local_incidente, categoria, prioridade, tipo_problema, descricao)
        db.session.commit()
        _sincronizar_abertura(problema, abertura, registro)

        flash('Chamado aberto com sucesso!<br><br>A equipe de TI foi notificada e o status do equipamento foi atualizado.', 'success')
        if request.args.get('kiosk'):
            return redirect(url_for('maintenance.nova_manutencao', kiosk=1))
        return redirect(url_for('inventory.historico', notebook_id=notebook_id))

    return render_template('reportar_problema.html', notebook={'id': notebook_id, 'localizacao': notebook_localizacao or '', 'modelo': ativo_linha[1] or '-'})


# ---------------------------------------------------------------------------
# Ficha e andamento do chamado
# ---------------------------------------------------------------------------
@maintenance_bp.route('/problemas/<int:problema_id>')
@permission_required('perm_chamados')
def ver_chamado(problema_id):
    problema = db.session.get(Problema, problema_id)
    if not problema:
        flash('Chamado não encontrado!', 'error')
        return redirect(url_for('maintenance.problemas'))
    ativo = db.session.get(Ativo, problema.notebook_id) if problema.notebook_id else None
    andamentos = ProblemaAndamento.query.filter_by(problema_id=problema.id).order_by(ProblemaAndamento.id.desc()).all()
    pecas = ProblemaPeca.query.filter_by(problema_id=problema.id).order_by(ProblemaPeca.id).all()
    outros = Problema.query.filter(Problema.notebook_id == problema.notebook_id, Problema.id != problema.id).order_by(Problema.id.desc()).limit(5).all() if problema.notebook_id else []
    produtos = AlmoxProduto.query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True), AlmoxProduto.quantidade_atual > 0).order_by(AlmoxProduto.nome).all()  # noqa: E712
    encerrado = problema.status == STATUS_RESOLVIDO
    fim = problema.data_resolucao if encerrado else _agora()
    return render_template('chamado.html', p=problema, ativo=ativo,
                           andamentos=[{'a': a, 'data': formatar_data_hora(a.data)} for a in andamentos],
                           pecas=pecas, custo_total=sum((x.quantidade or 0) * (x.custo_unitario or 0) for x in pecas),
                           outros=[{'o': o, 'data': formatar_data_hora(o.data_registro)} for o in outros], produtos=produtos,
                           aberto_em=formatar_data_hora(problema.data_registro), inicio_em=formatar_data_hora(problema.data_inicio),
                           resolvido_em=formatar_data_hora(problema.data_resolucao),
                           tempo_total=formatar_minutos(_duracao(problema.data_registro, fim)),
                           tempo_espera=formatar_minutos(_duracao(problema.data_registro, problema.data_inicio)) if problema.data_inicio else None,
                           atrasado=(not encerrado and (_dias_desde(problema.data_registro) or 0) >= DIAS_ATRASO), dias_atraso=DIAS_ATRASO, encerrado=encerrado)


def _chamado_para_alterar(problema_id, permitir_resolvido=False):
    problema = db.session.get(Problema, problema_id)
    if not problema:
        flash('Chamado não encontrado!', 'error')
        return None
    if problema.status == STATUS_RESOLVIDO and not permitir_resolvido:
        flash('Este chamado já foi resolvido. Reabra-o para continuar o atendimento.', 'warning')
        return None
    return problema


@maintenance_bp.route('/problemas/<int:problema_id>/assumir', methods=['POST'])
@permission_required('perm_chamados')
def assumir_chamado(problema_id):
    problema = _chamado_para_alterar(problema_id)
    destino = url_for('maintenance.ver_chamado', problema_id=problema_id) if request.form.get('voltar') == 'ficha' else url_for('maintenance.problemas')
    if not problema:
        return redirect(destino)
    if problema.status == STATUS_ATENDIMENTO:
        flash(f'O chamado #{problema.id} já está em atendimento por {problema.tecnico or "outro técnico"}.', 'warning')
        return redirect(destino)
    problema.status = STATUS_ATENDIMENTO
    problema.tecnico = _usuario()
    problema.data_inicio = _agora()
    entrada = _registrar_andamento(problema, 'Início', f'Atendimento iniciado por {problema.tecnico}.')
    db.session.commit()
    _queue_issue_sync(problema)
    _queue_progress_sync(entrada)
    flash(f'Você assumiu o chamado #{problema.id}.', 'success')
    return redirect(destino)


@maintenance_bp.route('/problemas/<int:problema_id>/nota', methods=['POST'])
@permission_required('perm_chamados')
def anotar_chamado(problema_id):
    problema = _chamado_para_alterar(problema_id)
    texto = request.form.get('texto', '').strip()[:1000]
    if problema and texto:
        entrada = _registrar_andamento(problema, 'Nota', texto)
        db.session.commit()
        _queue_progress_sync(entrada)
    elif problema:
        flash('Escreva o andamento antes de registrar.', 'danger')
    return redirect(url_for('maintenance.ver_chamado', problema_id=problema_id))


@maintenance_bp.route('/problemas/<int:problema_id>/peca', methods=['POST'])
@permission_required('perm_chamados')
def lancar_peca(problema_id):
    """Lanca peca do Almoxarifado (baixa o estoque) ou custo avulso (so registra o valor)."""
    problema = _chamado_para_alterar(problema_id)
    voltar = redirect(url_for('maintenance.ver_chamado', problema_id=problema_id))
    if not problema:
        return voltar
    quantidade = request.form.get('quantidade', 1, type=int) or 0
    if quantidade <= 0:
        flash('Informe uma quantidade maior que zero.', 'danger')
        return voltar
    produto = None
    movimento = None
    produto_id = request.form.get('produto_id', type=int)
    if produto_id:
        produto = db.session.get(AlmoxProduto, produto_id)
        if not produto or produto.ativo is False:
            flash('Produto do almoxarifado não encontrado ou inativo.', 'danger')
            return voltar
        if (produto.quantidade_atual or 0) < quantidade:
            flash(f'Estoque insuficiente de {produto.nome}: há {produto.quantidade_atual or 0}.', 'danger')
            return voltar
        descricao, custo = produto.nome, produto.custo_unitario or 0.0
        produto.quantidade_atual = (produto.quantidade_atual or 0) - quantidade
        movimento = AlmoxMovimentacao(produto_id=produto.id, tipo='SAIDA', quantidade=quantidade, usuario=_usuario(),
                                      destino_id=problema.notebook_id or problema.local_incidente, motivo='Manutenção',
                                      documento=f'CHAMADO #{problema.id}', observacao=f'Peça usada no chamado #{problema.id}')
        db.session.add(movimento)
    else:
        descricao = request.form.get('descricao', '').strip().upper()[:120]
        custo = request.form.get('custo_unitario', 0, type=float) or 0.0
        if not descricao or custo < 0:
            flash('Informe a descrição e um valor válido para o custo avulso.', 'danger')
            return voltar
    peca = ProblemaPeca(problema_id=problema.id, produto_id=produto.id if produto else None, descricao=descricao, quantidade=quantidade,
                        custo_unitario=custo, usuario=_usuario(), data=_agora())
    db.session.add(peca)
    db.session.flush()
    entrada = _registrar_andamento(problema, 'Peça', f'{quantidade}x {descricao}' + (' (do almoxarifado)' if produto else ' (custo avulso)'))
    db.session.commit()
    _queue_part_sync(peca)
    _queue_progress_sync(entrada)
    if produto:
        try:
            enqueue_storeroom_product(produto)
            enqueue_storeroom_movement(movimento)
        except Exception:
            current_app.logger.exception('Falha ao registrar sincronizacao pendente da peca do chamado %s.', problema.id)
    flash(f'Peça lançada: {quantidade}x {descricao}.', 'success')
    return voltar


@maintenance_bp.route('/problemas/<int:problema_id>/resolver', methods=['POST'])
@permission_required('perm_chamados')
def resolver_problema(problema_id):
    problema = db.session.get(Problema, problema_id)
    if not problema:
        flash('Chamado não encontrado!', 'error')
        return redirect(url_for('maintenance.problemas'))
    destino = url_for('maintenance.ver_chamado', problema_id=problema_id) if request.form.get('voltar') == 'ficha' else url_for('maintenance.problemas')
    if problema.status == STATUS_RESOLVIDO:
        flash(f'O chamado #{problema.id} já estava resolvido.', 'warning')
        return redirect(destino)

    parecer = request.form.get('parecer_tecnico', '').strip().upper() or 'Resolvido sem parecer detalhado.'
    problema.status = STATUS_RESOLVIDO
    problema.parecer_tecnico = parecer
    problema.data_resolucao = _agora()
    if not problema.tecnico:
        problema.tecnico = _usuario()
    entrada = _registrar_andamento(problema, 'Resolução', parecer)

    novo_historico = None
    liberado = False
    if problema.notebook_id:
        obs = f"Chamado #{problema_id} resolvido. Parecer: {parecer}"
        novo_historico = Historico(id_etiqueta=problema.notebook_id, acao='Manutenção Concluída', usuario_movimentacao=_usuario(), responsavel='-', obs=obs)
        db.session.add(novo_historico)
        # So libera o equipamento se nao houver outro chamado em aberto para ele.
        if not _chamado_aberto_do_ativo(problema.notebook_id, ignorar_id=problema.id):
            Ativo.query.filter_by(id=problema.notebook_id).update({'status': 'Disponível'})
            liberado = True
    db.session.commit()
    flash('Chamado resolvido e ativo liberado.' if liberado else
          ('Chamado resolvido. O ativo continua em manutenção porque tem outro chamado aberto.' if problema.notebook_id else 'Chamado resolvido com sucesso.'), 'success')
    _queue_issue_sync(problema)
    _queue_progress_sync(entrada)
    if novo_historico:
        _queue_history_sync(novo_historico)
    if problema.notebook_id:
        asset = db.session.get(Ativo, problema.notebook_id)
        if asset:
            _queue_asset_sync(asset)
    return redirect(destino)


@maintenance_bp.route('/problemas/<int:problema_id>/reabrir', methods=['POST'])
@permission_required('perm_chamados')
def reabrir_chamado(problema_id):
    problema = _chamado_para_alterar(problema_id, permitir_resolvido=True)
    destino = url_for('maintenance.ver_chamado', problema_id=problema_id)
    if not problema:
        return redirect(url_for('maintenance.problemas'))
    if problema.status != STATUS_RESOLVIDO:
        flash('Só é possível reabrir um chamado resolvido.', 'warning')
        return redirect(destino)
    if problema.notebook_id:
        outro = _chamado_aberto_do_ativo(problema.notebook_id, ignorar_id=problema.id)
        if outro:
            flash(f'Não é possível reabrir: o ativo {problema.notebook_id} já tem o chamado #{outro.id} em aberto.', 'danger')
            return redirect(destino)
    motivo = request.form.get('motivo', '').strip().upper()[:500] or 'Chamado reaberto.'
    problema.status = STATUS_ATENDIMENTO if problema.tecnico else STATUS_FILA
    problema.data_resolucao = None
    entrada = _registrar_andamento(problema, 'Reabertura', motivo)
    registro = None
    if problema.notebook_id:
        Ativo.query.filter_by(id=problema.notebook_id).update({'status': 'Em manutenção'})
        registro = novo_registro('Manutenção Reaberta', problema.notebook_id, f'Chamado #{problema.id} reaberto. {motivo}', operador=_usuario())
    db.session.commit()
    _queue_issue_sync(problema)
    _queue_progress_sync(entrada)
    if registro:
        _queue_history_sync(registro)
    if problema.notebook_id:
        asset = db.session.get(Ativo, problema.notebook_id)
        if asset:
            _queue_asset_sync(asset)
    flash(f'Chamado #{problema.id} reaberto.', 'success')
    return redirect(destino)


@maintenance_bp.route('/manutencao/historico')
@permission_required('perm_chamados')
def historico_chamados():
    if not request.args:
        data_inicio = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
        data_fim = datetime.now().strftime('%Y-%m-%d')
    else:
        data_inicio = request.args.get('data_inicio', '')
        data_fim = request.args.get('data_fim', '')

    query = db.session.query(Problema, Ativo.numero_carrinho).outerjoin(Ativo, Problema.notebook_id == Ativo.id)
    query = filtrar_por_dias(query, Problema.data_registro, data_inicio, data_fim)
    chamados_brutos, limite_atingido = limitar_linhas(query.order_by(Problema.data_registro.desc()))

    chamados_processados = []
    for row in chamados_brutos:
        problema = row.Problema
        problema.numero_carrinho = row.numero_carrinho
        problema.data_formatada = formatar_data_hora(problema.data_registro)
        problema.tempo_atendimento = formatar_minutos(_duracao(problema.data_registro, problema.data_resolucao))
        chamados_processados.append(problema)

    total = len(chamados_processados)
    resolvidos = sum(1 for p in chamados_processados if p.status == STATUS_RESOLVIDO)
    duracoes = [d for d in (_duracao(p.data_registro, p.data_resolucao) for p in chamados_processados if p.status == STATUS_RESOLVIDO) if d is not None]
    resumo = {'total': total, 'resolvidos': resolvidos, 'abertos': total - resolvidos,
              'tma': formatar_minutos(int(sum(duracoes) / len(duracoes))) if duracoes else '-'}
    return render_template('historico_chamados.html', problemas=chamados_processados, data_inicio=data_inicio, data_fim=data_fim,
                           limite_atingido=limite_atingido, limite_linhas=LIMITE_LINHAS, resumo=resumo)
