from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, g, current_app, jsonify
from werkzeug.security import generate_password_hash
from datetime import datetime, timedelta
import pandas as pd
import io
import os
import uuid
import sqlite3
import tempfile
import sys
from PIL import Image

from models import db, Usuario, ConfiguracaoSistema, Historico
from auth import login_required, permission_required
from auditoria import registrar_evento_sistema, mascarar
from sync_queue import enqueue_user, enqueue_history, enqueue_config

settings_bp = Blueprint('settings', __name__)

PERMISSOES = ('perm_movimentacao', 'perm_cadastro', 'perm_config', 'perm_kiosk',
              'perm_chamados', 'perm_ajuda', 'perm_almoxarifado')
TAMANHO_MIN_SENHA = 4
PRAZOS_HISTORICO = (30, 60, 90, 180, 365)


_NOMES_PERMISSAO = (('perm_movimentacao', 'movimentação'), ('perm_cadastro', 'cadastro'), ('perm_config', 'administrador'),
                    ('perm_kiosk', 'totem'), ('perm_chamados', 'chamados'), ('perm_ajuda', 'ajuda'), ('perm_almoxarifado', 'almoxarifado'))


def _permissoes_texto(usuario):
    ativas = [nome for campo, nome in _NOMES_PERMISSAO if getattr(usuario, campo, False)]
    return ', '.join(ativas) if ativas else 'nenhuma'


def _outros_admins(excluir_id):
    """Quantos administradores (perm_config) existem além do usuário informado."""
    return Usuario.query.filter(Usuario.perm_config.is_(True), Usuario.id != excluir_id).count()


def _eh_o_proprio(user_id):
    return str(session.get('user_id')) == str(user_id)

if getattr(sys, 'frozen', False):
    basedir = os.path.dirname(sys.executable)
else:
    basedir = os.path.abspath(os.path.dirname(__file__))

@settings_bp.route('/configuracoes', methods=['GET', 'POST'])
@permission_required('perm_config')
def configuracoes():
    users = Usuario.query.order_by(Usuario.username.asc()).all()

    # --- NOVO: Obtém IP da máquina e Lê o Log ---
    # CORREÇÃO: Usa a mesma função de ID da tela de ativação para consistência.
    from utils import obter_ip_local
    meu_ip = obter_ip_local()
    url_acesso = f"https://{meu_ip}:8080"

    log_path = os.path.join(basedir, 'sistema_erros.log')
    if os.path.exists(log_path):
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            log_content = "".join(f.readlines()[-100:]) # Pega as últimas 100 linhas para não travar
    else:
        log_content = "Nenhum log de inicialização encontrado ainda."

    config_iot = db.session.get(ConfiguracaoSistema, 'porta_serial_iot')
    porta_serial_iot = config_iot.valor if config_iot else ''

    # g.license_status e g.days_left são definidos no before_request do app.py
    colegio_id = os.environ.get('COLEGIO_ID', 'Não ativado')
    serial_pdv = os.environ.get('PDV_SERIAL', 'Não ativado')

    try:
        import email_cupom
    except ImportError:  # pacote sem o modulo de e-mail: a secao fica apenas desativada
        email_cupom = None

    def _cfg(chave):
        item = db.session.get(ConfiguracaoSistema, chave)
        return item.valor if item and item.valor is not None else ''

    return render_template(
        'configuracoes.html',
        users=users,
        email_disponivel=email_cupom is not None,
        email_cupom_ativo=bool(email_cupom) and _cfg(email_cupom.CHAVE_ATIVO) == '1',
        email_nome_remetente=_cfg(email_cupom.CHAVE_NOME) if email_cupom else '',
        email_responder_para=_cfg(email_cupom.CHAVE_RESPONDER) if email_cupom else '',
        status=g.license_status,
        days=g.days_left,
        url_acesso=url_acesso,
        log_content=log_content,
        modules=g.modules,
        porta_serial_iot=porta_serial_iot,
        colegio_id=colegio_id,
        serial_pdv=serial_pdv,
    )

@settings_bp.route('/configuracoes/salvar_iot', methods=['POST'])
@permission_required('perm_config')
def salvar_iot():
    porta = request.form.get('porta_serial_iot', '').strip()
    if not porta:
        # Campo vazio = deixar a deteccao automatica da fechadura trabalhar sozinha.
        config = db.session.get(ConfiguracaoSistema, 'porta_serial_iot')
        if config:
            db.session.delete(config)
            db.session.commit()
            registrar_evento_sistema('Configuração alterada', 'Porta da fechadura: manual removida (detecção automática).')
        flash('Porta manual removida: o sistema vai encontrar a fechadura sozinho.', 'success')
        return redirect(url_for('settings.configuracoes'))

    config = db.session.get(ConfiguracaoSistema, 'porta_serial_iot') or ConfiguracaoSistema(chave='porta_serial_iot')
    antes = config.valor
    config.valor = porta
    db.session.add(config)
    db.session.commit()
    registrar_evento_sistema('Configuração alterada', f"Porta da fechadura: '{mascarar('porta', antes)}' para '{porta}'.")
    flash(f'Porta USB do ESP32 salva: {porta}.', 'success')
    return redirect(url_for('settings.configuracoes'))

@settings_bp.route('/configuracoes/salvar_email', methods=['POST'])
@permission_required('perm_config')
def salvar_email():
    """Opcoes do e-mail do cupom. Nenhuma chave/senha e guardada aqui: o envio usa a Edge Function."""
    try:
        import email_cupom
    except ImportError:
        flash('Este pacote não inclui o envio de e-mail do cupom.', 'error')
        return redirect(url_for('settings.configuracoes'))
    ativo = '1' if request.form.get('email_cupom_ativo') else '0'
    nome = email_cupom.limpar_nome(request.form.get('email_nome_remetente', ''))
    responder = (request.form.get('email_responder_para') or '').strip()
    if responder and not email_cupom.email_valido(responder):
        flash('O e-mail para respostas parece inválido. Confira e tente de novo.', 'error')
        return redirect(url_for('settings.configuracoes'))

    alteracoes = []
    for chave, valor in (
        (email_cupom.CHAVE_ATIVO, ativo),
        (email_cupom.CHAVE_NOME, nome),
        (email_cupom.CHAVE_RESPONDER, responder),
    ):
        config = db.session.get(ConfiguracaoSistema, chave) or ConfiguracaoSistema(chave=chave)
        if (config.valor or '') != valor:
            alteracoes.append(f"{chave}: '{mascarar(chave, config.valor)}' para '{mascarar(chave, valor)}'")
        config.valor = valor
        db.session.add(config)
    db.session.commit()
    if alteracoes:
        registrar_evento_sistema('Configuração alterada', 'E-mail do cupom. ' + '; '.join(alteracoes))
    for chave in (email_cupom.CHAVE_ATIVO, email_cupom.CHAVE_NOME, email_cupom.CHAVE_RESPONDER):
        try:
            enqueue_config(chave, db.session.get(ConfiguracaoSistema, chave).valor)
        except Exception:
            current_app.logger.exception('Falha ao enfileirar a configuracao %s para o backup.', chave)
    flash('Configuração de e-mail do cupom salva.', 'success')
    return redirect(url_for('settings.configuracoes'))

@settings_bp.route('/configuracoes/fixar_totem', methods=['POST'])
@permission_required('perm_config')
def fixar_totem():
    """Fixa ou solta o modo Totem (Kiosk). Fixado: a máquina abre direto na tela /kiosk, em
    tela cheia travada (sem barra de endereço), inclusive depois de reiniciar o sistema.
    Solto: abre o dashboard normal. A ação é explícita ('fixar' ou 'soltar'), nunca alterna."""
    acao = (request.form.get('acao') or (request.get_json(silent=True) or {}).get('acao') or '').strip().lower()
    if acao not in ('fixar', 'soltar'):
        return jsonify({'ok': False, 'mensagem': 'Ação inválida.'}), 400
    fixar = acao == 'fixar'

    config = db.session.get(ConfiguracaoSistema, 'totem_fixado') or ConfiguracaoSistema(chave='totem_fixado')
    config.valor = '1' if fixar else '0'
    db.session.add(config)
    db.session.commit()
    registrar_evento_sistema('Configuração alterada', 'Modo Totem ' + ('fixado.' if fixar else 'solto.'))
    try:
        enqueue_config('totem_fixado', config.valor)
    except Exception:
        current_app.logger.exception('Falha ao enfileirar a configuracao totem_fixado para o backup.')

    import threading
    import time as _time
    from navegador_totem import abrir_chrome

    logger = current_app.logger  # current_app nao existe dentro da thread
    from entrada_totem import emitir
    bilhete = emitir(session)  # o Chrome do totem entra com a sessao do administrador, sem pedir senha

    def _reabrir():
        # Espera a resposta chegar a tela antes de fechar o Chrome que fez o pedido. Fecha SO o Chrome
        # do totem (nunca o pessoal) e reabre com a confianca no certificado local, igual a inicializacao.
        _time.sleep(1.5)
        try:
            abrir_chrome(fixar, os.path.join(basedir, 'cert_secure.pem'), log=logger.warning, bilhete=bilhete)
        except Exception:
            logger.exception('Falha ao relancar o Chrome apos alterar o modo Totem.')

    threading.Thread(target=_reabrir, daemon=True).start()

    return jsonify({
        'ok': True,
        'fixado': fixar,
        'mensagem': ('Modo Totem FIXADO. O Chrome será reaberto em tela cheia travada.' if fixar
                     else 'Modo Totem SOLTO. O sistema volta ao dashboard normal.'),
    })

@settings_bp.route('/configuracoes/add_user', methods=['GET', 'POST'])
@permission_required('perm_config')
def add_user():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        if not username:
            flash('Informe o nome de usuário.', 'error')
            return render_template('add_user.html')
        if len(password) < TAMANHO_MIN_SENHA:
            flash(f'A senha precisa ter pelo menos {TAMANHO_MIN_SENHA} caracteres.', 'error')
            return render_template('add_user.html')
        if Usuario.query.filter(db.func.lower(Usuario.username) == username.lower()).first():
            flash(f'Já existe um usuário chamado "{username}". Escolha outro nome.', 'error')
            return render_template('add_user.html')
        perm_movimentacao = 1 if 'perm_movimentacao' in request.form else 0
        perm_cadastro = 1 if 'perm_cadastro' in request.form else 0
        perm_config = 1 if 'perm_config' in request.form else 0
        perm_kiosk = 1 if 'perm_kiosk' in request.form else 0
        perm_chamados = 1 if 'perm_chamados' in request.form else 0
        perm_ajuda = 1 if 'perm_ajuda' in request.form else 0
        perm_almoxarifado = 1 if 'perm_almoxarifado' in request.form else 0

        novo_usuario = Usuario(
            username=username,
            password=generate_password_hash(password),
            perm_movimentacao=bool(perm_movimentacao),
            perm_cadastro=bool(perm_cadastro),
            perm_config=bool(perm_config),
            perm_kiosk=bool(perm_kiosk),
            perm_chamados=bool(perm_chamados),
            perm_ajuda=bool(perm_ajuda),
            perm_almoxarifado=bool(perm_almoxarifado)
        )
        db.session.add(novo_usuario)
        db.session.commit()
        try:
            enqueue_user(novo_usuario, "upsert")
        except Exception:
            pass
        registrar_evento_sistema('Usuário criado', f"Usuário '{username}' criado. Permissões: {_permissoes_texto(novo_usuario)}.")
        flash(f'Usuário {username} criado!', 'success')
        return redirect(url_for('settings.configuracoes'))
    return render_template('add_user.html')

@settings_bp.route('/configuracoes/edit_user/<int:user_id>', methods=['GET', 'POST'])
@permission_required('perm_config')
def edit_user(user_id):
    user = Usuario.query.get_or_404(user_id)
    if request.method == 'POST':
        password = request.form.get('password')
        perm_movimentacao = 1 if 'perm_movimentacao' in request.form else 0
        perm_cadastro = 1 if 'perm_cadastro' in request.form else 0
        perm_config = 1 if 'perm_config' in request.form else 0
        perm_kiosk = 1 if 'perm_kiosk' in request.form else 0
        perm_chamados = 1 if 'perm_chamados' in request.form else 0
        perm_ajuda = 1 if 'perm_ajuda' in request.form else 0
        perm_almoxarifado = 1 if 'perm_almoxarifado' in request.form else 0
        if password and len(password) < TAMANHO_MIN_SENHA:
            flash(f'A senha precisa ter pelo menos {TAMANHO_MIN_SENHA} caracteres.', 'error')
            return render_template('edit_user.html', user=user)
        if user.perm_config and not perm_config:
            if _eh_o_proprio(user.id):
                flash('Você não pode retirar o seu próprio acesso de administrador. Peça a outro administrador.', 'error')
                return render_template('edit_user.html', user=user)
            if _outros_admins(user.id) == 0:
                flash('O sistema precisa ter pelo menos um administrador. Dê a permissão a outro usuário antes.', 'error')
                return render_template('edit_user.html', user=user)
        permissoes_antes = _permissoes_texto(user)
        if password:
            user.password = generate_password_hash(password)
        user.perm_movimentacao = bool(perm_movimentacao)
        user.perm_cadastro = bool(perm_cadastro)
        user.perm_config = bool(perm_config)
        user.perm_kiosk = bool(perm_kiosk)
        user.perm_chamados = bool(perm_chamados)
        user.perm_ajuda = bool(perm_ajuda)
        user.perm_almoxarifado = bool(perm_almoxarifado)
        db.session.commit()
        try:
            enqueue_user(user, "upsert")
        except Exception:
            pass
        depois = _permissoes_texto(user)
        partes = []
        if permissoes_antes != depois:
            partes.append(f'permissões de [{permissoes_antes}] para [{depois}]')
        if password:
            partes.append('senha alterada')
        registrar_evento_sistema('Usuário alterado', f"Usuário '{user.username}': " + ('; '.join(partes) if partes else 'salvo sem mudanças.'))
        flash(f'Usuário atualizado!', 'success')
        return redirect(url_for('settings.configuracoes'))
    return render_template('edit_user.html', user=user)

@settings_bp.route('/configuracoes/remove_user/<int:user_id>', methods=['POST'])
@permission_required('perm_config')
def remove_user(user_id):
    if _eh_o_proprio(user_id):
        flash('Você não pode remover o próprio usuário enquanto está logado.', 'error')
        return redirect(url_for('settings.configuracoes'))
    user = db.session.get(Usuario, user_id) # MODERNIZADO
    if user and user.perm_config and _outros_admins(user.id) == 0:
        flash('O sistema precisa ter pelo menos um administrador. Este é o último.', 'error')
        return redirect(url_for('settings.configuracoes'))
    if user:
        try:
            enqueue_user(user, "delete")
        except Exception:
            pass
        nome_removido = user.username
        db.session.delete(user)
        db.session.commit()
        registrar_evento_sistema('Usuário removido', f"Usuário '{nome_removido}' removido.")
    flash('Usuário removido.', 'success')
    return redirect(url_for('settings.configuracoes'))

@settings_bp.route('/configuracoes/cleanup_history', methods=['POST'])
@permission_required('perm_config')
def cleanup_history():
    try:
        dias = int(request.form.get('dias', 90))
    except (TypeError, ValueError):
        dias = 90
    if dias not in PRAZOS_HISTORICO:
        flash('Prazo inválido. Escolha uma das opções da lista.', 'error')
        return redirect(url_for('settings.configuracoes'))

    # A data do histórico é guardada como texto (AAAA-MM-DD...); compara só pelo dia, sem apagar o dia limite.
    data_limite = (datetime.now() - timedelta(days=dias)).strftime('%Y-%m-%d')
    delete_q = Historico.__table__.delete().where(Historico.data < data_limite)
    result = db.session.execute(delete_q)

    # Deixa registrado quem limpou, quando e quanto (a nuvem não é alterada).
    registro = Historico(
        id_etiqueta='-',
        acao='Limpeza de Histórico',
        usuario_movimentacao=session.get('username') or '-',
        responsavel='-',
        data=datetime.now(),
        obs=f'{result.rowcount} registros com mais de {dias} dias removidos deste computador. A cópia na nuvem foi mantida.',
    )
    db.session.add(registro)
    db.session.commit()
    try:
        enqueue_history(registro)
    except Exception:
        current_app.logger.exception('Falha ao enfileirar o registro da limpeza de histórico.')
    flash(f'{result.rowcount} registros de histórico com mais de {dias} dias foram removidos deste computador.', 'success')
    return redirect(url_for('settings.configuracoes'))

@settings_bp.route('/configuracoes/restaurar_nuvem', methods=['POST'])
@permission_required('perm_config')
def restaurar_nuvem():
    """Traz da nuvem os dados deste cliente. So funciona com o banco local vazio (faz copia antes)."""
    from restauracao_nuvem import restaurar_agora
    resultado = restaurar_agora(current_app.logger)
    categoria = {'restaurado': 'success', 'erro': 'error'}.get(resultado['status'], 'warning')
    flash(resultado['mensagem'], categoria)
    return redirect(url_for('settings.configuracoes'))

@settings_bp.route('/configuracoes/backup')
@permission_required('perm_config')
def backup_db():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    db_path = os.path.join(basedir, "patrimonio_ti.db")
    if not os.path.isfile(db_path):
        flash('Banco de dados local não encontrado para o backup.', 'error')
        return redirect(url_for('settings.configuracoes'))

    # Cópia consistente pelo mecanismo do próprio SQLite (inclui o que ainda está no arquivo WAL).
    # Copiar o .db "no braço" poderia deixar de fora os últimos registros.
    fd, copia = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    origem = sqlite3.connect(db_path)
    destino = sqlite3.connect(copia)
    try:
        origem.backup(destino)
    finally:
        destino.close()
        origem.close()
    with open(copia, 'rb') as f:
        dados = io.BytesIO(f.read())
    os.remove(copia)
    return send_file(dados, as_attachment=True, download_name=f'backup_acervo_{timestamp}.db',
                     mimetype='application/octet-stream')

@settings_bp.route('/exportar')
@permission_required('perm_cadastro')
def exportar():
    conn = db.engine
    df_notebooks = pd.read_sql_query("SELECT * FROM notebooks", conn)
    df_sessoes = pd.read_sql_query("SELECT * FROM sessoes_uso ORDER BY data_inicio DESC", conn)
    df_problemas = pd.read_sql_query("SELECT * FROM problemas ORDER BY data_registro DESC", conn)
    df_historico = pd.read_sql_query("SELECT * FROM historico ORDER BY data DESC", conn)

    # --- Módulo Almoxarifado ---
    # Só entra na planilha quem tem acesso ao módulo (a rota exige apenas Cadastro).
    incluir_almox = bool(session.get('perm_almoxarifado'))
    if incluir_almox:
        df_almox_prod = pd.read_sql_query("SELECT * FROM almox_produtos ORDER BY nome ASC", conn)
        df_almox_mov = pd.read_sql_query("SELECT * FROM almox_movimentacoes ORDER BY id DESC", conn)

    # Tradução corporativa: Renomeia as colunas do banco para nomes mais profissionais no Excel
    df_notebooks.rename(columns={'numero_carrinho': 'numero_controle'}, inplace=True)

    df_sessoes.rename(columns={
        'turma': 'setor_destino',
        'professor': 'responsavel',
        'programa': 'finalidade',
        'quantidade_notebooks': 'quantidade_itens',
        'usuario_movimentacao': 'operador_sistema'
    }, inplace=True)

    df_historico.rename(columns={
        'usuario_movimentacao': 'operador_sistema',
        'id_etiqueta': 'ativo_id'
    }, inplace=True)

    # Reorganiza as colunas de Sessões de Uso
    cols_sess = ['id', 'setor_destino', 'responsavel', 'operador_sistema', 'finalidade', 'data_inicio', 'previsao_devolucao', 'quantidade_itens', 'observacoes']
    cols_sess = [c for c in cols_sess if c in df_sessoes.columns]
    df_sessoes = df_sessoes[cols_sess]

    # Reorganiza as colunas do Histórico
    cols_hist = ['id', 'ativo_id', 'acao', 'operador_sistema', 'responsavel', 'data', 'obs']
    cols_hist = [c for c in cols_hist if c in df_historico.columns]
    df_historico = df_historico[cols_hist]

    # Formata todos os cabeçalhos das planilhas para MAIÚSCULAS
    df_notebooks.columns = [str(c).upper() for c in df_notebooks.columns]
    df_sessoes.columns = [str(c).upper() for c in df_sessoes.columns]
    df_problemas.columns = [str(c).upper() for c in df_problemas.columns]
    df_historico.columns = [str(c).upper() for c in df_historico.columns]
    if incluir_almox:
        df_almox_prod.columns = [str(c).upper() for c in df_almox_prod.columns]
        df_almox_mov.columns = [str(c).upper() for c in df_almox_mov.columns]

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df_notebooks.to_excel(writer, sheet_name='Inventario', index=False)
        df_sessoes.to_excel(writer, sheet_name='Movimentacoes_Saida', index=False)
        df_problemas.to_excel(writer, sheet_name='Problemas_e_Manutencao', index=False)
        df_historico.to_excel(writer, sheet_name='Historico_Completo', index=False)
        if incluir_almox:
            df_almox_prod.to_excel(writer, sheet_name='Almox_Estoque', index=False)
            df_almox_mov.to_excel(writer, sheet_name='Almox_Mov_Gerais', index=False)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name='relatorio_acervo.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@settings_bp.route('/configuracoes/upload_logo', methods=['POST'])
@permission_required('perm_config')
def upload_logo():
    if 'logo' not in request.files:
        flash('Nenhum arquivo enviado.', 'error')
        return redirect(url_for('settings.configuracoes'))

    file = request.files['logo']
    if file.filename == '':
        flash('Nenhum arquivo selecionado.', 'error')
        return redirect(url_for('settings.configuracoes'))

    if file and file.filename.lower().endswith(('.png', '.jpg', '.jpeg')):
        try:
            logo_path = os.path.join(basedir, 'static', 'favicon.png')

            img = Image.open(file)
            img = img.convert("RGBA") # Mantém a transparência se for PNG
            img.save(logo_path, format="PNG")

            registrar_evento_sistema('Configuração alterada', 'Logotipo do sistema trocado.')
            flash('Logotipo atualizado com sucesso! (O sistema carregará a nova imagem imediatamente)', 'success')
        except Exception as e:
            flash(f'Erro ao salvar logotipo: {str(e)}', 'error')
    else:
        flash('Formato de imagem inválido. Envie um arquivo .PNG ou .JPG.', 'error')

    return redirect(url_for('settings.configuracoes'))