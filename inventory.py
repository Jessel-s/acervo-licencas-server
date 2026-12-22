from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, current_app
from datetime import datetime, timedelta
from types import SimpleNamespace
import etiquetas
import io
import os
import sys
import pandas as pd
from sqlalchemy import exc, func, or_

from models import db, Notebook, Historico, Problema, ProblemaPeca
from auth import login_required, permission_required
from auditoria import montar_linhas, novo_registro
from availability import LIMITE_LINHAS, limitar_linhas
from sync_queue import enqueue_asset, enqueue_asset_removed, enqueue_history

inventory_bp = Blueprint('inventory', __name__)

if getattr(sys, 'frozen', False):
    basedir = os.path.dirname(sys.executable)
else:
    basedir = os.path.abspath(os.path.dirname(__file__))


def _sync_queue_path():
    return os.path.join(basedir, 'sync_queue.db')


def _queue_asset_sync(asset):
    try:
        enqueue_asset(asset, queue_path=_sync_queue_path())
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do ativo %s.', getattr(asset, 'id', '?'))


def _queue_asset_removed_sync(snapshot):
    try:
        enqueue_asset_removed(snapshot, queue_path=_sync_queue_path())
    except Exception:
        current_app.logger.exception('Falha ao registrar remocao pendente do ativo %s.', getattr(snapshot, 'id', '?'))


def _queue_history_sync(record):
    try:
        enqueue_history(record, queue_path=_sync_queue_path())
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do historico %s.', getattr(record, 'id', '?'))

@inventory_bp.route('/inventario')
@login_required
def inventario():
    # Captura os filtros digitados pelo usuário
    patrimonio_filtro = request.args.get('patrimonio', '').strip().upper()
    status_filtro = request.args.get('status', '').strip()
    
    # CORREÇÃO DEFINITIVA: Em vez de carregar o objeto Notebook inteiro (o que causa o erro de conversão de data),
    # selecionamos explicitamente apenas as colunas necessárias para a tabela do inventário.
    # Isso impede que o SQLAlchemy tente converter colunas de data que possam estar corrompidas no banco.
    query = db.session.query(Notebook).with_entities(
        Notebook.id, Notebook.tipo, Notebook.modelo, Notebook.numero_serie,
        Notebook.localizacao, Notebook.status
    )
    
    if patrimonio_filtro:
        query = query.filter(Notebook.id.like(f"%{patrimonio_filtro}%"))
        
    if status_filtro:
        query = query.filter(Notebook.status == status_filtro)

    # O resultado da query já é uma lista de objetos que se comportam como dicionários.
    notebooks = query.order_by(Notebook.id).all()

    # "Com quem": responsavel da ultima saida de cada equipamento que esta fora da prateleira (so leitura)
    com_quem = {}
    fora = [nb.id for nb in notebooks if nb.status in ('Em uso', 'Reservado')]
    if fora:
        ultimas = db.session.query(Historico.id_etiqueta, func.max(Historico.data).label('ultima')).filter(
            Historico.acao == 'Saída/Empréstimo', Historico.id_etiqueta.in_(fora)).group_by(Historico.id_etiqueta).subquery()
        for etiqueta, responsavel in db.session.query(Historico.id_etiqueta, Historico.responsavel).join(
                ultimas, (Historico.id_etiqueta == ultimas.c.id_etiqueta) & (Historico.data == ultimas.c.ultima)
        ).filter(Historico.acao == 'Saída/Empréstimo').all():
            if responsavel and responsavel != '-':
                com_quem[etiqueta] = responsavel

    return render_template('inventario.html', notebooks=notebooks, com_quem=com_quem, filtro_patrimonio=patrimonio_filtro, filtro_status=status_filtro)

@inventory_bp.route('/cadastro', methods=('GET', 'POST'))
@permission_required('perm_cadastro')
def cadastro():
    if request.method == 'POST':
        idn_raw = request.form['id'].strip()
        if not idn_raw.isdigit():
            flash('Erro: O Patrimônio deve conter apenas números!', 'error')
            return redirect(url_for('inventory.cadastro'))
            
        idn = idn_raw.zfill(5)
        tipo = request.form.get('tipo', 'EQUIPAMENTO').strip().upper()
        numero_carrinho = request.form.get('numero_carrinho', '').strip()
        numero_carrinho = int(numero_carrinho) if numero_carrinho.isdigit() else None
        modelo = request.form['modelo'].strip().upper()
        numero_serie = request.form.get('numero_serie', '').strip().upper()
        data_compra = request.form.get('data_compra', '').strip()
        localizacao = request.form.get('localizacao', '').strip().upper()
        observacoes = request.form.get('observacoes', '').strip().upper()
        
        try:
            novo_notebook = Notebook(
                id=idn,
                tipo=tipo, 
                numero_carrinho=numero_carrinho, 
                modelo=modelo,
                numero_serie=numero_serie,
                data_compra=data_compra,
                status='Disponível',
                localizacao=localizacao,
                observacoes=observacoes
            )
            db.session.add(novo_notebook)

            obs = f"{tipo} ID '{idn}' (Nº {numero_carrinho or 'N/A'}) cadastrado."
            novo_historico = Historico(id_etiqueta=idn, acao='Cadastro', usuario_movimentacao=session.get('username', 'Sistema'), obs=obs)
            db.session.add(novo_historico)
            
            db.session.commit()
            _queue_asset_sync(novo_notebook)
            _queue_history_sync(novo_historico)
            flash('Ativo cadastrado com sucesso!', 'success')
        except exc.IntegrityError as e:
            db.session.rollback()
            if 'UNIQUE constraint failed: notebooks.id' in str(e):
                flash(f'Erro: O Patrimônio/ID "{idn}" já está cadastrado!', 'error')
            elif 'UNIQUE constraint failed: notebooks.numero_carrinho' in str(e):
                flash(f'Erro: O Número "{numero_carrinho}" já pertence a outro equipamento! Este número deve ser único (Ex: posição 1, 2, 3...).', 'error')
            else:
                flash(f'Erro ao cadastrar: Dados duplicados ou inválidos. Detalhe: {e}', 'error')
            
    atual_max = db.session.query(db.func.max(Notebook.numero_carrinho)).scalar()
    sugestao_controle = (atual_max + 1) if atual_max else 1

    tipos_usados, locais_usados = opcoes_de_cadastro()
    return render_template('cadastro.html', sugestao_controle=sugestao_controle, tipos_usados=tipos_usados, locais_usados=locais_usados)

@inventory_bp.route('/editar/<string:notebook_id>', methods=('GET', 'POST'))
@permission_required('perm_cadastro')
def editar(notebook_id):
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5) # MODERNIZADO
    notebook = db.session.get(Notebook, notebook_id)

    if not notebook:
        flash('Ativo não encontrado!', 'error')
        return redirect(url_for('inventory.inventario'))

    if request.method == 'POST':
        novo_numero_carrinho = request.form.get('numero_carrinho', '').strip()
        novo_numero_carrinho = int(novo_numero_carrinho) if novo_numero_carrinho.isdigit() else None
        novo_tipo = request.form.get('tipo', 'EQUIPAMENTO').strip().upper()
        novo_modelo = request.form['modelo'].strip().upper()
        novo_numero_serie = request.form.get('numero_serie', '').strip().upper()
        nova_data_compra = request.form.get('data_compra', '').strip()
        nova_localizacao = request.form.get('localizacao', '').strip().upper()
        novas_observacoes = request.form.get('observacoes', '').strip().upper()

        try:
            notebook.numero_carrinho = novo_numero_carrinho
            notebook.tipo = novo_tipo
            notebook.modelo = novo_modelo
            notebook.numero_serie = novo_numero_serie
            notebook.data_compra = nova_data_compra
            notebook.localizacao = nova_localizacao
            notebook.observacoes = novas_observacoes

            obs = f"Informações do notebook ID '{notebook_id}' atualizadas."
            novo_historico = Historico(id_etiqueta=notebook_id, acao='Edição', usuario_movimentacao=session.get('username', 'Sistema'), obs=obs)
            db.session.add(novo_historico)
            db.session.commit()
            _queue_asset_sync(notebook)
            _queue_history_sync(novo_historico)
            flash('Ativo atualizado com sucesso!', 'success')
        except exc.IntegrityError:
            db.session.rollback()
            flash(f'Erro: O número de controle "{novo_numero_carrinho}" já está em uso por outro equipamento.', 'error')
            return redirect(url_for('inventory.editar', notebook_id=notebook_id))
        return redirect(url_for('inventory.inventario'))

    tipos_usados, locais_usados = opcoes_de_cadastro()
    return render_template('editar.html', notebook=notebook, tipos_usados=tipos_usados, locais_usados=locais_usados)

@inventory_bp.route('/remover/<string:notebook_id>', methods=['POST'])
@permission_required('perm_cadastro')
def remover(notebook_id):
    # BLINDAGEM DE SEGURANÇA: Apenas administradores (com perm_config) podem excluir equipamentos
    if not session.get('perm_config'):
        flash('Acesso Negado: Apenas Administradores podem excluir ativos. Se o equipamento não for mais usado, mude seu status para "Inativo" editando-o.', 'error')
        return redirect(url_for('inventory.inventario'))
        
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5) # MODERNIZADO
    notebook = db.session.get(Notebook, notebook_id)

    if notebook:
        # Copia os dados antes de apagar: a nuvem NAO e apagada (so marcada como 'Removido').
        snapshot = SimpleNamespace(
            id=notebook.id, tipo=notebook.tipo, modelo=notebook.modelo,
            numero_serie=notebook.numero_serie, data_compra=notebook.data_compra,
            localizacao=notebook.localizacao, observacoes=notebook.observacoes,
            data_cadastro=notebook.data_cadastro,
        )
        registro_exclusao = novo_registro(
            'Exclusão', notebook_id,
            f"{snapshot.tipo or 'Equipamento'} {snapshot.modelo or ''} (série {snapshot.numero_serie or 'N/A'}) excluído do cadastro.".replace('  ', ' '))
        db.session.delete(notebook)
        db.session.commit()
        _queue_asset_removed_sync(snapshot)
        _queue_history_sync(registro_exclusao)
        flash(f'Ativo {notebook_id} excluído do cadastro. O histórico dele foi mantido na auditoria.', 'success')
    else:
        flash('Erro: O ativo não foi encontrado.', 'error')
    return redirect(url_for('inventory.inventario'))

def _conteudo_do_ativo(notebook_id):
    """Dados da etiqueta de um equipamento: o QR abre a ficha pelo IP da rede (celular nao resolve nome do Windows);
    as barras levam o numero do equipamento, que o leitor USB ja entende."""
    from utils import obter_ip_local
    notebook = db.session.get(Notebook, notebook_id)
    return etiquetas.conteudo_ativo(notebook_id, notebook.tipo if notebook else None, f"https://{obter_ip_local()}:8080/ativo/{notebook_id}")


@inventory_bp.route('/etiquetas', methods=['POST'])
@permission_required('perm_cadastro')
def etiquetas_escolher():
    """Escolha do modelo de etiqueta e do tipo de codigo para os equipamentos marcados."""
    ids = request.form.getlist('selected_ids')
    if not ids:
        flash('Selecione pelo menos um item para gerar etiquetas.', 'warning')
        return redirect(url_for('inventory.inventario'))
    return render_template('etiquetas_acervo.html', ids=ids, modelos=etiquetas.MODELOS, tipos_codigo=etiquetas.TIPOS_CODIGO,
                           modelo_padrao=etiquetas.PADRAO)


@inventory_bp.route('/gerar_qr', methods=['POST'])
@permission_required('perm_cadastro')
def gerar_qr():
    ids = request.form.getlist('selected_ids')[:500]
    modelo = etiquetas.modelo(request.form.get('modelo'))
    pedido = etiquetas.tipo_codigo(request.form.get('codigo'))
    copias = max(1, min(request.form.get('copias', 1, type=int) or 1, 50))
    imagens, trocados = [], []
    for notebook_id in ids:
        imagem, usado = etiquetas.renderizar(modelo, _conteudo_do_ativo(notebook_id), pedido)
        if usado != pedido:
            trocados.append(notebook_id)
        imagens.extend([etiquetas.para_data_uri(imagem)] * copias)
    avisos = []
    if trocados:
        avisos.append('Neste modelo, %d etiqueta(s) não comportam o código escolhido com legibilidade e saíram em QR (ex.: %s). '
                      'Para usar barras ou os dois, escolha um modelo maior.' % (len(trocados), ', '.join(trocados[:3])))
    return render_template('etiquetas_impressao.html', imagens=imagens, modelo=modelo, origem='Acervo', cor='#4f46e5', avisos=avisos,
                           paginas=etiquetas.paginas(modelo, imagens), geo=etiquetas.geometria_folha(modelo) if modelo.e_folha else None)


@inventory_bp.route('/download_qr/<string:notebook_id>')
@permission_required('perm_cadastro')
def download_qr(notebook_id):
    modelo = etiquetas.modelo(request.args.get('modelo'))
    imagem, _ = etiquetas.renderizar(modelo, _conteudo_do_ativo(notebook_id), etiquetas.tipo_codigo(request.args.get('codigo')))
    img_io = io.BytesIO()
    imagem.save(img_io, 'PNG', dpi=(203, 203))
    img_io.seek(0)
    return send_file(img_io, as_attachment=True, download_name=f'etiqueta_{notebook_id}.png', mimetype='image/png')

@inventory_bp.route('/importar', methods=('GET', 'POST'))
@permission_required('perm_cadastro')
def importar():
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('Nenhum arquivo enviado.', 'error')
            return redirect(url_for('inventory.importar'))
        
        file = request.files['file']
        if file.filename == '':
            flash('Nenhum arquivo selecionado.', 'error')
            return redirect(url_for('inventory.importar'))
            
        if not file.filename.lower().endswith(('.xlsx', '.xls')):
            flash('Por favor, envie um arquivo Excel (.xlsx ou .xls).', 'error')
            return redirect(url_for('inventory.importar'))
            
        try:
            df = pd.read_excel(file)
            df.columns = [str(c).strip().upper() for c in df.columns]
            
            if 'ID_PATRIMONIO' not in df.columns or 'MODELO' not in df.columns:
                flash('ERRO: O Excel deve conter no mínimo as colunas "ID_PATRIMONIO" e "MODELO". Baixe a planilha de exemplo.', 'error')
                return redirect(url_for('inventory.importar'))
            
            # Força a coluna para numérico (ignora textos como 'EQ-01') e remove os vazios
            df['ID_PATRIMONIO'] = pd.to_numeric(df['ID_PATRIMONIO'], errors='coerce')
            df = df.dropna(subset=['ID_PATRIMONIO'])
            
            if df.empty:
                flash('A planilha está vazia ou os IDs não são números válidos.', 'error')
                return redirect(url_for('inventory.importar'))
            
            # Remove duplicados DENTRO da própria planilha de Excel antes de tentar salvar
            df = df.drop_duplicates(subset=['ID_PATRIMONIO'])
            
            # Formata para inteiro e preenche com zeros (Ex: 1 -> '00001')
            df['ID_PATRIMONIO'] = df['ID_PATRIMONIO'].astype(int).astype(str).str.zfill(5)
            ids_planilha = df['ID_PATRIMONIO'].tolist()
            
            existentes_query = db.session.query(Notebook.id).filter(Notebook.id.in_(ids_planilha)).all()
            existentes = [row.id for row in existentes_query]
            
            if existentes:
                flash(f'BLOQUEIO: Os seguintes equipamentos já existem no sistema: {", ".join(existentes)}. Remova-os da planilha ou continue a numeração a partir de novos IDs.', 'error')
                return redirect(url_for('inventory.importar'))
            
            usuario = session.get('username', 'Sistema')
            
            cadastrados = 0
            importados = []

            atual_max = db.session.query(db.func.max(Notebook.numero_carrinho)).scalar()
            prox_carrinho = (atual_max + 1) if atual_max else 1
            
            for index, row in df.iterrows():
                idn = str(row['ID_PATRIMONIO']).strip().upper()
                if pd.isna(row['ID_PATRIMONIO']) or not idn or idn == 'NAN': continue
                    
                tipo = str(row.get('TIPO', 'EQUIPAMENTO')).strip().upper() if pd.notna(row.get('TIPO')) else 'EQUIPAMENTO'
                modelo = str(row.get('MODELO', '')).strip().upper() if pd.notna(row.get('MODELO')) else 'NÃO INFORMADO'
                numero_serie = str(row.get('NUMERO_SERIE', '')).strip().upper() if pd.notna(row.get('NUMERO_SERIE')) else ''
                data_compra = str(row.get('DATA_COMPRA', '')).strip() if pd.notna(row.get('DATA_COMPRA')) else ''
                localizacao = str(row.get('LOCALIZACAO', '')).strip().upper() if pd.notna(row.get('LOCALIZACAO')) else ''
                observacoes = str(row.get('OBSERVACOES', '')).strip().upper() if pd.notna(row.get('OBSERVACOES')) else ''
                
                novo_notebook = Notebook(
                    id=idn, tipo=tipo, numero_carrinho=prox_carrinho, modelo=modelo,
                    numero_serie=numero_serie, data_compra=data_compra, status='Disponível',
                    localizacao=localizacao, observacoes=observacoes
                )
                db.session.add(novo_notebook)
                
                obs = f"Importação em lote (Excel). {tipo} adicionado."
                novo_historico = Historico(
                    id_etiqueta=idn, acao='Cadastro', usuario_movimentacao=usuario, 
                    responsavel='-', obs=obs
                )
                db.session.add(novo_historico)
                importados.append((novo_notebook, novo_historico))

                cadastrados += 1
                prox_carrinho += 1

            db.session.commit()
            for ativo_importado, historico_importado in importados:
                _queue_asset_sync(ativo_importado)
                _queue_history_sync(historico_importado)
            flash(f'Importação concluída com Sucesso! {cadastrados} equipamentos adicionados ao sistema.', 'success')
            return redirect(url_for('inventory.inventario'))
            
        except Exception as e:
            db.session.rollback()
            flash(f'Erro ao processar o arquivo Excel: Verifique os dados e tente novamente. (Erro técnico: {str(e)})', 'error')
            return redirect(url_for('inventory.importar'))
            
    return render_template('importar.html')

@inventory_bp.route('/download_template_excel')
@permission_required('perm_cadastro')
def download_template_excel():
    output = io.BytesIO()
    df = pd.DataFrame(columns=['ID_PATRIMONIO', 'TIPO', 'MODELO', 'NUMERO_SERIE', 'DATA_COMPRA', 'LOCALIZACAO', 'OBSERVACOES'])
    df.loc[0] = ['00001', 'NOTEBOOK', 'DELL INSPIRON', 'CN28913BR', '2024-01-15', 'ESTOQUE PRINCIPAL', 'COMPRA LOTE 2024']
    df.loc[1] = ['00002', 'TABLET', 'SAMSUNG GALAXY S6', '', '', 'ESTOQUE PRINCIPAL', '']
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Template_Importacao')
    output.seek(0)
    return send_file(output, as_attachment=True, download_name='modelo_importacao.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

def opcoes_de_cadastro():
    """Tipos e locais ja usados (sem repetir por maiuscula/minuscula), para sugerir no cadastro e evitar variacoes de escrita."""
    def distintos(coluna):
        vistos = {}
        for (valor,) in db.session.query(coluna).filter(coluna.isnot(None)).distinct().all():
            texto = str(valor).strip()
            if texto:
                vistos.setdefault(texto.upper(), texto.upper())
        return sorted(vistos.values())
    return distintos(Notebook.tipo), distintos(Notebook.localizacao)


def _data(valor):
    try:
        return datetime.fromisoformat(str(valor)) if valor else None
    except (ValueError, TypeError):
        return None


def _br(valor):
    d = _data(valor)
    return d.strftime('%d/%m/%Y %H:%M') if d else (str(valor) if valor else '')


def montar_ficha_do_ativo(notebook, chamados, logs, pecas=()):
    """Situacao atual, resumo e linha do tempo de um ativo. So le dados que ja existem (nao grava nada).

    chamados: objetos Problema; logs: linhas do Historico (mais novas primeiro); pecas: ProblemaPeca dos chamados.
    """
    agora = datetime.now()
    saidas = [l for l in logs if l.get('acao') == 'Saída/Empréstimo']
    abertos = [c for c in chamados if c.status in ('Aberto', 'Em atendimento')]

    situacao = {'icone': 'inventory_2', 'cor': 'ok', 'titulo': 'Disponível', 'detalhe': 'Guardado e pronto para uso.'}
    if notebook.status == 'Em manutenção':
        desde = _br(abertos[0].data_registro) if abertos else ''
        quem = f' (chamado #{abertos[0].id})' if abertos else ''
        situacao = {'icone': 'build', 'cor': 'aviso', 'titulo': 'Em manutenção',
                    'detalhe': (f'Desde {desde}{quem}.' if desde else 'Aguardando conserto.')}
    elif notebook.status != 'Disponível':
        ultima = saidas[0] if saidas else None
        if ultima:
            situacao = {'icone': 'person', 'cor': 'uso', 'titulo': f"Com {ultima.get('responsavel') or 'responsável não informado'}",
                        'detalhe': f"{notebook.status} desde {ultima.get('formatted_data')}."}
        else:
            situacao = {'icone': 'person', 'cor': 'uso', 'titulo': notebook.status, 'detalhe': ''}

    dias_parado = 0.0
    for c in chamados:
        ini = _data(c.data_registro)
        fim = _data(c.data_resolucao) or agora
        if ini and fim >= ini:
            dias_parado += (fim - ini).total_seconds() / 86400
    custo = sum((p.quantidade or 0) * (p.custo_unitario or 0) for p in pecas)
    resumo = {'saidas': len(saidas), 'chamados': len(chamados), 'abertos': len(abertos),
              'dias_parado': round(dias_parado, 1), 'custo_pecas': custo}

    linha = []
    for l in logs:
        linha.append({'quando': _data(l.get('data')) or datetime.min, 'texto_data': l.get('formatted_data'),
                      'icone': {'Saída/Empréstimo': 'logout', 'Devolução': 'login', 'Manutenção Concluída': 'build_circle'}.get(l.get('acao'), 'history'),
                      'titulo': l.get('acao') or '', 'detalhe': ' · '.join(x for x in (
                          l.get('responsavel') if l.get('responsavel') not in (None, '', '-') else '', l.get('obs') or '') if x),
                      'usuario': l.get('usuario_movimentacao') or ''})
    for c in chamados:
        linha.append({'quando': _data(c.data_registro) or datetime.min, 'texto_data': _br(c.data_registro), 'icone': 'support_agent',
                      'titulo': f'Chamado #{c.id} aberto', 'detalhe': ' · '.join(x for x in (c.tipo_problema or '', c.descricao or '') if x),
                      'usuario': c.responsavel or '', 'chamado_id': c.id})
        if c.data_resolucao:
            linha.append({'quando': _data(c.data_resolucao) or datetime.min, 'texto_data': _br(c.data_resolucao), 'icone': 'check_circle',
                          'titulo': f'Chamado #{c.id} resolvido', 'detalhe': c.parecer_tecnico or '', 'usuario': c.tecnico or '', 'chamado_id': c.id})
    linha.sort(key=lambda e: e['quando'], reverse=True)
    return {'situacao': situacao, 'resumo': resumo, 'linha_do_tempo': linha}


@inventory_bp.route('/historico/<string:notebook_id>')
@login_required
def historico(notebook_id):
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5)
    notebook = db.session.get(Notebook, notebook_id)
    if not notebook:
        flash('Ativo não encontrado!', 'error')
        return redirect(url_for('inventory.inventario'))

    problem_history_raw = []
    if session.get('perm_chamados'):
        problem_history_raw = Problema.query.filter_by(notebook_id=notebook_id).order_by(Problema.data_registro.desc()).all()

    # Process problem_history to safely format dates
    problem_history = []
    for prob in problem_history_raw:
        # CORREÇÃO: Constrói o dicionário manualmente em vez de usar _asdict()
        prob_dict = {
            'id': prob.id,
            'notebook_id': prob.notebook_id,
            'tipo_problema': prob.tipo_problema,
            'descricao': prob.descricao,
            'responsavel': prob.responsavel,
            'status': prob.status,
            'prioridade': prob.prioridade,
            'categoria': prob.categoria,
            'parecer_tecnico': prob.parecer_tecnico,
            'local_incidente': prob.local_incidente
        }
        data_raw = prob.data_registro
        prob_dict['formatted_data_registro'] = ''
        if data_raw:
            try:
                # Converte para string primeiro para lidar com inteiros ou outros tipos
                data_obj = datetime.fromisoformat(str(data_raw)) 
                prob_dict['formatted_data_registro'] = data_obj.strftime('%d/%m/%Y %H:%M')
            except (ValueError, TypeError):
                prob_dict['formatted_data_registro'] = str(data_raw) # Fallback to raw string
        problem_history.append(prob_dict)

    # OTIMIZAÇÃO: Seleciona apenas as colunas necessárias para o histórico geral,
    # tornando a consulta mais leve e evitando carregar o objeto inteiro.
    general_history_query = db.session.query(Historico).with_entities(
        Historico.acao, Historico.data, Historico.usuario_movimentacao, Historico.responsavel, Historico.obs
    ).filter_by(id_etiqueta=notebook_id).order_by(Historico.data.desc()).all()

    # Process general_history to safely format dates
    general_history = []
    for log in general_history_query:
        # CORREÇÃO: ._asdict() funciona aqui porque a query usa .with_entities(), que retorna namedtuples
        # No entanto, para consistência e robustez, vamos construir o dicionário manualmente.
        log_dict = {
            'acao': log.acao,
            'data': log.data,
            'usuario_movimentacao': log.usuario_movimentacao,
            'responsavel': log.responsavel,
            'obs': log.obs
        }
        data_raw = log.data
        log_dict['formatted_data'] = ''
        if data_raw:
            try:
                data_obj = datetime.fromisoformat(str(data_raw))
                log_dict['formatted_data'] = data_obj.strftime('%d/%m/%Y %H:%M')
            except (ValueError, TypeError):
                log_dict['formatted_data'] = str(data_raw) # Fallback to raw string
        general_history.append(log_dict)

    # CORREÇÃO DEFINITIVA: Formata data_cadastro para exibição no template de forma segura, lidando com int, str, ou None.
    formatted_data_cadastro = 'N/A'
    if notebook.data_cadastro:
        try:
            # Tenta converter a string ISO para datetime e formatar
            formatted_data_cadastro = datetime.fromisoformat(str(notebook.data_cadastro)).strftime('%d/%m/%Y %H:%M')
        except (ValueError, TypeError):
            # Se a conversão falhar (ex: é um inteiro, ou uma string mal formatada), apenas exibe o valor como está.
            formatted_data_cadastro = str(notebook.data_cadastro)

    pecas = []
    if problem_history_raw:
        pecas = ProblemaPeca.query.filter(ProblemaPeca.problema_id.in_([p.id for p in problem_history_raw])).all()
    ficha = montar_ficha_do_ativo(notebook, problem_history_raw, general_history, pecas)

    return render_template('historico.html', notebook=notebook, problem_history=problem_history, general_history=general_history, ficha=ficha, formatted_data_cadastro=formatted_data_cadastro)

@inventory_bp.route('/historico_geral')
@permission_required('perm_cadastro')
def historico_geral():
    if not request.args:
        data_inicio = datetime.now().strftime('%Y-%m-%d')
        data_fim = datetime.now().strftime('%Y-%m-%d')
    else:
        data_inicio = request.args.get('data_inicio', '')
        data_fim = request.args.get('data_fim', '')

    acao_filtro = request.args.get('acao', '')
    busca = request.args.get('busca', '').strip()
    
    # Auditoria: mostra TUDO o que foi feito com os equipamentos (inclusive manutenção).
    query = Historico.query

    # A data e gravada como texto ('2026-12-21 10:30:00' ou '2026-12-21T10:30:00'); comparar so o dia
    # funciona nos dois formatos.
    if data_inicio:
        try:
            datetime.strptime(data_inicio, '%Y-%m-%d')
            query = query.filter(Historico.data >= data_inicio)
        except ValueError: pass # Ignora data inválida
    if data_fim:
        try:
            dia_seguinte = (datetime.strptime(data_fim, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')
            query = query.filter(Historico.data < dia_seguinte)
        except ValueError: pass # Ignora data inválida
    if acao_filtro: query = query.filter(Historico.acao == acao_filtro)
    if busca:
        busca_like = f'%{busca}%'
        query = query.filter(or_(Historico.id_etiqueta.like(busca_like), Historico.usuario_movimentacao.like(busca_like),
                                 Historico.responsavel.like(busca_like), Historico.obs.like(busca_like)))

    registros, limite_atingido = limitar_linhas(query.order_by(Historico.data.desc()))
    history_records = montar_linhas(registros)
    acoes_db = [row.acao for row in db.session.query(Historico.acao).distinct().order_by(Historico.acao)]
    
    return render_template('historico_geral.html', history=history_records, data_inicio=data_inicio, data_fim=data_fim, filtro_acao=acao_filtro, filtro_busca=busca, acoes=acoes_db,
                           limite_atingido=limite_atingido, limite_linhas=LIMITE_LINHAS)
