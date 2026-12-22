from flask import Blueprint, current_app, render_template, request, jsonify, redirect, url_for, session, flash, g, send_file
from datetime import datetime, timedelta
from availability import filtrar_por_dias, formatar_data_hora
from functools import wraps
from sqlalchemy import func
import io
import os
import pandas as pd
from PIL import Image, ImageDraw, ImageFont # Importação mantida, mesmo que não usada neste diff
from models import db, AlmoxProduto, AlmoxMovimentacao, AlmoxEndereco, AlmoxProdutoCodigo
import etiquetas as etiquetas_motor
import produto_codigos
import estoque_indicadores
from auth import login_required, permission_required
from sync_queue import enqueue_storeroom_address, enqueue_storeroom_movement, enqueue_storeroom_product, enqueue_storeroom_product_code

storeroom_bp = Blueprint('storeroom', __name__, url_prefix='/almoxarifado')

UNIDADES = ['UN', 'CX', 'PCT', 'PAR', 'KIT', 'RESMA', 'KG', 'G', 'L', 'ML', 'M']
MOTIVOS = {
    'ENTRADA': ['Compra', 'Devolução', 'Transferência recebida', 'Ajuste de inventário', 'Outro'],
    'SAIDA': ['Consumo', 'Perda ou avaria', 'Transferência enviada', 'Descarte', 'Ajuste de inventário', 'Outro'],
}
PREFIXO_ENDERECO = 'END:'   # conteudo do QR de uma prateleira


@storeroom_bp.app_template_filter('brl')
def formato_brl(valor):
    """R$ 1.234,56"""
    try:
        texto = f'{float(valor or 0):,.2f}'
    except (TypeError, ValueError):
        texto = '0.00'
    return 'R$ ' + texto.replace(',', 'X').replace('.', ',').replace('X', '.')


def produto_ativo(produto):
    """Produtos de bancos antigos tem 'ativo' vazio: contam como ativos."""
    return produto.ativo is not False


def montar_codigo_endereco(deposito, corredor, prateleira, nivel, posicao):
    partes = [str(p).strip().upper().replace(' ', '') for p in (deposito, corredor, prateleira, nivel, posicao) if p and str(p).strip()]
    return '-'.join(partes)


def _texto(campo, maiusculo=False, limite=200):
    valor = (request.form.get(campo) or '').strip()[:limite]
    return valor.upper() if maiusculo else valor


def _inteiro_opcional(campo):
    valor = request.form.get(campo, type=int)
    return valor if valor is not None and valor >= 0 else None


def _endereco_valido(endereco_id):
    endereco = db.session.get(AlmoxEndereco, endereco_id) if endereco_id else None
    return endereco.id if endereco else None


def _queue_product_sync(product, operation='upsert'):
    try:
        enqueue_storeroom_product(product, operation)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do produto %s.', product.id)


def _queue_address_sync(address, operation='upsert'):
    try:
        enqueue_storeroom_address(address, operation)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente do endereco %s.', address.id)


def _queue_movement_sync(movement, operation='upsert'):
    try:
        enqueue_storeroom_movement(movement, operation)
    except Exception:
        current_app.logger.exception('Falha ao registrar sincronizacao pendente da movimentacao %s.', movement.id)

@storeroom_bp.route('/')
@login_required
@permission_required('perm_almoxarifado')
def dashboard():
    """Painel principal do Almoxarifado."""
    # Resumo Rápido
    ativos_ou_antigos = estoque_indicadores.ativo_ou_antigo()
    indicadores = estoque_indicadores.indicadores_gerais()
    itens_baixo_estoque = indicadores['baixos'] + indicadores['zerados']
    
    # Produtos em Baixo Estoque (Alerta Vermelho)
    alertas_estoque = AlmoxProduto.query.filter(ativos_ou_antigos, AlmoxProduto.quantidade_atual <= AlmoxProduto.estoque_minimo).order_by(AlmoxProduto.quantidade_atual.asc()).all()
    
    # Movimentações Recentes
    # CORREÇÃO: Explicitamente seleciona as colunas e trata data_movimentacao como texto
    # para evitar ValueError se houver dados corrompidos.
    from sqlalchemy import cast, Text # Importação já existe no arquivo
    movimentacoes = db.session.query(
        AlmoxMovimentacao.tipo, AlmoxMovimentacao.quantidade, AlmoxMovimentacao.usuario,
        AlmoxMovimentacao.destino_id, AlmoxMovimentacao.observacao, AlmoxMovimentacao.data_movimentacao, # Inclui data_movimentacao original
        AlmoxProduto.nome, AlmoxProduto.sku,
        cast(AlmoxMovimentacao.data_movimentacao, Text).label('data_movimentacao_raw') # Lê como texto
    ).join(AlmoxProduto, AlmoxMovimentacao.produto_id == AlmoxProduto.id).order_by(AlmoxMovimentacao.id.desc()).limit(10).all()

    # Produtos para o Autocomplete
    produtos = AlmoxProduto.query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True)).order_by(AlmoxProduto.nome.asc()).all()  # noqa: E712
    pre_selecionado = db.session.get(AlmoxProduto, request.args.get('produto', type=int) or 0)

    return render_template('storeroom/dashboard.html', motivos=MOTIVOS, pre_selecionado=pre_selecionado,
                           indicadores=indicadores, total_itens=indicadores['total_itens'],
                           itens_baixo_estoque=itens_baixo_estoque, total_skus=indicadores['total_skus'],
                           alertas_estoque=alertas_estoque, # Esta é uma lista de objetos AlmoxProduto, está correto.
                           movimentacoes=[
                               {
                                   'tipo': m.tipo, 'quantidade': m.quantidade, 'usuario': m.usuario,
                                   'destino_id': m.destino_id, 'observacao': m.observacao,
                                    'nome': m.nome, 'sku': m.sku,
                                   # Tenta formatar a data, ignorando se for inválida (ex: '7') ou se não for datetime
                                   'data_formatada': formatar_data_hora(m.data_movimentacao_raw)
                               }
                               for m in movimentacoes
                           ],
                           produtos=produtos)

@storeroom_bp.route('/produtos')
@login_required
@permission_required('perm_almoxarifado')
def listar_produtos():
    """Lista todos os produtos do Almoxarifado."""
    busca = request.args.get('busca', '').strip()
    categoria = request.args.get('categoria', '')
    situacao = request.args.get('situacao', 'ativos')   # ativos | inativos | todos
    nivel = request.args.get('estoque', '')              # zerado | baixo | ok | parado

    query = AlmoxProduto.query

    if situacao == 'inativos':
        query = query.filter(AlmoxProduto.ativo == False)  # noqa: E712
    elif situacao != 'todos':
        query = query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True))  # noqa: E712

    if busca:
        busca_like = f"%{busca}%"
        query = query.outerjoin(AlmoxEndereco, AlmoxProduto.endereco_id == AlmoxEndereco.id).filter(db.or_(
            AlmoxProduto.sku.like(busca_like), AlmoxProduto.nome.like(busca_like),
            AlmoxProduto.codigo_barras.like(busca_like), AlmoxProduto.marca.like(busca_like),
            AlmoxProduto.fornecedor.like(busca_like), AlmoxEndereco.codigo.like(busca_like)))
        
    if categoria:
        query = query.filter(AlmoxProduto.categoria == categoria)
    if nivel == 'zerado':
        query = query.filter(AlmoxProduto.quantidade_atual <= 0)
    elif nivel == 'baixo':
        query = query.filter(AlmoxProduto.quantidade_atual > 0, AlmoxProduto.quantidade_atual <= AlmoxProduto.estoque_minimo)
    elif nivel == 'ok':
        query = query.filter(AlmoxProduto.quantidade_atual > AlmoxProduto.estoque_minimo)
    elif nivel == 'parado':
        query = query.filter(AlmoxProduto.id.in_(estoque_indicadores.produtos_parados().with_entities(AlmoxProduto.id)))

    produtos = query.order_by(AlmoxProduto.nome.asc()).all()
    
    categorias_query = db.session.query(AlmoxProduto.categoria).filter(AlmoxProduto.categoria != None, AlmoxProduto.categoria != '').distinct().order_by(AlmoxProduto.categoria)
    categorias = [row.categoria for row in categorias_query]
    
    enderecos = AlmoxEndereco.query.filter(AlmoxEndereco.ativo != False).order_by(AlmoxEndereco.codigo).all()  # noqa: E712
    return render_template('storeroom/produtos.html', produtos=produtos, filtro_busca=busca, filtro_categoria=categoria,
                           categorias=categorias, filtro_situacao=situacao, filtro_estoque=nivel, unidades=UNIDADES, enderecos=enderecos,
                           situacao_de=estoque_indicadores.situacao, nivel_de=estoque_indicadores.nivel_percentual)

@storeroom_bp.route('/produtos/<int:id>')
@login_required
@permission_required('perm_almoxarifado')
def ver_produto(id):
    """Ficha do produto: saldo, cadastro, codigos de barras, consumo e cartao de estoque."""
    produto = db.session.get(AlmoxProduto, id)
    if not produto:
        flash('Produto não encontrado.', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
    linhas, truncado = estoque_indicadores.kardex(produto)
    codigo_etiqueta, origem_etiqueta = produto_codigos.codigo_de_etiqueta(produto)
    return render_template('storeroom/produto_ficha.html', produto=produto, situacao=estoque_indicadores.situacao(produto),
                           nivel=estoque_indicadores.nivel_percentual(produto), consumo=estoque_indicadores.consumo(produto),
                           kardex=[{**l, 'data': formatar_data_hora(l['mov'].data_movimentacao)} for l in linhas], kardex_truncado=truncado,
                           codigos=produto_codigos.codigos_do_produto(produto), codigo_etiqueta=codigo_etiqueta, origem_etiqueta=origem_etiqueta,
                           valor_estoque=(produto.quantidade_atual or 0) * (produto.custo_unitario or 0), unidades=UNIDADES,
                           enderecos=AlmoxEndereco.query.filter(AlmoxEndereco.ativo != False).order_by(AlmoxEndereco.codigo).all())  # noqa: E712


@storeroom_bp.route('/produtos/novo', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def novo_produto():
    """Cadastra um novo produto."""
    sku = request.form.get('sku', '').strip().upper()
    nome = request.form.get('nome', '').strip().upper()
    categoria = request.form.get('categoria', '').strip()
    estoque_minimo = request.form.get('estoque_minimo', 5, type=int)
    custo_unitario = request.form.get('custo_unitario', 0.0, type=float)
    quantidade_inicial = request.form.get('quantidade_inicial', 0, type=int)
    unidade = _texto('unidade', True, 10) or 'UN'
    if unidade not in UNIDADES:
        unidade = 'UN'

    if not sku or not nome:
        flash('SKU e Nome são obrigatórios!', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
    codigo_informado = _texto('codigo_barras', True, 40)
    dono = produto_codigos.buscar_produto(codigo_informado) if codigo_informado else None
    if dono:
        flash(f'O código de barras {codigo_informado} já pertence ao produto {dono.nome} ({dono.sku}).', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
        
    try:
        novo_produto = AlmoxProduto(
            sku=sku, nome=nome, categoria=categoria, quantidade_atual=quantidade_inicial,
            estoque_minimo=estoque_minimo, custo_unitario=custo_unitario,
            unidade=unidade, codigo_barras=_texto('codigo_barras', True, 40) or None, marca=_texto('marca', True, 80) or None,
            fornecedor=_texto('fornecedor', True, 120) or None, descricao=_texto('descricao', False, 500) or None,
            estoque_maximo=_inteiro_opcional('estoque_maximo'), ativo=True,
            endereco_id=_endereco_valido(request.form.get('endereco_id', type=int))
        )
        db.session.add(novo_produto)
        db.session.flush() # Para obter o ID do novo produto antes do commit
        
        if quantidade_inicial > 0:
            nova_movimentacao = AlmoxMovimentacao(
                produto_id=novo_produto.id, tipo='ENTRADA', quantidade=quantidade_inicial,
                usuario=session.get('username', 'Sistema'), destino_id='Estoque Inicial',
                observacao='Entrada Inicial', motivo='Estoque inicial'
            )
            db.session.add(nova_movimentacao)
            
        db.session.commit()
        _queue_product_sync(novo_produto)
        if quantidade_inicial > 0:
            _queue_movement_sync(nova_movimentacao)
        flash(f'Produto {nome} cadastrado com sucesso!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Erro ao cadastrar: Já existe um produto com o SKU {sku}.', 'danger')
        
    return redirect(url_for('storeroom.listar_produtos'))

@storeroom_bp.route('/produtos/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def editar_produto(id):
    """Edita um produto existente."""
    nome = request.form.get('nome', '').strip().upper()
    categoria = request.form.get('categoria', '').strip()
    estoque_minimo = request.form.get('estoque_minimo', 5, type=int)
    
    if not nome:
        flash('O nome do produto é obrigatório!', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
        
    produto = db.session.get(AlmoxProduto, id) # MODERNIZADO
    if produto:
        produto.nome = nome
        produto.categoria = categoria
        produto.estoque_minimo = estoque_minimo
        unidade = _texto('unidade', True, 10)
        produto.unidade = unidade if unidade in UNIDADES else (produto.unidade or 'UN')
        novo_codigo = _texto('codigo_barras', True, 40) or None
        dono = produto_codigos.buscar_produto(novo_codigo) if novo_codigo else None
        if dono and dono.id != produto.id:
            flash(f'O código de barras {novo_codigo} já pertence ao produto {dono.nome} ({dono.sku}).', 'danger')
            return redirect(url_for('storeroom.listar_produtos'))
        produto.codigo_barras = novo_codigo
        produto.marca = _texto('marca', True, 80) or None
        produto.fornecedor = _texto('fornecedor', True, 120) or None
        produto.descricao = _texto('descricao', False, 500) or None
        produto.estoque_maximo = _inteiro_opcional('estoque_maximo')
        produto.ativo = request.form.get('ativo', '1') != '0'
        produto.endereco_id = _endereco_valido(request.form.get('endereco_id', type=int))
        db.session.commit()
        _queue_product_sync(produto)
    flash(f'Produto atualizado com sucesso!', 'success')
    return redirect(url_for('storeroom.listar_produtos'))

@storeroom_bp.route('/produtos/remover/<int:id>', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def remover_produto(id):
    """Remove um produto e seu histórico de movimentações."""
    produto = db.session.get(AlmoxProduto, id) # MODERNIZADO
    if produto:
        produto_id = produto.id
        movimentacoes = AlmoxMovimentacao.query.filter_by(produto_id=id).all()
        # O SQLAlchemy cuidará da remoção em cascata se configurado, mas é mais seguro fazer manualmente para SQLite
        codigos = AlmoxProdutoCodigo.query.filter_by(produto_id=id).all()
        AlmoxMovimentacao.query.filter_by(produto_id=id).delete()
        AlmoxProdutoCodigo.query.filter_by(produto_id=id).delete()
        db.session.delete(produto)
        db.session.commit()
        for vinculo in codigos:
            try:
                enqueue_storeroom_product_code(vinculo, 'delete')
            except Exception:
                current_app.logger.exception('Falha ao registrar remocao pendente do codigo %s.', vinculo.id)
        for movimentacao in movimentacoes:
            _queue_movement_sync(movimentacao, 'delete')
        class RemovedProduct:
            id = produto_id
        _queue_product_sync(RemovedProduct(), 'delete')
        flash('Produto removido com sucesso!', 'success')
    else:
        flash('Produto não encontrado.', 'danger')
        
    return redirect(url_for('storeroom.listar_produtos'))

@storeroom_bp.route('/movimentar', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def movimentar_estoque():
    """Registra Entrada ou Saída de um produto."""
    produto_id = request.form.get('produto_id', type=int)
    busca_sku = request.form.get('busca_produto', '').strip().upper()
    tipo = request.form.get('tipo', '').upper() # 'ENTRADA' ou 'SAIDA'
    quantidade = request.form.get('quantidade', 1, type=int)
    destino_id = request.form.get('destino_id', '').strip()
    observacao = request.form.get('observacao', '').strip()
    motivo = _texto('motivo', False, 60)
    if motivo not in MOTIVOS.get(tipo, []):
        motivo = None
    documento = _texto('documento', True, 60) or None
    setor = _texto('setor', True, 80) or None

    # Suporte a Leitor de QR Code: se não preencheu o ID via Autocomplete, tenta buscar pelo SKU exato
    if not produto_id and busca_sku:
        prod = produto_codigos.buscar_produto(busca_sku)
        if prod:
            produto_id = prod.id
            
    if not produto_id or not tipo or quantidade <= 0:
        flash('Produto não encontrado ou dados inválidos.', 'danger')
        return redirect(url_for('storeroom.dashboard'))
    
    # Verifica estoque atual
    produto = db.session.get(AlmoxProduto, produto_id) # MODERNIZADO
    if not produto:
        flash('Produto não encontrado.', 'danger')
        return redirect(url_for('storeroom.dashboard'))
        
    if not produto_ativo(produto):
        flash(f'O produto {produto.nome} está inativo. Reative-o no cadastro para movimentar.', 'danger')
        return redirect(url_for('storeroom.dashboard'))

    quantidade_atual = produto.quantidade_atual

    if tipo == 'SAIDA' and quantidade > quantidade_atual:
        flash(f'Estoque insuficiente de {produto.nome}. Possui apenas {quantidade_atual} em estoque.', 'danger')
        return redirect(url_for('storeroom.dashboard'))


        
    # Calcula novo estoque
    produto.quantidade_atual = quantidade_atual + quantidade if tipo == 'ENTRADA' else quantidade_atual - quantidade
    
    # Atualiza Produto
    # Registra Movimentação
    nova_movimentacao = AlmoxMovimentacao(
        produto_id=produto_id, tipo=tipo, quantidade=quantidade,
        usuario=session.get('username', 'Sistema'), destino_id=destino_id,
        observacao=observacao, motivo=motivo, documento=documento, setor=setor
    )
    db.session.add(nova_movimentacao)
    
    db.session.commit()
    _queue_product_sync(produto)
    _queue_movement_sync(nova_movimentacao)
    flash(f'Tudo certo! A {tipo.capitalize()} de <b>{quantidade}x {produto.nome}</b> foi registrada com sucesso!', 'success')
    
    return redirect(url_for('storeroom.dashboard'))

@storeroom_bp.route('/produtos/imprimir_qr/<int:id>')
@login_required
@permission_required('perm_almoxarifado')
def imprimir_qr(id):
    """Gera uma etiqueta QR Code simples para o produto."""
    if not db.session.get(AlmoxProduto, id):
        flash('Produto não encontrado.', 'danger')
        return redirect(url_for('storeroom.listar_produtos'))
    return redirect(url_for('storeroom.etiquetas_imprimir', tipo='produto', ids=id))

@storeroom_bp.route('/relatorio_baixo_estoque')
@login_required
@permission_required('perm_almoxarifado')
def relatorio_baixo_estoque():
    """Gera um relatório em Excel dos itens em baixo estoque."""
    conn = db.engine
    query = "SELECT sku as 'SKU', nome as 'Produto', categoria as 'Categoria', quantidade_atual as 'Estoque Atual', estoque_minimo as 'Estoque Mínimo' FROM almox_produtos WHERE quantidade_atual <= estoque_minimo ORDER BY quantidade_atual ASC"
    df = pd.read_sql_query(query, conn)
    
    if df.empty:
        flash('Não há itens em baixo estoque para exportar.', 'info')
        return redirect(url_for('storeroom.dashboard'))
        
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Baixo_Estoque')
    
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f'relatorio_estoque_baixo_{datetime.now().strftime("%Y%m%d")}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@storeroom_bp.route('/exportar_estoque')
@login_required
@permission_required('perm_almoxarifado')
def exportar_estoque():
    """Gera um relatório em Excel de TODO o estoque do Almoxarifado."""
    conn = db.engine
    query = "SELECT sku as 'SKU', nome as 'Produto', categoria as 'Categoria', quantidade_atual as 'Estoque Atual', estoque_minimo as 'Estoque Mínimo', custo_unitario as 'Custo Unitário (R$)' FROM almox_produtos ORDER BY nome ASC"
    df = pd.read_sql_query(query, conn)
    
    if df.empty:
        flash('Não há itens no estoque para exportar.', 'info')
        return redirect(url_for('storeroom.listar_produtos'))
        
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Estoque_Completo')
    
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f'relatorio_estoque_completo_{datetime.now().strftime("%Y%m%d")}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@storeroom_bp.route('/importar', methods=('GET', 'POST'))
@login_required
@permission_required('perm_almoxarifado')
def importar():
    """Importação em massa de produtos para o almoxarifado via Excel."""
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('Nenhum arquivo enviado.', 'danger')
            return redirect(url_for('storeroom.importar'))
        
        file = request.files['file']
        if file.filename == '':
            flash('Nenhum arquivo selecionado.', 'danger')
            return redirect(url_for('storeroom.importar'))
            
        if not file.filename.endswith(('.xlsx', '.xls')):
            flash('Por favor, envie um arquivo Excel (.xlsx ou .xls).', 'danger')
            return redirect(url_for('storeroom.importar'))
            
        try:
            df = pd.read_excel(file)
            df.columns = [str(c).strip().upper() for c in df.columns]
            
            required_cols = ['SKU', 'NOME']
            for col in required_cols:
                if col not in df.columns:
                    flash(f'ERRO: O Excel deve conter no mínimo as colunas {required_cols}. Baixe a planilha de exemplo.', 'danger')
                    return redirect(url_for('storeroom.importar'))
            
            # Remove linhas sem SKU ou Nome
            df = df.dropna(subset=['SKU', 'NOME'])
            
            if df.empty:
                flash('A planilha está vazia ou não contém SKUs/Nomes válidos.', 'danger')
                return redirect(url_for('storeroom.importar'))
            
            # Remove duplicados dentro da planilha
            df = df.drop_duplicates(subset=['SKU'])
            
            # Verifica existentes no banco
            skus_planilha = [str(x).strip().upper() for x in df['SKU'].tolist()]
            existentes_query = db.session.query(AlmoxProduto.sku).filter(AlmoxProduto.sku.in_(skus_planilha)).all()
            existentes = [row.sku for row in existentes_query]
            if existentes:
                flash(f'BLOQUEIO: Os seguintes SKUs já existem no sistema: {", ".join(existentes[:5])}... Remova-os da planilha para importar os novos.', 'danger')
                return redirect(url_for('storeroom.importar'))

            usuario = session.get('username', 'Sistema')
            cadastrados = 0
            produtos_importados = []
            movimentacoes_importadas = []
            
            for index, row in df.iterrows():
                sku = str(row['SKU']).strip().upper()
                nome = str(row['NOME']).strip().upper()
                categoria = str(row.get('CATEGORIA', 'OUTROS')).strip() if pd.notna(row.get('CATEGORIA')) else 'OUTROS'
                
                qtd_inicial = 0
                if 'QUANTIDADE_INICIAL' in df.columns and pd.notna(row['QUANTIDADE_INICIAL']):
                    try: qtd_inicial = int(row['QUANTIDADE_INICIAL'])
                    except: pass
                    
                est_minimo = 5
                if 'ESTOQUE_MINIMO' in df.columns and pd.notna(row['ESTOQUE_MINIMO']):
                    try: est_minimo = int(row['ESTOQUE_MINIMO'])
                    except: pass
                    
                custo = 0.0
                if 'CUSTO_UNITARIO' in df.columns and pd.notna(row['CUSTO_UNITARIO']):
                    try: custo = float(row['CUSTO_UNITARIO'])
                    except: pass

                novo_produto = AlmoxProduto(
                    sku=sku, nome=nome, categoria=categoria, quantidade_atual=qtd_inicial,
                    estoque_minimo=est_minimo, custo_unitario=custo
                )
                db.session.add(novo_produto)
                db.session.flush()
                produtos_importados.append(novo_produto)
                
                if qtd_inicial > 0:
                    nova_movimentacao = AlmoxMovimentacao(produto_id=novo_produto.id, tipo='ENTRADA', quantidade=qtd_inicial,
                                                        usuario=usuario, destino_id='Estoque Inicial Lote', observacao='Importação em Lote')
                    db.session.add(nova_movimentacao)
                    movimentacoes_importadas.append(nova_movimentacao)
                
                cadastrados += 1
            
            db.session.commit()
            for produto in produtos_importados:
                _queue_product_sync(produto)
            for movimentacao in movimentacoes_importadas:
                _queue_movement_sync(movimentacao)
            flash(f'Importação concluída com Sucesso! {cadastrados} produtos adicionados ao catálogo.', 'success')
            return redirect(url_for('storeroom.listar_produtos'))
            
        except Exception as e:
            flash(f'Erro ao processar o arquivo Excel: {str(e)}', 'danger')
            return redirect(url_for('storeroom.importar'))
            
    return render_template('storeroom/importar.html')

@storeroom_bp.route('/download_template_excel')
@login_required
@permission_required('perm_almoxarifado')
def download_template_excel():
    output = io.BytesIO()
    df = pd.DataFrame(columns=['SKU', 'NOME', 'CATEGORIA', 'QUANTIDADE_INICIAL', 'ESTOQUE_MINIMO'])
    df.loc[0] = ['CABO-HDMI-2M', 'CABO HDMI 2 METROS', 'Cabos', 50, 10]
    df.loc[1] = ['MSE-DELL-USB', 'MOUSE DELL USB', 'Periféricos', 30, 5]
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Template_Almoxarifado')
    output.seek(0)
    return send_file(output, as_attachment=True, download_name='modelo_importacao_almoxarifado.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@storeroom_bp.route('/historico')
@login_required
@permission_required('perm_almoxarifado')
def historico():
    """Tela dedicada de histórico com filtros."""
    # Captura os filtros. Se for o primeiro acesso à tela (sem parâmetros), adota a data atual como padrão.
    if not request.args:
        data_inicio = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d')
        data_fim = datetime.now().strftime('%Y-%m-%d')
    else:
        data_inicio = request.args.get('data_inicio', '')
        data_fim = request.args.get('data_fim', '')

    tipo = request.args.get('tipo', '')
    busca = request.args.get('busca', '').strip()
    
    query = db.session.query(AlmoxMovimentacao, AlmoxProduto.nome, AlmoxProduto.sku).join(
        AlmoxProduto, AlmoxMovimentacao.produto_id == AlmoxProduto.id # Esta linha está correta
    )
    
    query = filtrar_por_dias(query, AlmoxMovimentacao.data_movimentacao, data_inicio, data_fim)


    if tipo:
        query = query.filter(AlmoxMovimentacao.tipo == tipo)
        
    if busca:
        busca_like = f"%{busca}%"
        query = query.filter(db.or_(AlmoxProduto.nome.like(busca_like), AlmoxProduto.sku.like(busca_like), AlmoxMovimentacao.usuario.like(busca_like), AlmoxMovimentacao.destino_id.like(busca_like), AlmoxMovimentacao.documento.like(busca_like), AlmoxMovimentacao.setor.like(busca_like), AlmoxMovimentacao.motivo.like(busca_like)))
        
    resumo = estoque_indicadores.resumo_movimentacoes(query)
    movimentacoes = query.order_by(AlmoxMovimentacao.id.desc()).limit(500).all()

    # Processa as movimentações para formatar a data de forma segura
    movimentacoes_processadas = [] # CORREÇÃO: Garante que esta lista seja sempre definida
    for mov, nome, sku in movimentacoes: # mov é um objeto AlmoxMovimentacao, nome e sku são strings
        mov_dict = {
            'id': mov.id,
            'produto_id': mov.produto_id,
            'tipo': mov.tipo,
            'quantidade': mov.quantidade,
            'usuario': mov.usuario,
            'destino_id': mov.destino_id,
            'observacao': mov.observacao,
            'motivo': mov.motivo, 'documento': mov.documento, 'setor': mov.setor,
            'nome_produto': nome,
            'sku_produto': sku,
            'data_formatada': formatar_data_hora(mov.data_movimentacao)
        }
        movimentacoes_processadas.append(mov_dict) # CORREÇÃO: Adiciona o dicionário processado

    # CORREÇÃO: Categorias para o filtro
    categorias_query = db.session.query(AlmoxProduto.categoria).filter(AlmoxProduto.categoria != None, AlmoxProduto.categoria != '').distinct().order_by(AlmoxProduto.categoria)
    categorias = [row.categoria for row in categorias_query]

    return render_template('storeroom/historico.html', 
                           movimentacoes=movimentacoes_processadas,
                           data_inicio=data_inicio, 
                           data_fim=data_fim, 
                           filtro_tipo=tipo, 
                           filtro_busca=busca, resumo=resumo,
                           categorias=categorias) # CORREÇÃO: Passa categorias para o template


# ---------------------------------------------------------------------------
# Endereços (localização física)
# ---------------------------------------------------------------------------
def _ler_endereco_do_formulario():
    deposito = _texto('deposito', True, 20)
    corredor = _texto('corredor', True, 20)
    prateleira = _texto('prateleira', True, 20)
    nivel = _texto('nivel', True, 20)
    posicao = _texto('posicao', True, 20)
    codigo = montar_codigo_endereco(deposito, corredor, prateleira, nivel, posicao)
    return codigo, dict(deposito=deposito or None, corredor=corredor or None, prateleira=prateleira or None,
                        nivel=nivel or None, posicao=posicao or None, descricao=_texto('descricao', False, 120) or None)


@storeroom_bp.route('/enderecos')
@login_required
@permission_required('perm_almoxarifado')
def enderecos():
    """Cadastro dos locais físicos do almoxarifado."""
    busca = request.args.get('busca', '').strip()
    query = AlmoxEndereco.query
    if busca:
        query = query.filter(db.or_(AlmoxEndereco.codigo.like(f'%{busca}%'), AlmoxEndereco.descricao.like(f'%{busca}%')))
    lista = query.order_by(AlmoxEndereco.codigo).all()
    contagem = dict(db.session.query(AlmoxProduto.endereco_id, func.count(AlmoxProduto.id)).filter(
        AlmoxProduto.endereco_id.isnot(None)).group_by(AlmoxProduto.endereco_id).all())
    return render_template('storeroom/enderecos.html', enderecos=lista, contagem=contagem, filtro_busca=busca)


@storeroom_bp.route('/enderecos/novo', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def novo_endereco():
    codigo, campos = _ler_endereco_do_formulario()
    if not codigo:
        flash('Informe ao menos uma parte do endereço (depósito, corredor, prateleira, nível ou posição).', 'danger')
    elif AlmoxEndereco.query.filter_by(codigo=codigo).first():
        flash(f'Já existe o endereço {codigo}.', 'danger')
    else:
        endereco = AlmoxEndereco(codigo=codigo, ativo=True, **campos)
        db.session.add(endereco)
        db.session.commit()
        _queue_address_sync(endereco)
        flash(f'Endereço {codigo} cadastrado.', 'success')
    return redirect(url_for('storeroom.enderecos'))


@storeroom_bp.route('/enderecos/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('perm_almoxarifado')
def editar_endereco(id):
    endereco = db.session.get(AlmoxEndereco, id)
    if not endereco:
        flash('Endereço não encontrado.', 'danger')
        return redirect(url_for('storeroom.enderecos'))
    codigo, campos = _ler_endereco_do_formulario()
    outro = AlmoxEndereco.query.filter(AlmoxEndereco.codigo == codigo, AlmoxEndereco.id != id).first() if codigo else None
    if not codigo or outro:
        flash('Endereço vazio ou já existente.', 'danger')
        return redirect(url_for('storeroom.enderecos'))
    endereco.codigo = codigo
    for chave, valor in campos.items():
        setattr(endereco, chave, valor)
    endereco.ativo = request.form.get('ativo', '1') != '0'
    db.session.commit()
    _queue_address_sync(endereco)
    flash(f'Endereço {codigo} atualizado.', 'success')
    return redirect(url_for('storeroom.enderecos'))


@storeroom_bp.route('/enderecos/<int:id>')
@login_required
@permission_required('perm_almoxarifado')
def ver_endereco(id):
    """Tela aberta ao ler o QR da prateleira: o que deve estar naquele endereço."""
    endereco = db.session.get(AlmoxEndereco, id)
    if not endereco:
        flash('Endereço não encontrado.', 'danger')
        return redirect(url_for('storeroom.enderecos'))
    produtos = AlmoxProduto.query.filter_by(endereco_id=id).order_by(AlmoxProduto.nome).all()
    return render_template('storeroom/endereco_detalhe.html', endereco=endereco, produtos=produtos)


@storeroom_bp.route('/ler')
@login_required
@permission_required('perm_almoxarifado')
def ler_codigo():
    """Resolve o que foi lido (QR ou código de barras): produto -> movimentar; endereço -> conteúdo da prateleira."""
    codigo = (request.args.get('codigo') or '').strip()
    if not codigo:
        return redirect(url_for('storeroom.dashboard'))
    if codigo.upper().startswith(PREFIXO_ENDERECO):
        endereco = AlmoxEndereco.query.filter_by(codigo=codigo[len(PREFIXO_ENDERECO):].strip().upper()).first()
        if endereco:
            return redirect(url_for('storeroom.ver_endereco', id=endereco.id))
    produto = produto_codigos.buscar_produto(codigo)
    if produto:
        return redirect(url_for('storeroom.dashboard', produto=produto.id))
    endereco = AlmoxEndereco.query.filter_by(codigo=codigo.upper()).first()
    if endereco:
        return redirect(url_for('storeroom.ver_endereco', id=endereco.id))
    ativo = produto_codigos.ativo_do_acervo(codigo)
    if ativo:
        flash(f'O código lido é do equipamento {ativo.id} ({ativo.tipo or "Equipamento"}) do Acervo, não um produto do almoxarifado.', 'warning')
        return redirect(url_for('storeroom.dashboard'))
    flash(f'Nada encontrado para o código lido: {codigo[:60]}', 'warning')
    return redirect(url_for('storeroom.dashboard'))


# ---------------------------------------------------------------------------
# Etiquetas
# ---------------------------------------------------------------------------
@storeroom_bp.route('/etiquetas')
@login_required
@permission_required('perm_almoxarifado')
def etiquetas():
    """Central de etiquetas: escolhe itens (com quantidade de cada um), modelo e tipo de código, com prévia real."""
    produtos = AlmoxProduto.query.filter(db.or_(AlmoxProduto.ativo.is_(None), AlmoxProduto.ativo == True)).order_by(AlmoxProduto.nome).all()  # noqa: E712
    previsao = {i: (c, o) for i, (c, o) in produto_codigos.codigos_de_etiqueta_em_lote(produtos).items()}
    pre = {int(i) for i in (request.args.get('ids') or '').split(',') if i.strip().isdigit()}
    return render_template('storeroom/etiquetas.html', produtos=produtos, previsao=previsao, pre_selecionados=pre,
                           modelos=etiquetas_motor.MODELOS, tipos_codigo=etiquetas_motor.TIPOS_CODIGO, modelo_padrao=etiquetas_motor.PADRAO,
                           categorias=sorted({p.categoria for p in produtos if p.categoria}),
                           enderecos=AlmoxEndereco.query.order_by(AlmoxEndereco.codigo).all(),
                           tipo=request.args.get('tipo', 'produto'))


def _itens_da_fila():
    """Fila de impressão: `itens=12:3,15:1` (id:quantidade). Também aceita `ids=1,2` com `copias=`."""
    fila = []
    for parte in (request.args.get('itens') or '').split(',')[:500]:
        i, _, q = parte.partition(':')
        if i.strip().isdigit():
            fila.append((int(i), max(1, min(int(q) if q.strip().isdigit() else 1, 500))))
    if not fila:
        copias = max(1, min(request.args.get('copias', 1, type=int) or 1, 50))
        fila = [(int(i), copias) for i in (request.args.get('ids') or '').split(',')[:500] if i.strip().isdigit()]
    return fila


def _conteudo_item(tipo, registro_id):
    if tipo == 'endereco':
        e = db.session.get(AlmoxEndereco, registro_id)
        return etiquetas_motor.conteudo_endereco(e, PREFIXO_ENDERECO) if e else None
    p = db.session.get(AlmoxProduto, registro_id)
    if not p:
        return None
    return etiquetas_motor.conteudo_produto(p, produto_codigos.codigo_de_etiqueta(p)[0])


@storeroom_bp.route('/etiquetas/previa')
@login_required
@permission_required('perm_almoxarifado')
def etiquetas_previa():
    """Imagem real (PNG) de uma etiqueta, para a prévia da tela."""
    tipo = 'endereco' if request.args.get('tipo') == 'endereco' else 'produto'
    conteudo = _conteudo_item(tipo, request.args.get('id', type=int) or 0)
    if not conteudo:
        return ('', 404)
    imagem, usado = etiquetas_motor.renderizar(etiquetas_motor.modelo(request.args.get('modelo')), conteudo, etiquetas_motor.tipo_codigo(request.args.get('codigo')))
    buf = io.BytesIO()
    imagem.save(buf, 'PNG')
    resposta = current_app.response_class(buf.getvalue(), mimetype='image/png')
    resposta.headers['X-Codigo-Usado'] = usado
    resposta.headers['Cache-Control'] = 'no-store'
    return resposta


@storeroom_bp.route('/etiquetas/imprimir')
@login_required
@permission_required('perm_almoxarifado')
def etiquetas_imprimir():
    tipo = 'endereco' if request.args.get('tipo') == 'endereco' else 'produto'
    modelo = etiquetas_motor.modelo(request.args.get('modelo'))
    pedido = etiquetas_motor.tipo_codigo(request.args.get('codigo'))
    fila = _itens_da_fila()
    imagens, trocados, gravou = [], [], False
    for registro_id, copias in fila:
        if tipo == 'produto':
            produto = db.session.get(AlmoxProduto, registro_id)
            if produto and produto_codigos.codigo_de_etiqueta(produto)[1] == produto_codigos.INTERNO:
                vinculo, criado = produto_codigos.garantir_codigo_interno(produto, session.get('username'))   # o codigo impresso fica registrado
                if criado:
                    gravou = True
                    db.session.commit()
                    try:
                        enqueue_storeroom_product_code(vinculo)
                    except Exception:
                        current_app.logger.exception('Falha ao registrar sincronizacao pendente do codigo %s.', vinculo.id)
        conteudo = _conteudo_item(tipo, registro_id)
        if not conteudo:
            continue
        imagem, usado = etiquetas_motor.renderizar(modelo, conteudo, pedido)
        if usado != pedido:
            trocados.append(conteudo.get('codigo') or conteudo.get('destaque') or '')
        imagens.extend([etiquetas_motor.para_data_uri(imagem)] * copias)
    if not imagens:
        flash('Selecione ao menos um item para imprimir as etiquetas.', 'warning')
        return redirect(url_for('storeroom.etiquetas', tipo=tipo))
    avisos = []
    if trocados:
        avisos.append('Neste modelo, %d etiqueta(s) não comportam o código escolhido com legibilidade e saíram com o código que cabe (ex.: %s). '
                      'Para usar barras ou os dois, escolha um modelo maior.' % (len(trocados), ', '.join(trocados[:3])))
    return render_template('etiquetas_impressao.html', imagens=imagens, modelo=modelo, origem='Almoxarifado', cor='#f43f5e', avisos=avisos,
                           paginas=etiquetas_motor.paginas(modelo, imagens), geo=etiquetas_motor.geometria_folha(modelo) if modelo.e_folha else None)
