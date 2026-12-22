# c:\DESENVOLVIMENTO\gestao_ativos_web\app.py
from flask import Flask, render_template, render_template_string, request, redirect, url_for, flash, g, send_file, session, jsonify, Response
import sqlite3
from datetime import datetime, timedelta, timezone
from sqlalchemy import event, func, or_, and_
import os

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*args, **kwargs):
        return False
import json
import logging
from logging.handlers import RotatingFileHandler
import traceback
import sys
from flask_wtf.csrf import CSRFProtect
import base64
from flask_migrate import Migrate
import time
import threading
import urllib.request # Importação já existe
from cryptography.fernet import Fernet, InvalidToken

from navegador_totem import (  # noqa: F401 (alguns reexportados)
    PORTA_LOCAL, abrir_chrome, endereco_do_sistema, fechar_chrome_do_totem,
    impressao_digital_do_certificado, servidor_local_ativo,
)
from auth import auth_bp, login_required, api_login_required, permission_required, kiosk_unlock, kiosk_exit
from inventory import inventory_bp
from movements import movements_bp # Importa o novo Blueprint de Movimentações
from maintenance import maintenance_bp # Importa o novo Blueprint de Manutenção
from settings import settings_bp # Importa o novo Blueprint de Configurações
from storeroom import storeroom_bp # Importa o Blueprint de Almoxarifado
from storeroom_inventory import storeroom_inventory_bp # Inventário por contagem do Almoxarifado
from storeroom_recebimento import storeroom_receiving_bp # Recebimento e códigos de barras por produto
from storeroom_notas import storeroom_notes_bp # Fornecedores e recebimento por nota fiscal
from models import db, Ativo, Historico, SessaoUso, Agendamento, AlmoxProduto, Problema, ConfiguracaoSistema, Usuario # Importação já existe
from utils import trigger_iot_relay
from auditoria import previsoes_de_devolucao
from availability import (
    LIMITE_LINHAS, data_fim_do_agendamento, formatar_data_br, limitar_linhas, is_available_after_return, parse_datetime_value,
    montar_momento, periodo_do_agendamento, periodos_se_sobrepoem, schedule_start,
)
from backup import create_database_backup
from sync_supabase import get_sync_health, start_periodic_sync
from sync_queue import SyncQueue, enqueue_asset, enqueue_booking, enqueue_session

# Define o caminho absoluto para a pasta do projeto
if getattr(sys, 'frozen', False):
    basedir = os.path.dirname(sys.executable)
else:
    basedir = os.path.abspath(os.path.dirname(__file__))

load_dotenv(os.path.join(basedir, '.env'))

app = Flask(__name__, template_folder=os.path.join(basedir, 'templates'), static_folder=os.path.join(basedir, 'static'))
app.config['TEMPLATES_AUTO_RELOAD'] = False

# --- CONFIGURAÇÃO SUPABASE (OPCIONAL / SAAS) ---
# Quando as variáveis forem informadas, o sistema passa a validar licenças e tenant também no Supabase.
app.config['SUPABASE_URL'] = os.environ.get('SUPABASE_URL')
app.config['SUPABASE_ANON_KEY'] = os.environ.get('SUPABASE_ANON_KEY')
app.config['SUPABASE_ENABLED'] = bool(
    app.config.get('SUPABASE_URL') and app.config.get('SUPABASE_ANON_KEY')
)

# --- CONFIGURAÇÃO DO BANCO DE DADOS (SQLAlchemy) ---
# --- ADAPTAÇÃO PARA CLOUD: Lê a URL do banco de uma variável de ambiente ---
# No servidor cloud, você define: DATABASE_URL=postgresql://user:password@host:port/dbname
# Se a variável não existir, ele usa o SQLite local (para desenvolvimento).
database_url = os.environ.get('DATABASE_URL')
if database_url and database_url.startswith('postgres'):
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url.replace("postgres://", "postgresql://", 1)
else:
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{os.path.join(basedir, "patrimonio_ti.db")}'
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'connect_args': {'check_same_thread': False, 'timeout': 30}
    }
db.init_app(app)
migrate = Migrate(app, db)

if not database_url:
    with app.app_context():
        with db.engine.connect() as connection:
            connection.exec_driver_sql('PRAGMA journal_mode = WAL')

        @event.listens_for(db.engine, 'connect')
        def configure_sqlite_connection(dbapi_connection, _):
            dbapi_connection.execute('PRAGMA busy_timeout = 30000')

app.register_blueprint(auth_bp)
app.register_blueprint(inventory_bp)
app.register_blueprint(movements_bp)
app.register_blueprint(maintenance_bp)
app.register_blueprint(settings_bp)
app.register_blueprint(storeroom_bp)
app.register_blueprint(storeroom_inventory_bp)
app.register_blueprint(storeroom_receiving_bp)
app.register_blueprint(storeroom_notes_bp)

# --- SISTEMA DE LOGS PARA SUPORTE TÉCNICO ---
log_file = os.path.join(basedir, 'sistema_erros.log')
# Cria um arquivo de log que chega no máximo a 1MB e guarda até 3 backups antigos
file_handler = RotatingFileHandler(log_file, maxBytes=1024 * 1024, backupCount=3)
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s [em %(pathname)s:%(lineno)d]'))
file_handler.setLevel(logging.INFO)
app.logger.addHandler(file_handler)
app.logger.setLevel(logging.INFO)
app.logger.info('--- INICIALIZANDO O SISTEMA ---')

SYNC_INTERVAL_SECONDS = 60


def start_background_sync():
    if not app.config['SUPABASE_ENABLED']:
        return None
    return start_periodic_sync(
        os.path.join(basedir, 'sync_queue.db'),
        SYNC_INTERVAL_SECONDS,
        app.logger.info,
    )


def start_email_worker():
    """Fila de reenvio do cupom por e-mail (nunca bloqueia impressao nem reserva)."""
    if not app.config['SUPABASE_ENABLED']:
        return None
    try:
        import email_cupom
    except ImportError:
        app.logger.warning('Modulo email_cupom ausente neste pacote: copia do cupom por e-mail desativada.')
        return None
    return email_cupom.iniciar_worker(os.path.join(basedir, 'sync_queue.db'), 60, app.logger.info)


def tentar_restauracao_automatica():
    """Restaura dados e usuários do Supabase caso o banco SQLite local esteja completamente vazio."""
    if not app.config.get('SUPABASE_ENABLED'):
        return
    try:
        from restaurar_supabase import local_database_has_operational_data, apply_restore
        if not local_database_has_operational_data():
            app.logger.info("Banco SQLite local sem dados detectado. Baixando e restaurando dados e usuários do Supabase...")
            result = apply_restore()
            app.logger.info(f"Restauração automática concluída: {result}")
    except Exception as exc:
        app.logger.warning(f"Restauração automática não executada ou falhou: {exc}")


def queue_asset_sync(asset):
    try:
        enqueue_asset(asset, queue_path=os.path.join(basedir, 'sync_queue.db'))
    except Exception:
        app.logger.exception('Falha ao registrar sincronizacao pendente do ativo %s.', asset.id)


def queue_session_sync(session):
    try:
        enqueue_session(session, queue_path=os.path.join(basedir, 'sync_queue.db'))
    except Exception:
        app.logger.exception('Falha ao registrar sincronizacao pendente da sessao %s.', session.id)


def queue_booking_sync(booking):
    try:
        enqueue_booking(booking, queue_path=os.path.join(basedir, 'sync_queue.db'))
    except Exception:
        app.logger.exception('Falha ao registrar sincronizacao pendente do agendamento %s.', booking.id)


def get_sync_status():
    try:
        queue = SyncQueue(os.path.join(basedir, 'sync_queue.db'))
        try:
            pending_count = queue.pending_count()
            quarantine_count = queue.quarantine_count()
        finally:
            queue.close()
        health = get_sync_health()
        return {
            'pending_count': pending_count,
            'quarantine_count': quarantine_count,
            'is_synced': pending_count == 0 and quarantine_count == 0,
            'last_attempt': health['last_attempt'],
            'last_success': health['last_success'],
            'last_error': health['last_error'],
        }
    except Exception:
        return {'pending_count': None, 'is_synced': False}


@app.route('/api/sincronizacao/status')
@login_required
def api_sync_status():
    return jsonify(get_sync_status())


@app.route('/api/sincronizacao/quarentena/reenviar', methods=['POST'])
@permission_required('perm_config')
def api_sync_requeue_quarantine():
    """Devolve os itens da quarentena para a fila de envio (nada e apagado)."""
    queue = SyncQueue(os.path.join(basedir, 'sync_queue.db'))
    try:
        devolvidos = queue.requeue_quarantine()
    finally:
        queue.close()
    return jsonify({'ok': True, 'devolvidos': devolvidos})

# --- SEGURANÇA COMERCIAL: GERENCIAMENTO DE CHAVE SECRETA ---
secret_file = os.path.join(basedir, 'secret.key')
if os.path.exists(secret_file):
    with open(secret_file, 'rb') as f:
        app.secret_key = f.read()
else:
    random_key = os.urandom(24)
    with open(secret_file, 'wb') as f:
        f.write(random_key)
    app.secret_key = random_key

# --- CONFIGURAÇÃO DE SEGURANÇA COMERCIAL ---
csrf = CSRFProtect(app)

# Isenta as APIs do Kiosk da verificação CSRF
# (Elas exigem usuário e senha na requisição. Se não isentarmos, o Kiosk_Exit falha com erro 400 pois o unlock troca a sessão e invalida o token da tela)
# Avisos (flash) sao exibidos como HTML: so passam negrito, quebra de linha e estilos simples (ver mensagens.py).
from mensagens import avisos_seguros
app.jinja_env.globals['get_flashed_messages'] = avisos_seguros
# Arquivos enviados (planilhas e logo) tem limite de tamanho: um arquivo enorme nao pode travar o computador.
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
csrf.exempt(kiosk_unlock)
csrf.exempt(kiosk_exit)

app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
SLOW_REQUEST_SECONDS = 1.0

# --- TRATAMENTO GLOBAL DE ERROS ---
@app.errorhandler(Exception)
def handle_exception(e):
    from werkzeug.exceptions import HTTPException
    # Se for um erro normal de navegação (como página ou imagem não encontrada - 404), deixa o Flask cuidar
    if isinstance(e, HTTPException):
        if e.code == 404 and not request.path.startswith('/static/'):
            return render_template('erro.html', icone='search_off', titulo='Página não encontrada',
                                   mensagem='O endereço acessado não existe. Volte ao início e tente novamente.'), 404
        return e
    # Grava o erro completo (Traceback) no arquivo de log
    app.logger.error(f"Erro não tratado capturado:\n{traceback.format_exc()}")
    # Mensagem amigável para o usuário em vez da tela branca do Flask
    return render_template('erro.html', icone='error_outline', titulo='Algo deu errado',
                           mensagem="Ocorreu um erro interno no sistema. Entre em contato com o suporte e envie o arquivo 'sistema_erros.log'."), 500

# --- SISTEMA DE LICENÇA MODULAR E TRIAL ---
def modulos_da_instalacao():
    """Módulos liberados nesta instalação. O carrinho inteligente (IoT/fechadura) é um módulo à parte:
    fica DESLIGADO por padrão e só é ligado quando o cliente contratou e o equipamento foi instalado
    (MODULO_IOT=1 no arquivo .env da instalação)."""
    iot = (os.environ.get('MODULO_IOT') or '').strip().lower() in ('1', 'true', 'sim', 'on')
    # 'kiosk' = a tela do totem (reserva/retirada/devolução), parte do produto base.
    # 'iot' = só a fechadura/carrinho inteligente.
    return {'iot': iot, 'kiosk': True, 'helpdesk': True, 'storeroom': True}


def get_saas_license_info():
    """Valida a licença do dispositivo pelo Supabase com tolerância offline."""
    from database_local import LocalDatabase
    from licenca_manager import LicencaManager

    serial_pdv = os.environ.get('PDV_SERIAL')
    chave_ativacao = os.environ.get('PDV_CHAVE')
    colegio_id = os.environ.get('COLEGIO_ID')
    if not serial_pdv or not chave_ativacao or not colegio_id:
        return 'INVALID', 0, modulos_da_instalacao()

    local_db = LocalDatabase(os.path.join(basedir, 'pdv_local.db'))
    try:
        manager = LicencaManager(
            db=local_db,
            serial_pdv=serial_pdv,
            chave_ativacao=chave_ativacao,
            colegio_id=colegio_id,
            supabase_url=app.config.get('SUPABASE_URL'),
            supabase_key=app.config.get('SUPABASE_ANON_KEY'),
        )
        is_valid = manager.verificar()
        days_left = manager.obter_dias_restantes()
        app.config['LICENCA_DIAS_SEM_CONFIRMAR'] = manager.dias_sem_confirmar()
        app.config['LICENCA_CARENCIA_RESTANTE'] = manager.carencia_dias_restantes()
        return ('VALID', days_left, modulos_da_instalacao()) if is_valid else ('EXPIRED', days_left, modulos_da_instalacao())
    finally:
        local_db.close()


_license_cache = {'time': 0, 'data': None}

def get_license_info(force_revalidate: bool = False) -> tuple:
    """Valida a licença e retorna o status e os módulos habilitados."""
    global _license_cache

    # CORREÇÃO DEFINITIVA: Se forçar a revalidação, o cache antigo é destruído.
    if force_revalidate:
        _license_cache = {'time': 0, 'data': None}

    # Revalida licenças online com frequência suficiente para permitir revogação.
    if not force_revalidate and _license_cache['data'] and time.time() - _license_cache['time'] < 300:
        return _license_cache['data']

    # Em instalações comerciais, o Supabase é a única fonte de verdade da licença.
    # O fluxo Render/licenca.key abaixo permanece apenas para instalações legadas sem Supabase.
    if app.config.get('SUPABASE_ENABLED'):
        result = get_saas_license_info()
        _license_cache = {'time': time.time(), 'data': result}
        return result

    # Sem licença Supabase configurada: aplica o Trial de 7 dias.
    # LÓGICA DE TRIAL APRIMORADA: Uma vez que o Trial é iniciado, ele não pode ser resetado.
    # NOVA LÓGICA: Help Desk e Almoxarifado são padrão. Apenas IoT é opcional.
    # CORREÇÃO: Durante o Trial, TODOS os módulos devem estar liberados para teste.
    default_modules = {'iot': True, 'kiosk': True, 'helpdesk': True, 'storeroom': True}

    first_run_file = os.path.join(basedir, '.sys_first_run')
    trial_file = os.path.join(basedir, '.sys_init')

    if not os.path.exists(trial_file):
        # Se o arquivo de início do Trial não existe, verifica se já houve uma primeira execução.
        if os.path.exists(first_run_file):
            # Se já houve, significa que o Trial foi usado e os arquivos foram apagados. Força a expiração.
            return 'EXPIRED', 0, default_modules

        # Se nenhum dos dois existe, é a primeira vez que o sistema roda. Inicia o Trial.
        with open(trial_file, 'w') as f:
            f.write(str(datetime.now().timestamp()))
        result = ('TRIAL', 7, default_modules)
        _license_cache = {'time': time.time(), 'data': result}
        return result

    try:
        with open(trial_file, 'r') as f:
            start_timestamp = float(f.read().strip())
        start_date = datetime.fromtimestamp(start_timestamp)
        days_passed = (datetime.now() - start_date).days
        days_left = 7 - days_passed

        # CORREÇÃO: O período de trial termina quando os dias restantes são 0 ou menos.
        if days_left >= 1:
            result = ('TRIAL', days_left, default_modules)
            # Cria o arquivo de "primeira execução" na primeira vez que o Trial é validado.
            if not os.path.exists(first_run_file):
                with open(first_run_file, 'w') as f: f.write('activated')
        else:
            result = ('EXPIRED', 0, default_modules)

        _license_cache = {'time': time.time(), 'data': result}
        return result

    except (IOError, ValueError):
        return 'EXPIRED', 0, default_modules

# --- MONITORAMENTO DE DESEMPENHO ---
@app.before_request
def start_request_timer():
    g.request_started_at = time.perf_counter()

# --- BLOQUEADOR DE CACHE PARA O TABLET ---
@app.after_request
def add_header(response):
    started_at = getattr(g, 'request_started_at', None)
    if started_at is not None:
        elapsed_seconds = time.perf_counter() - started_at
        if elapsed_seconds >= SLOW_REQUEST_SECONDS:
            app.logger.warning(
                'REQUISIÇÃO LENTA: %.3fs | %s %s | status=%s | ip=%s',
                elapsed_seconds,
                request.method,
                request.path,
                response.status_code,
                request.remote_addr
            )

    if 'text/html' in response.content_type:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '-1'
    return response

# --- CACHE BUSTER AUTOMÁTICO (Força todos os aparelhos a terem a mesma tela) ---
@app.context_processor
def estado_do_totem():
    """Informa aos templates se esta máquina está fixada no modo Totem (para o menu do usuário)."""
    try:
        cfg = db.session.get(ConfiguracaoSistema, 'totem_fixado')
        return {'totem_fixado': bool(cfg and cfg.valor in ('1', 'True', 'true'))}
    except Exception:
        return {'totem_fixado': False}

@app.context_processor
def versao_do_sistema():
    import versao
    if not hasattr(app, '_versao_info'):
        app._versao_info = versao.informacoes()
    return {'versao_sistema': app._versao_info}

@app.context_processor
def override_url_for():
    return dict(url_for=dated_url_for)

def dated_url_for(endpoint, **values):
    if endpoint == 'static':
        filename = values.get('filename', None)
        if filename:
            file_path = os.path.join(app.root_path, endpoint, filename)
            try:
                values['q'] = int(os.stat(file_path).st_mtime)
            except OSError:
                pass
    from flask import url_for as flask_url_for
    return flask_url_for(endpoint, **values)

# Politica de conteudo: so carrega o que vem do proprio sistema (nada de scripts, estilos, imagens ou conexoes de outros sites),
# nao deixa formularios enviarem dados para fora e bloqueia objetos embutidos. Os scripts escritos dentro das telas
# ('unsafe-inline') continuam permitidos porque o sistema ainda os usa; 'unsafe-eval' e exigido pelo gerador de PDF (pdfmake).
POLITICA_DE_CONTEUDO = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' blob:; worker-src 'self' blob:; "
    "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
)

# Sessao de usuario comum expira depois de 12 horas parada. As telas do totem e as chamadas automaticas nao contam
# (o totem precisa continuar ligado a noite toda).
HORAS_SESSAO_PARADA = 12
CAMINHOS_SEM_EXPIRAR = ('/kiosk', '/api/', '/static/', '/login', '/logout', '/favicon.ico', '/ativacao', '/agendamento')


@app.before_request
def expirar_sessao_parada():
    if 'user_id' not in session or request.path.startswith(CAMINHOS_SEM_EXPIRAR):
        return None
    agora = time.time()
    ultimo = session.get('ultimo_acesso')
    if ultimo and agora - ultimo > HORAS_SESSAO_PARADA * 3600:
        session.clear()
        flash('Sua sessão terminou por inatividade. Entre novamente.', 'warning')
        return redirect(url_for('auth.login'))
    if not ultimo or agora - ultimo > 300:
        session['ultimo_acesso'] = agora
    return None


@app.after_request
def cabecalhos_de_seguranca(resposta):
    """Proteções do navegador: impedem que o sistema seja aberto dentro de outra página
    (clickjacking) e que o navegador "adivinhe" tipos de arquivo. A câmera continua liberada
    para a leitura de QR Code."""
    resposta.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    resposta.headers.setdefault('Content-Security-Policy', POLITICA_DE_CONTEUDO)
    resposta.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resposta.headers.setdefault('Referrer-Policy', 'same-origin')
    resposta.headers.setdefault('Permissions-Policy', 'camera=(self), microphone=(), geolocation=()')
    return resposta


@app.before_request
def check_license_access():
    license_check_started_at = time.perf_counter()
    status, days, modules = get_license_info()
    license_check_elapsed = time.perf_counter() - license_check_started_at
    if license_check_elapsed >= SLOW_REQUEST_SECONDS:
        app.logger.warning(
            'VALIDAÇÃO DE LICENÇA LENTA: %.3fs | %s %s | status=%s',
            license_check_elapsed,
            request.method,
            request.path,
            status
        )

    g.license_status = status
    g.days_left = days
    g.modules = modules # Armazena os módulos disponíveis para esta requisição
    # Aviso discreto na lateral quando o sistema está há dias sem conseguir confirmar a licença.
    from licenca_manager import DIAS_AVISO_SEM_CONFIRMAR
    g.license_sem_confirmar = app.config.get('LICENCA_DIAS_SEM_CONFIRMAR', 0)
    g.license_aviso_dias = DIAS_AVISO_SEM_CONFIRMAR
    g.license_carencia = app.config.get('LICENCA_CARENCIA_RESTANTE')
    from licenca_manager import DIAS_AVISO_ANTES_VENCIMENTO
    g.license_aviso_vencimento = DIAS_AVISO_ANTES_VENCIMENTO

    # Mantém as rotas de recuperação disponíveis quando a licença expirou.
    allowed_endpoints = {
        'ativacao', 'ativacao_online', 'licenca_verificar', 'licenca_exportar', 'onboarding', 'concluir_onboarding', 'static', 'favicon',
        'auth.login', 'auth.logout', 'auth.esqueci_senha', 'entrar_totem'
    }
    if request.endpoint in allowed_endpoints or request.path == '/ativacao':
        return

    # CORREÇÃO CRÍTICA: Garante que a sessão do usuário reflita o estado ATUAL da licença.
    # Se a licença mudou (ex: foi removida), a sessão é atualizada para corresponder.
    if 'user_id' in session and session.get('modules') != modules:
        session['modules'] = modules

    # Nunca redireciona a própria tela de ativação, evitando ciclos de redirect.
    if status in ['EXPIRED', 'INVALID'] and request.path != '/ativacao':
        return redirect(url_for('ativacao'))

@app.before_request
def atualizar_permissoes_da_sessao():
    """Mantém a sessão igual ao cadastro: mudou a permissão ou o usuário foi removido,
    vale na próxima tela, sem precisar sair e entrar de novo (usuários locais)."""
    if 'user_id' not in session or session.get('supabase_auth') or request.path.startswith('/static/'):
        return
    try:
        user = db.session.get(Usuario, session['user_id'])
    except Exception:
        return
    if user is None:
        session.clear()
        flash('Seu acesso foi removido. Entre novamente.', 'warning')
        return redirect(url_for('auth.login'))
    for chave in ('perm_movimentacao', 'perm_cadastro', 'perm_config', 'perm_kiosk',
                  'perm_chamados', 'perm_ajuda', 'perm_almoxarifado'):
        session[chave] = bool(getattr(user, chave))

@app.before_request
def avisar_resultado_da_restauracao():
    """Mostra, uma vez, o resultado da restauração da nuvem que começou logo depois do login."""
    if request.method != 'GET' or not session.get('user_id') or request.path.startswith(('/static', '/api')):
        return
    from restauracao_nuvem import pegar_aviso
    aviso = pegar_aviso()
    if aviso:
        flash(aviso['mensagem'], aviso['categoria'])

# --- PERFIL CLIENTE (só totem) ---
# Quem tem perm_kiosk e NÃO é administrador (perm_config) só acessa as telas do totem.
# Qualquer outra tela (dashboard, inventário, configurações...) volta para o /kiosk.
PREFIXOS_CLIENTE_TOTEM = (
    '/kiosk', '/agendamento', '/imprimir_ticket/', '/resgatar', '/sessoes/devolucao',
    '/manutencao/novo', '/api/', '/static/', '/login', '/logout', '/favicon.ico',
)

def usuario_so_totem():
    return bool(session.get('user_id')) and bool(session.get('perm_kiosk')) and not session.get('perm_config')

@app.before_request
def restringir_cliente_ao_totem():
    if not usuario_so_totem():
        return
    if request.path.startswith(PREFIXOS_CLIENTE_TOTEM):
        return
    return redirect(url_for('kiosk_home'))

# A rota '/bloqueado' foi removida por ser redundante.

def limpar_reservas_expiradas():
    """Cancela automaticamente reservas com mais de 30 minutos de atraso (No-show)"""
    agora = datetime.now()
    hoje_str = agora.strftime('%Y-%m-%d')
    limite_str = (agora - timedelta(minutes=30)).strftime('%H:%M')

    expirados = Agendamento.query.filter(
        Agendamento.status == 'Agendado',
        or_(
            Agendamento.data_uso < hoje_str,
            and_( # Agendamentos de hoje que estão atrasados
                Agendamento.data_uso == hoje_str,
                Agendamento.horario_retirada < limite_str # Comparar horario_retirada como string
            )
        )
    ).all()

    if not expirados:
        return 0

    for exp in expirados:
        exp.status = 'Cancelado'
        exp.finalidade = (exp.finalidade or '') + ' (Cancelado Automático: Tempo Limite)'
        if exp.itens_reservados:
            ids = [x.strip() for x in str(exp.itens_reservados).split(',') if x.strip()]
            if ids:
                Ativo.query.filter(Ativo.status == 'Reservado', Ativo.id.in_(ids)).update({'status': 'Disponível'}, synchronize_session=False)
    try:
        db.session.commit()
        for agendamento in expirados:
            queue_booking_sync(agendamento)
        return len(expirados)
    except Exception:
        db.session.rollback()
        app.logger.exception('Falha ao cancelar reservas expiradas.')
        return 0

@app.route('/')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))

    limpar_reservas_expiradas() # Executa a limpeza automática
    sync_status = get_sync_status()

    # --- CONSULTAS MODERNIZADAS COM SQLAlchemy ---
    total = db.session.query(func.count(Ativo.id)).filter(Ativo.status != 'Inativo').scalar()
    disponiveis = db.session.query(func.count(Ativo.id)).filter(Ativo.status == 'Disponível').scalar()
    manutencao = db.session.query(func.count(Ativo.id)).filter(Ativo.status == 'Em manutenção').scalar()
    reservados = db.session.query(func.count(Ativo.id)).filter(Ativo.status == 'Reservado').scalar()
    inativos = db.session.query(func.count(Ativo.id)).filter(Ativo.status == 'Inativo').scalar()
    por_tipo = db.session.query(Ativo.tipo, func.count(Ativo.tipo).label('qtd')).filter(Ativo.status != 'Inativo').group_by(Ativo.tipo).all()

    # CORREÇÃO: Dados do gráfico de rosca (Estado do Parque) que o template espera
    parque_query = db.session.query(Ativo.status, func.count(Ativo.id).label('qtd')).group_by(Ativo.status).all()
    parque_por_status = [{'status': row.status or 'Indefinido', 'qtd': row.qtd} for row in parque_query]

    data_limite = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

    movimentacoes_query = db.session.query(
        func.strftime('%Y-%m-%d', Historico.data).label('dia'),
        Historico.acao,
        func.count().label('total')
    ).filter(
        Historico.data >= data_limite,
        Historico.acao.in_(['Saída/Empréstimo', 'Devolução'])
    ).group_by('dia', 'acao').order_by('dia').all()
    # Transforma o resultado em dicionário para o Chart.js
    movimentacoes = [row._asdict() for row in movimentacoes_query]

    # --- OTIMIZAÇÃO DE PERFORMANCE DO DASHBOARD ---
    # Subquery para encontrar o ID da última sessão de uso para cada ativo 'Em uso'
    subquery_last_session = db.session.query(
        Historico.id_etiqueta, # CORREÇÃO: Adiciona id_etiqueta à seleção da subquery
        func.max(SessaoUso.id).label('last_sessao_id') # CORREÇÃO: Nome da coluna estava 'last_session_id'
    ).join(SessaoUso, Historico.data == SessaoUso.data_inicio).join(Ativo, Ativo.id == Historico.id_etiqueta).filter(
        Ativo.status == 'Em uso',
        Historico.acao == 'Saída/Empréstimo'
    ).group_by(Historico.id_etiqueta).subquery()

    # CORREÇÃO DEFINITIVA: Lê as colunas de data como texto para evitar erro de conversão
    # se houver dados corrompidos no banco de dados.
    from sqlalchemy import cast, Text
    em_uso_agora = db.session.query(
        Ativo.id, Ativo.tipo, Ativo.modelo, Ativo.localizacao,
        cast(SessaoUso.data_inicio, Text).label('data_inicio_raw'),
        cast(SessaoUso.previsao_devolucao, Text).label('previsao_devolucao_raw'),
        SessaoUso.professor
    ).join(
        subquery_last_session,
        Ativo.id == subquery_last_session.c.id_etiqueta
    ).join(
        SessaoUso,
        SessaoUso.id == subquery_last_session.c.last_sessao_id # Usa o nome correto da coluna da subquery
    ).filter(Ativo.status == 'Em uso').all()

    lista_em_uso = []
    agora = datetime.now()
    for item in em_uso_agora:
        item_dict = item._asdict()
        item_dict['alerta_atraso'] = False
        item_dict['tempo_decorrido'] = "Recente"

        data_inicio_obj = None
        if item.data_inicio_raw:
            try:
                data_inicio_obj = datetime.fromisoformat(item.data_inicio_raw)
                diff = agora - data_inicio_obj
                horas_totais = diff.total_seconds() / 3600

                if item.previsao_devolucao_raw:
                    try:
                        previsao_obj = datetime.fromisoformat(item.previsao_devolucao_raw)
                        if agora > previsao_obj: item_dict['alerta_atraso'] = True
                    except Exception: pass
                elif horas_totais > 5: # Fallback: Se não botaram previsão, avisa depois de 5 horas
                    item_dict['alerta_atraso'] = True

                if horas_totais < 1:
                    item_dict['tempo_decorrido'] = f"{int(diff.total_seconds() / 60)} min"
                else:
                    item_dict['tempo_decorrido'] = f"{int(horas_totais)}h"
            except (ValueError, TypeError): pass # Ignora se a data estiver corrompida

        lista_em_uso.append(item_dict)

    # CORRECAO: Conta baseado na lista real processada para evitar divergência
    em_uso = len(lista_em_uso)

    # Enriquece a lista com a hora real de saída (exibida no dashboard)
    for item in lista_em_uso:
        saida = None
        if item.get('data_inicio_raw'):
            try:
                saida = datetime.fromisoformat(item['data_inicio_raw'])
            except (ValueError, TypeError):
                saida = None
        item['data_saida'] = saida.isoformat() if saida else None

    # Empréstimos em atraso: itens 'Em uso' cuja previsão de devolução já passou
    # (ou sem previsão, detectados pelo alerta de atraso no processamento acima)
    emprestimos_atrasados = sum(1 for item in lista_em_uso if item.get('alerta_atraso'))

    # Taxa de utilização: (em uso + reservados) / ativos totais (não inativos)
    taxa_utilizacao = round(((em_uso + (reservados or 0)) / total) * 100, 1) if total else 0.0

    # Chamados abertos do Help Desk
    chamados_abertos = []
    total_chamados_abertos = 0
    try:
        chamados_abertos = Problema.query.filter(
            Problema.status.in_(['Aberto', 'Em atendimento', 'Em análise', 'Em manutenção'])
        ).order_by(Problema.prioridade.desc(), Problema.data_registro.desc()).limit(20).all()
        total_chamados_abertos = db.session.query(func.count(Problema.id)).filter(
            Problema.status.in_(['Aberto', 'Em atendimento', 'Em análise', 'Em manutenção'])
        ).scalar()
    except Exception:
        app.logger.exception('Falha ao carregar chamados do Help Desk no dashboard.')

    # Busca agendamentos de HOJE
    hoje_str = datetime.now().strftime('%Y-%m-%d')
    agendamentos_hoje = Agendamento.query.filter_by(data_uso=hoje_str, status='Agendado').order_by(Agendamento.horario_retirada.asc()).all()

    # --- VISUALIZACAO DE ITENS (Cronograma) ---
    # Busca apenas os que ainda estão pendentes (Agendado). Se já foi 'Realizado' (saiu para uso), some da agenda.
    todos_agendamentos = Agendamento.query.filter_by(status='Agendado').order_by(
        Agendamento.data_uso.asc(), Agendamento.horario_retirada.asc()
    ).all()

    raw_agendamentos = []
    for row in todos_agendamentos:
        # CORREÇÃO: Acessa o atributo do objeto, não uma chave de dicionário.
        # Compara a data como string ISO YYYY-MM-DD.
        if row.data_uso and row.data_uso >= hoje_str:
            raw_agendamentos.append(row) # row é um objeto Agendamento
        else:
            # Opcional: Mostra no console o que foi ignorado (passado)
            pass

    agenda_map = {} # CORREÇÃO: Define agenda_map antes do loop
    for row in raw_agendamentos:
        d = row.data_uso
        if d not in agenda_map: agenda_map[d] = [] # d é a data_uso (string)

        horario = f"{row.horario_retirada or '?'}h" # CORREÇÃO: Acessa atributo
        prof_nome = row.solicitante.split()[0] if row.solicitante else '?' # CORREÇÃO: Acessa atributo

        # Verifica se tem itens reservados e se não é uma string vazia ou 'None'
        tem_itens = row.itens_reservados and str(row.itens_reservados).strip() # CORREÇÃO: Acessa atributo

        if tem_itens:
            itens = [x.strip() for x in str(row.itens_reservados).split(',') if x.strip()] # CORREÇÃO: Acessa atributo
            itens_str = ", ".join(itens)
            agenda_map[d].append({'id': itens_str, 'prof': prof_nome, 'hora': horario, 'agendamento_id': row.id, 'codigo': row.codigo_reserva or ''}) # CORREÇÃO: Acessa atributos
        else:
            # Fallback: Se não houver itens específicos, cria itens genéricos baseados na quantidade
            qtd = row.quantidade if row.quantidade else 1 # CORREÇÃO: Acessa atributo
            itens_str = f"{qtd} Item(s)"
            agenda_map[d].append({'id': itens_str, 'prof': prof_nome, 'hora': horario, 'agendamento_id': row.id, 'codigo': row.codigo_reserva or ''}) # CORREÇÃO: Acessa atributos

    previsao_agenda = []
    dias_semana = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']

    for d in sorted(agenda_map.keys())[:14]:
        try:
            dt_obj = datetime.strptime(d, '%Y-%m-%d')
            dia_sem = dias_semana[dt_obj.weekday()]
            data_fmt = dt_obj.strftime('%d/%m')
        except ValueError:
            data_fmt = d
            dia_sem = '-'

        previsao_agenda.append({
            'data': data_fmt,
            'dia_sem': dia_sem,
            'itens': agenda_map[d]
        })

    # --- CHAMADOS DO HELP DESK ---
    chamados_abertos = []
    total_chamados_abertos = 0
    try:
        chamados_query = Problema.query.filter(Problema.status != 'Resolvido').order_by(Problema.id.desc()).limit(10).all()
        chamados_abertos = chamados_query
        total_chamados_abertos = len(chamados_query)
    except Exception as e:
        app.logger.error(f"Erro ao buscar chamados do Help Desk no Dashboard: {e}")

    # --- INTEGRAÇÃO ENTERPRISE: INDICADORES DO ALMOXARIFADO NO DASHBOARD PRINCIPAL ---
    almox_kpis = None
    if session.get('perm_almoxarifado'):
        try: # Adicionado try-except para robustez
            total_itens = db.session.query(func.sum(AlmoxProduto.quantidade_atual)).scalar() or 0
            baixo_estoque = db.session.query(func.count(AlmoxProduto.id)).filter(AlmoxProduto.quantidade_atual <= AlmoxProduto.estoque_minimo).scalar() or 0

            # Busca os detalhes exatos de quais peças estão acabando
            itens_alerta = AlmoxProduto.query.filter(AlmoxProduto.quantidade_atual <= AlmoxProduto.estoque_minimo).order_by(AlmoxProduto.quantidade_atual.asc()).limit(5).all()

            almox_kpis = {
                'total': total_itens,
                'alertas': baixo_estoque,
                'itens_alerta': [item.__dict__ for item in itens_alerta]
            }
        except Exception as e:
            app.logger.error(f"Erro ao buscar KPIs do Almoxarifado no Dashboard: {e}")

    # "Atencao hoje": o que precisa de uma acao agora (so leitura, usa os dados ja calculados acima)
    atencao = []
    for item in lista_em_uso:
        if item.get('alerta_atraso'):
            atencao.append({'icone': 'schedule', 'cor': 'perigo', 'titulo': f"{item['id']} com {item.get('professor') or 'responsável não informado'}",
                            'detalhe': f"Devolução em atraso ({item.get('tempo_decorrido')} fora)", 'link': url_for('inventory.historico', notebook_id=item['id'])})
    if session.get('perm_chamados'):
        for ch in chamados_abertos:
            ini = None
            try:
                ini = datetime.fromisoformat(str(ch.data_registro)) if ch.data_registro else None
            except (ValueError, TypeError):
                pass
            if ini and (agora - ini).days >= 3:
                atencao.append({'icone': 'build', 'cor': 'aviso', 'titulo': f"Chamado #{ch.id} há {(agora - ini).days} dias",
                                'detalhe': f"{ch.notebook_id or 'Sem ativo'} · {ch.tipo_problema or 'sem tipo'} ({ch.status})", 'link': url_for('maintenance.ver_chamado', problema_id=ch.id)})
    if agendamentos_hoje:
        atencao.append({'icone': 'event', 'cor': 'info', 'titulo': f"{len(agendamentos_hoje)} reserva(s) para hoje",
                        'detalhe': 'Ainda não retiradas', 'link': url_for('historico_agendamentos') if 'historico_agendamentos' in app.view_functions else '#'})

    return render_template('dashboard.html',
                           atencao=atencao,
                           total=total,
                           disponiveis=disponiveis,
                           em_uso=em_uso,
                           manutencao=manutencao,
                           reservados=reservados,
                           inativos=inativos,
                           emprestimos_atrasados=emprestimos_atrasados,
                           taxa_utilizacao=taxa_utilizacao,
                           chamados_abertos=chamados_abertos,
                           total_chamados_abertos=total_chamados_abertos,
                           por_tipo=por_tipo,
                           parque_por_status=parque_por_status,
                           movimentacoes=movimentacoes,
                           em_uso_agora=lista_em_uso,
                           agendamentos_hoje=agendamentos_hoje,
                           previsao_agenda=previsao_agenda,
                           almox_kpis=almox_kpis,
                           sync_status=sync_status)

@app.route('/kiosk')
@login_required
def kiosk_home():
    # CORREÇÃO DE SEGURANÇA: Verifica se o módulo IoT está licenciado antes de permitir o acesso.
    # A permissão do usuário não é suficiente se o módulo não foi adquirido.
    if not g.modules.get('kiosk', False):
        flash('Módulo Totem não licenciado. Contate o suporte para ativar.', 'error')
        return redirect(url_for('dashboard'))
    return render_template('kiosk.html')

@app.route('/entrar_totem/<bilhete>')
def entrar_totem(bilhete):
    """Entrada sem senha do Chrome do totem logo depois de Fixar/Soltar o Modo Totem (ver entrada_totem.py).
    So vale com bilhete de uso unico, vindo da propria maquina."""
    from entrada_totem import consumir
    destino = 'kiosk_home' if request.args.get('destino') == 'kiosk' else 'dashboard'
    if request.remote_addr not in ('127.0.0.1', '::1'):
        return redirect(url_for('auth.login'))
    dados = consumir(bilhete)
    if not dados:
        return redirect(url_for(destino))  # bilhete vencido: cai no login normal
    session.clear()
    session.update(dados)
    session.permanent = True
    return redirect(url_for(destino))

@app.route('/favicon.ico')
def favicon():
    return "", 204

@app.route('/api/gerar_qr/<string:texto>')
@login_required
def gerar_qr(texto):
    import qrcode
    import io
    if len(texto) > 200:
        return 'Texto longo demais para um QR.', 400
    # Generate QR code
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H, # Alta tolerância para leitura em telas de celular com brilho baixo ou trincadas
        box_size=8,
        border=2,
    )
    qr.add_data(texto.upper())
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    # Save to buffer
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png')

@app.route('/api/verificar_ativo/<path:asset_id>')
@login_required
def api_verificar_ativo(asset_id):
    asset_id = asset_id.strip().upper()
    if 'ATIVO' in asset_id or 'NOTEBOOK' in asset_id: # Mantém compatibilidade com QR antigo
        asset_id = asset_id.replace(';', '/').replace('\\', '/').replace('Ç', ':')
        asset_id = asset_id.split('/')[-1]

    if asset_id.isdigit():
        asset_id = asset_id.zfill(5)
    asset = db.session.get(Ativo, asset_id) # MODERNIZADO
    if asset:
        return {"exists": True, "status": asset.status, "modelo": asset.modelo, "id_limpo": asset_id}
    return {"exists": False}

# --- API PARA O GRID DE AGENDAMENTO ---
@app.route('/api/disponibilidade')
@login_required
def api_disponibilidade():
    data_uso = request.args.get('data') # YYYY-MM-DD
    data_fim_req = request.args.get('data_fim') or data_uso # dia da devolução (reserva de vários dias)
    # Recebe horários solicitados (defaults para garantir funcionamento)
    req_inicio = request.args.get('hora_inicio', '07:00')
    req_fim = request.args.get('hora_fim', '12:30')

    if not data_uso:
        return {'items': []}

    limpar_reservas_expiradas() # Executa a limpeza antes de mostrar os itens na tela

    try:
        # OTIMIZAÇÃO E CORREÇÃO: Busca apenas as colunas necessárias, evitando o erro de conversão
        # da coluna 'data_compra' que é uma string e estava quebrando a API.
        notebooks = db.session.query(Ativo).with_entities(
            Ativo.id, Ativo.numero_carrinho, Ativo.modelo, Ativo.tipo, Ativo.status
        ).filter(Ativo.status != 'Inativo').order_by(Ativo.numero_carrinho, Ativo.id).all()

        # Reservas que começam até o dia da devolução pedida; abaixo só ficam as que ainda não terminaram.
        agendamentos = Agendamento.query.filter(
            Agendamento.status == 'Agendado', Agendamento.data_uso <= data_fim_req
        ).all()

        # Inteligência: Busca a previsão de devolução dos equipamentos que estão fisicamente fora (Em uso)
        # A saída e seus itens são gravados em linhas separadas. Como os
        # timestamps podem diferir por microssegundos, não usamos igualdade
        # exata para relacionar a sessão ao histórico.
        # So interessa a ULTIMA saida de cada equipamento que esta "Em uso" (uma consulta agrupada, com indice),
        # ligada a sua sessao de uso por proximidade de horario (auditoria.previsoes_de_devolucao).
        ids_em_uso = [nb.id for nb in notebooks if nb.status == 'Em uso']
        previsao_em_uso = previsoes_de_devolucao(ids_em_uso)

        blocked_ids = set()

        pedido_ini = montar_momento(data_uso, req_inicio)
        pedido_fim = montar_momento(data_fim_req, req_fim)

        for ag in agendamentos:
            if ag.itens_reservados:
                periodo = periodo_do_agendamento(ag)  # (retirada, devolução) com data e hora
                if not periodo or not pedido_ini or not pedido_fim:
                    continue
                # Tolerância: pode haver sobreposição de até 10 minutos entre reservas
                # (se uma termina às 12:00, a outra pode começar às 11:50 e o equipamento aparece livre).
                if periodos_se_sobrepoem(pedido_ini, pedido_fim, periodo[0], periodo[1]):
                    blocked_ids.update(x.strip() for x in str(ag.itens_reservados).split(',') if x.strip())

        resultado = []
        hoje_str = datetime.now().strftime('%Y-%m-%d')

        for nb in notebooks:
            status_visual = 'livre'
            if nb.id in blocked_ids:
                status_visual = 'reservado'
            elif nb.status == 'Em manutenção':
                status_visual = 'manutencao'
            elif nb.status == 'Em uso':
                prev_devolucao = previsao_em_uso.get(nb.id)
                # Um item em uso só fica indisponível até a previsão de devolução.
                # Sem previsão, permanece bloqueado por segurança.
                if not prev_devolucao or not is_available_after_return(
                    data_uso, req_inicio, prev_devolucao
                ):
                    status_visual = 'reservado'

            resultado.append({
                'id': nb.id,
                'carrinho': nb.numero_carrinho if nb.numero_carrinho else '?',
                'modelo': nb.modelo,
                'tipo': nb.tipo,
                'status_visual': status_visual
            })

        return {'items': resultado}
    except Exception as e:
        app.logger.error(f"ERRO API AGENDAMENTO: {e}")
        return {'items': []}

@app.route('/api/verificar_agendamento_item/<path:item_id>')
@login_required
def api_verificar_agendamento_item(item_id):
    item_id = item_id.strip().upper()
    if 'ATIVO' in item_id or 'NOTEBOOK' in item_id: # Mantém compatibilidade com QR antigo
        item_id = item_id.replace(';', '/').replace('\\', '/').replace('Ç', ':')
        item_id = item_id.split('/')[-1]

    if item_id.isdigit():
        item_id = item_id.zfill(5)
    agora = datetime.now()
    candidatos = Agendamento.query.filter(
        Agendamento.data_uso <= agora.strftime('%Y-%m-%d'),
        Agendamento.status == 'Agendado',
        Agendamento.itens_reservados.like(f'%,{item_id},%')
    ).all()
    conflito = None
    for candidato in candidatos:  # reserva em andamento agora (pode durar vários dias)
        periodo = periodo_do_agendamento(candidato, '00:00', '23:59')
        if periodo and periodo[0] <= agora < periodo[1]:
            conflito = candidato
            break

    if conflito:
        return {"reservado": True, "responsavel": conflito.solicitante, "id_limpo": item_id}
    return {"reservado": False, "id_limpo": item_id}

@app.route('/api/reserva/<string:codigo>')
@login_required
def api_reserva(codigo):
    agendamento = Agendamento.query.filter(
        Agendamento.codigo_reserva == codigo.upper(),
        Agendamento.status.in_(['Agendado', 'Realizado'])
    ).first()
    if agendamento:
        return { # agendamento é um objeto Agendamento, não um dicionário
            "found": True,
            "status": agendamento.status,
            "solicitante": agendamento.solicitante,
            "finalidade": agendamento.finalidade,
            "data_uso": agendamento.data_uso,
            "data_devolucao": data_fim_do_agendamento(agendamento),
            "horario_devolucao": agendamento.horario_devolucao,
            "itens": [x.strip() for x in str(agendamento.itens_reservados).split(',') if x.strip() and x.strip() != 'None'] if agendamento.itens_reservados else [],
            "id": agendamento.id
        }
    return {"found": False}

@app.route('/api/reserva_by_id/<int:id>')
@login_required
def api_reserva_by_id(id):
    agendamento = db.session.get(Agendamento, id) # MODERNIZADO
    if agendamento:
        return { # agendamento é um objeto Agendamento, não um dicionário
            "found": True,
            "solicitante": agendamento.solicitante,
            "finalidade": agendamento.finalidade,
            "data_uso": agendamento.data_uso,
            "data_devolucao": data_fim_do_agendamento(agendamento),
            "horario_devolucao": agendamento.horario_devolucao,
            "itens": [x.strip() for x in str(agendamento.itens_reservados).split(',') if x.strip() and x.strip() != 'None'] if agendamento.itens_reservados else [],
            "id": agendamento.id,
            "codigo": agendamento.codigo_reserva
        }
    return {"found": False}

@app.route('/agendamento', methods=['GET', 'POST'])
@login_required
def agendamento():
    modo = request.args.get('modo', 'reserva')

    if request.method == 'POST':
        modo_post = request.form.get('modo', 'reserva')
        itens = request.form.get('itens_selecionados', '')
        is_kiosk = request.form.get('kiosk') or request.args.get('kiosk')

        from movements import extrair_ids_limpos
        itens_validos = extrair_ids_limpos(itens)

        if not itens_validos:
            flash('Erro: Selecione pelo menos um equipamento no mapa antes de confirmar.', 'error')
            return redirect(url_for('agendamento', kiosk=is_kiosk, modo=modo_post))

        itens_formatados = ', '.join(itens_validos) # CORREÇÃO: Define itens_formatados aqui para ser sempre acessível
        registrado_por = session.get('username', 'Sistema')

        if session.get('perm_config') == 1:
            solicitante = request.form.get('solicitante', '').strip().upper()
        else:
            solicitante = session.get('username', '').upper()

        finalidade = request.form.get('finalidade', '').strip()

        if modo_post == 'express':
            # --- FLUXO DE SAÍDA RÁPIDA IMEDIATA ---
            data_dev = request.form.get('data_devolucao', '')
            hora_dev = request.form.get('horario_devolucao', '')
            previsao_devolucao = datetime.strptime(f"{data_dev} {hora_dev}", '%Y-%m-%d %H:%M') if data_dev and hora_dev else None

            nova_sessao = SessaoUso( # data_inicio é datetime
                turma=finalidade, professor=solicitante, programa='Saída Rápida', data_inicio=datetime.now(),
                quantidade_notebooks=len(itens_validos), observacoes="Saída expressa",
                previsao_devolucao=previsao_devolucao,
                usuario_movimentacao=registrado_por
            )
            db.session.add(nova_sessao)

            for notebook_id in itens_validos:
                Ativo.query.filter_by(id=notebook_id).update({'status': 'Em uso', 'localizacao': finalidade}) # Atualiza diretamente
                novo_historico = Historico(id_etiqueta=notebook_id, acao='Saída/Empréstimo', usuario_movimentacao=registrado_por, responsavel=solicitante, data=datetime.now(), obs=f"Destino: {finalidade} - Saída Rápida")
                db.session.add(novo_historico)
            db.session.commit()
            rele_acionado = trigger_iot_relay(force_open=getattr(g, 'modules', {}).get('iot', False))
            if is_kiosk:
                    # Recuperar posições dos itens
                    nbs = Ativo.query.filter(Ativo.id.in_(itens_validos)).all()
                    slots = []
                    for nb in nbs:
                        if nb.numero_carrinho is not None:
                            slots.append(str(nb.numero_carrinho))
                    slots = sorted(list(set(slots)), key=lambda x: int(x) if str(x).isdigit() else 999)
                    slots_str = ", ".join(slots) if slots else "Qualquer"

                    return redirect(url_for('kiosk_home', kiosk_success='saida', usuario=solicitante, slots=slots_str, rele_acionado='1' if rele_acionado else '0'))
            else:
                itens_formatados = ', '.join(itens_validos)
                iot_enabled = getattr(g, 'modules', {}).get('iot', False)
                if iot_enabled and rele_acionado:
                    flash(f'Retirada Liberada com Sucesso!<br><div style="background: rgba(43,181,196,.14); border: 2px solid #2bb5c4; padding: 10px; border-radius: 12px; margin: 10px 0;"><span style="color: #9fb3c2; font-size: 0.9em;">A porta foi destravada. Pode retirar:</span><br><b style="color: #4fd1de; font-size: 1.15em; word-break: break-word;">{itens_formatados}</b></div>', 'success')
                elif iot_enabled:
                    flash(f'Saída registrada para <b>{solicitante}</b>, mas o ESP32 não confirmou a abertura. Confira o cabo USB e a porta COM antes de retirar os itens.', 'warning')
                else:
                    flash(f'Saída registrada com sucesso para <b>{solicitante}</b>!<br>Itens: {itens_formatados}', 'success')
        else:
            # --- FLUXO DE RESERVA TRADICIONAL ---
            data_uso_str = request.form.get('data_uso')
            horario_retirada = request.form.get('horario_retirada')
            # Dia da devolução: se não vier (formulário antigo), vale o mesmo dia da retirada.
            data_devolucao_str = (request.form.get('data_devolucao') or data_uso_str or '').strip()

            if data_uso_str and horario_retirada:
                try:
                    agora = datetime.now()
                    dt_agendamento = datetime.strptime(f"{data_uso_str} {horario_retirada}", "%Y-%m-%d %H:%M")
                    if dt_agendamento < agora:
                        flash('<b>Data ou Horário Inválido!</b><br>Não é possível realizar um agendamento com uma data ou horário no passado.', 'error')
                        return redirect(url_for('agendamento', modo=modo_post, kiosk=is_kiosk))
                except Exception:
                    pass

            hora_dev_str = request.form.get('horario_devolucao')
            retirada_dt = montar_momento(data_uso_str, horario_retirada)
            devolucao_dt = montar_momento(data_devolucao_str, hora_dev_str)
            if retirada_dt and devolucao_dt and devolucao_dt <= retirada_dt:
                flash('<b>Devolução inválida!</b><br>A data e a hora de devolução precisam ser depois da retirada.', 'error')
                return redirect(url_for('agendamento', modo=modo_post, kiosk=is_kiosk))

            # Código sequencial e único: AG + (maior número já usado + 1), 6 dígitos.
            # Códigos antigos (AG1234) continuam válidos e nunca são repetidos.
            maior = 0
            for (cod,) in db.session.query(Agendamento.codigo_reserva).filter(Agendamento.codigo_reserva.like('AG%')).all():
                if cod and cod[2:].isdigit():
                    maior = max(maior, int(cod[2:]))
            codigo_reserva = f"AG{maior + 1:06d}"
            itens_limpos_str = ','.join(itens_validos)

            novo_agendamento = Agendamento(
                solicitante=solicitante, registrado_por=registrado_por, data_uso=request.form.get('data_uso'),
                periodo='Matutino', quantidade=len(itens_validos), finalidade=finalidade,
                itens_reservados=itens_limpos_str, horario_retirada=request.form.get('horario_retirada'),
                horario_devolucao=request.form.get('horario_devolucao'),
                data_devolucao=data_devolucao_str or None,
                codigo_reserva=codigo_reserva
            )
            db.session.add(novo_agendamento)

            # Um equipamento ainda em uso mantém seu status físico até a devolução.
            # A API de disponibilidade já considera a reserva futura pelo horário.
            Ativo.query.filter(
                Ativo.id.in_(itens_validos), Ativo.status == 'Disponível'
            ).update({'status': 'Reservado'}, synchronize_session=False)

            db.session.commit() # CORREÇÃO: Salva o agendamento e a atualização de status no banco de dados.
            queue_booking_sync(novo_agendamento)

            # Reserva confirmada: abre a tela do cupom (QR + código) para imprimir
            return redirect(url_for('imprimir_ticket', codigo=codigo_reserva, kiosk=(is_kiosk or None)))

        if is_kiosk:
            return redirect(url_for('kiosk_home'))

        return redirect(url_for('agendamento', modo=modo_post))

    hoje = datetime.now().strftime('%Y-%m-%d')

    # Busca agendamentos brutos
    raw_agendamentos = Agendamento.query.filter(Agendamento.data_uso >= hoje, Agendamento.status == 'Agendado').order_by(Agendamento.data_uso.asc(), Agendamento.horario_retirada.asc()).all()

    # Mapa de Modelos (ID -> Modelo) para consulta rápida
    all_notebooks = Ativo.query.with_entities(Ativo.id, Ativo.modelo).all()
    model_map = {nb.id: nb.modelo for nb in all_notebooks}

    meus_agendamentos = []
    for row in raw_agendamentos:
        if row.itens_reservados:
            ids = [x.strip() for x in str(row.itens_reservados).split(',') if x.strip()]
            # Cria string: "NB01 (Chromebook), NB02 (Tablet)..."
            detalhes = []
            for i in ids:
                m = model_map.get(i, '')
                detalhes.append(f"{i} ({m})" if m else i)
            row.itens_detalhados = ", ".join(detalhes)
        else:
            row.itens_detalhados = f"{row.quantidade} itens (s/ detalhes)"
        meus_agendamentos.append(row)

    return render_template('agendamento.html', agendamentos=meus_agendamentos, username=session.get('username'), hoje=hoje, modo=modo)

@app.route('/imprimir_ticket/<string:codigo>')
@login_required
def imprimir_ticket(codigo):
    ag = Agendamento.query.filter_by(codigo_reserva=codigo.upper()).first()

    if not ag:
        flash('Reserva não encontrada.', 'error')
        return redirect(url_for('dashboard'))

    itens_str = ag.itens_reservados
    itens_list = [x.strip() for x in str(itens_str).split(',') if x.strip() and x.strip() != 'None'] if itens_str else []

    try:
        data_criacao = ag.data_criacao.strftime('%d/%m/%Y %H:%M') if ag.data_criacao else 'N/A'
    except AttributeError:
        # data_criacao pode vir como texto (ex.: '2026-12-07 10:24:00')
        try:
            data_criacao = datetime.fromisoformat(str(ag.data_criacao)[:19]).strftime('%d/%m/%Y %H:%M')
        except (ValueError, TypeError):
            data_criacao = 'N/A'

    data_uso_fmt = datetime.strptime(ag.data_uso, '%Y-%m-%d').strftime('%d/%m/%Y') if ag.data_uso else 'Imediato'
    hora_ret = ag.horario_retirada if ag.horario_retirada else '--:--'

    # Usa um arquivo de template dedicado para facilitar a manutenção
    return render_template('ticket_58mm.html', ag=ag, itens=itens_list, codigo=codigo.upper(), data_criacao=data_criacao, data_uso=data_uso_fmt, hora_uso=hora_ret,
                           data_devolucao=formatar_data_br(data_fim_do_agendamento(ag)))


@app.route('/api/enviar_cupom_email/<string:codigo>', methods=['POST'])
@login_required
def enviar_cupom_email(codigo):
    """Copia do cupom por e-mail para o usuario logado.

    So coloca o pedido numa fila local e retorna na hora: a impressao nunca espera o e-mail.
    O envio (com a chave do servico) acontece na Edge Function `enviar-cupom` do Supabase.
    """
    try:
        import email_cupom
    except ImportError:
        return jsonify({'ok': True, 'estado': 'indisponivel'})

    def mascarar(email):
        usuario, _, dominio = email.partition('@')
        return f"{usuario[:2]}***@{dominio}"

    ag = Agendamento.query.filter_by(codigo_reserva=codigo.upper()).first()
    if not ag:
        return jsonify({'ok': False, 'estado': 'nao_encontrado'}), 404

    usuario = session.get('username') or ''
    # Quem nao e administrador so pode pedir a copia das reservas que ele mesmo registrou.
    if not session.get('perm_config') and ag.registrado_por != usuario:
        return jsonify({'ok': False, 'estado': 'negado'}), 403

    ativo = db.session.get(ConfiguracaoSistema, email_cupom.CHAVE_ATIVO)
    if not (ativo and ativo.valor == '1'):
        return jsonify({'ok': True, 'estado': 'desativado'})
    if not app.config['SUPABASE_ENABLED']:
        return jsonify({'ok': True, 'estado': 'indisponivel'})
    # A copia vai sempre para o e-mail do usuario logado (o login do totem e o e-mail dele).
    if not email_cupom.email_valido(usuario):
        return jsonify({'ok': True, 'estado': 'sem_email'})

    try:
        itens = [x.strip() for x in str(ag.itens_reservados or '').split(',') if x.strip() and x.strip() != 'None']
        nome = db.session.get(ConfiguracaoSistema, email_cupom.CHAVE_NOME)
        resp = db.session.get(ConfiguracaoSistema, email_cupom.CHAVE_RESPONDER)
        payload = email_cupom.montar_payload(ag, itens, nome.valor if nome else '', resp.valor if resp else '')
        estado = email_cupom.enfileirar(os.path.join(basedir, 'sync_queue.db'), ag.codigo_reserva, usuario, payload)
    except Exception:
        # Falha aqui nunca deve atrapalhar a impressao do cupom.
        app.logger.exception('Falha ao enfileirar cupom por e-mail da reserva %s.', codigo)
        return jsonify({'ok': True, 'estado': 'erro'})
    return jsonify({'ok': True, 'estado': estado, 'email': mascarar(usuario)})


@app.route('/agendamento/cancelar/<int:id>')
@login_required
def cancelar_agendamento(id):
    # Pega os IDs antes de cancelar
    agendamento = db.session.get(Agendamento, id)

    if not agendamento:
        flash('Agendamento não encontrado.', 'error')
        return redirect(url_for('dashboard'))

    agendamento.status = 'Cancelado'

    # Libera os equipamentos de volta para o Estoque
    if agendamento and agendamento.itens_reservados:
        from movements import extrair_ids_limpos
        ids = extrair_ids_limpos(agendamento.itens_reservados)
        Ativo.query.filter(Ativo.status == 'Reservado', Ativo.id.in_(ids)).update({'status': 'Disponível'}, synchronize_session=False)

    db.session.commit()
    queue_booking_sync(agendamento)
    flash('Agendamento cancelado e estoque liberado.', 'success')
    if request.referrer and ('agendamento' in request.referrer or 'sessoes' in request.referrer):
        return redirect(request.referrer)
    return redirect(url_for('dashboard'))

@app.route('/agendamentos/historico')
@login_required
def historico_agendamentos():
    if not request.args:
        data_inicio = datetime.now().strftime('%Y-%m-%d')
        data_fim = datetime.now().strftime('%Y-%m-%d')
    else:
        data_inicio = request.args.get('data_inicio', '')
        data_fim = request.args.get('data_fim', '')

    busca = request.args.get('busca', '').strip()
    status_filtro = request.args.get('status', '').strip()

    query = Agendamento.query

    if data_inicio:
        query = query.filter(Agendamento.data_uso >= data_inicio)
    if data_fim:
        query = query.filter(Agendamento.data_uso <= data_fim)

    if status_filtro:
        query = query.filter(Agendamento.status == status_filtro)

    if busca:
        busca_like = f'%{busca}%'
        query = query.filter(or_(Agendamento.solicitante.like(busca_like), Agendamento.finalidade.like(busca_like), Agendamento.codigo_reserva.like(busca_like)))

    agendamentos_brutos, limite_atingido = limitar_linhas(query.order_by(Agendamento.data_uso.desc(), Agendamento.horario_retirada.desc()))

    agendamentos = []
    for ag in agendamentos_brutos:
        try: ag.data_fmt = datetime.strptime(ag.data_uso, '%Y-%m-%d').strftime('%d/%m/%Y')
        except: ag.data_fmt = ag.data_uso
        agendamentos.append(ag)

    return render_template('historico_agendamentos.html', agendamentos=agendamentos, data_inicio=data_inicio, data_fim=data_fim, filtro_busca=busca, filtro_status=status_filtro,
                           limite_atingido=limite_atingido, limite_linhas=LIMITE_LINHAS)

# --- API IoT (CARRINHO INTELIGENTE) ---
@app.route('/api/iot/validar_reserva/<string:codigo>')
@api_login_required
def iot_validar_reserva(codigo):
    agendamento = Agendamento.query.filter(
        Agendamento.codigo_reserva == codigo.upper(),
        Agendamento.status.in_(['Agendado', 'Realizado'])
    ).first()

    if not agendamento:
        return {"autorizado": False, "mensagem": "Reserva inválida, cancelada ou já devolvida."}

    itens_str = agendamento.itens_reservados
    if not itens_str:
        return {"autorizado": False, "mensagem": "Reserva sem itens específicos."}

    ids_list = [x.strip() for x in itens_str.split(',') if x.strip()]

    notebooks = Ativo.query.filter(Ativo.id.in_(ids_list)).all()

    slots = []
    for nb in notebooks:
        if nb.numero_carrinho is not None: # nb é um objeto Ativo
            slots.append(str(nb.numero_carrinho)) # nb é um objeto Ativo
    slots = sorted(list(set(slots)), key=lambda x: int(x) if str(x).isdigit() else 999)

    # Define se a ação será uma Retirada ou uma Devolução baseada no status atual
    tipo_acao = "saida" if agendamento.status == 'Agendado' else "devolucao"

    return {
        "autorizado": True,
        "tipo": tipo_acao,
        "usuario": agendamento.solicitante,
        "agendamento_id": agendamento.id,
        "slots": slots,
        "qtd": len(ids_list)
    }

@app.route('/api/iot/confirmar_saida', methods=['POST'])
@api_login_required
def iot_confirmar_saida():
    data = request.get_json()
    if not data or 'agendamento_id' not in data:
        return {"sucesso": False, "mensagem": "Dados inválidos."}, 400

    agendamento_id = data['agendamento_id']
    agendamento = Agendamento.query.filter_by(id=agendamento_id, status='Agendado').first()

    if not agendamento:
        return {"sucesso": False, "mensagem": "Agendamento não encontrado ou já efetivado."}

    turma = agendamento.finalidade
    professor = agendamento.solicitante
    lista_ids_str = agendamento.itens_reservados

    from movements import extrair_ids_limpos
    ids_list = extrair_ids_limpos(lista_ids_str)
    # data_inicio é definido por padrão no modelo
    previsao_devolucao = datetime.strptime(f"{data_fim_do_agendamento(agendamento)} {agendamento.horario_devolucao}", '%Y-%m-%d %H:%M') if agendamento.data_uso and agendamento.horario_devolucao else None

    nova_sessao = SessaoUso(
        turma=turma, professor=professor, programa='IoT Carrinho', quantidade_notebooks=len(ids_list),
        observacoes=f"Saída automatizada via IoT (Reserva #{agendamento_id})",
        previsao_devolucao=previsao_devolucao, usuario_movimentacao='Automacao_IoT'
    )
    db.session.add(nova_sessao)

    for notebook_id in ids_list:
        Ativo.query.filter_by(id=notebook_id).update({'status': 'Em uso', 'localizacao': turma})
        novo_historico = Historico(id_etiqueta=notebook_id, acao='Saída/Empréstimo', usuario_movimentacao='Automacao_IoT', responsavel=professor, data=datetime.now(), obs=f"Destino: {turma} - Retirada IoT")
        db.session.add(novo_historico)

    agendamento.status = 'Realizado'
    db.session.commit()
    queue_session_sync(nova_sessao)
    queue_booking_sync(agendamento)
    for notebook_id in ids_list:
        asset = db.session.get(Ativo, notebook_id)
        if asset:
            queue_asset_sync(asset)

    # --- COMANDO IOT: O SERVIDOR CHAMA O ESP32-S3 ---
    rele_acionado = trigger_iot_relay(force_open=getattr(g, 'modules', {}).get('iot', False))

    return {
        "sucesso": True,
        "rele_acionado": rele_acionado,
        "iot_ativo": bool(session.get('modules', {}).get('iot', False)),
        "mensagem": "Saída registrada." if (rele_acionado or not session.get('modules', {}).get('iot', False)) else "Saída registrada, mas a fechadura não confirmou a abertura.",
    }

@app.route('/api/iot/devolucao_lote', methods=['POST'])
@api_login_required
def iot_devolucao_lote():
    data = request.get_json(silent=True)
    if not data or 'ids' not in data:
        return {"sucesso": False, "mensagem": "Dados inválidos."}, 400

    ids_list = data['ids']

    slots = []
    for asset_id in ids_list:
        notebook = db.session.get(Ativo, asset_id) # MODERNIZADO
        if notebook:
            if notebook.numero_carrinho is not None:
                slots.append(str(notebook.numero_carrinho))

            if notebook.status == 'Em uso':
                notebook.status = 'Disponível'
                notebook.localizacao = ''
                novo_historico = Historico(id_etiqueta=asset_id, acao='Devolução', usuario_movimentacao='Automacao_IoT', responsavel='Devolução Expressa', data=datetime.now(), obs="Devolução em lote via Carrinho Inteligente")
                db.session.add(novo_historico)

    # Inteligência: Baixa a reserva se todos os itens que faltavam foram devolvidos agora
    agendamentos = Agendamento.query.filter_by(status='Realizado').all()
    for ag in agendamentos:
        if ag.itens_reservados:
            ag_ids = [x.strip() for x in ag.itens_reservados.split(',') if x.strip()]
            disp_count = Ativo.query.filter(Ativo.id.in_(ag_ids), Ativo.status == 'Disponível').count()
            if disp_count == len(ag_ids):
                ag.status = 'Finalizado'

    db.session.commit()
    for agendamento in agendamentos:
        queue_booking_sync(agendamento)
    for asset_id in ids_list:
        asset = db.session.get(Ativo, asset_id)
        if asset:
            queue_asset_sync(asset)

    # --- COMANDO IOT: O SERVIDOR CHAMA O ESP32-S3 ---
    rele_acionado = trigger_iot_relay(force_open=getattr(g, 'modules', {}).get('iot', False))

    # Organiza e formata a lista de slots para mostrar ao usuário
    slots = sorted(list(set(slots)), key=lambda x: int(x) if str(x).isdigit() else 999)
    slots_str = ", ".join(slots) if slots else "Qualquer"

    return {"sucesso": True, "rele_acionado": rele_acionado, "iot_ativo": bool(session.get('modules', {}).get('iot', False)), "slots": slots_str, "qtd": len(ids_list)}

@app.route('/onboarding')
def onboarding():
    """Tela de boas-vindas e assistente inicial de primeiro acesso pós-ativação."""
    return render_template('onboarding.html')

@app.route('/onboarding/concluir', methods=['POST'])
def concluir_onboarding():
    """Marca o onboarding como concluído e redireciona para o login ou dashboard."""
    session['onboarding_completed'] = True
    flash('Configuração inicial concluída! Faça login para começar a utilizar o sistema.', 'success')
    return redirect(url_for('auth.login'))

@app.route('/ativacao')
def ativacao():
    serial_env = (os.environ.get('PDV_SERIAL') or '').strip()
    colegio_env = (os.environ.get('COLEGIO_ID') or '').strip()
    
    if serial_env == 'Não configurado':
        serial_env = ''
    if colegio_env == 'Não configurado':
        colegio_env = ''

    supabase_url = app.config.get('SUPABASE_URL') or os.environ.get('SUPABASE_URL')
    supabase_key = app.config.get('SUPABASE_ANON_KEY') or os.environ.get('SUPABASE_ANON_KEY')
    supabase_configured = bool(supabase_url and supabase_key)

    return render_template(
        'ativacao.html',
        serial_pdv=serial_env,
        colegio_id=colegio_env,
        supabase_configured=supabase_configured,
        # Instalação já ativada cuja licença está bloqueada (vencida/revogada): mostra o painel de renovação.
        licenca_bloqueada=bool(serial_env and colegio_env and getattr(g, 'license_status', None) == 'EXPIRED'),
    )


@app.route('/licenca/verificar', methods=['POST'])
def licenca_verificar():
    """Botão "Já renovei": refaz a verificação da licença agora (sem esperar o intervalo normal)."""
    status, _dias, _modulos = get_license_info(force_revalidate=True)
    if status == 'VALID':
        flash('Licença confirmada. Entre para continuar.', 'success')
        return redirect(url_for('auth.login'))
    flash('Ainda não foi possível confirmar a renovação. Verifique a internet e a data e hora do computador, '
          'e confirme com o suporte se a renovação já foi registrada.', 'warning')
    return redirect(url_for('ativacao'))


@app.route('/licenca/exportar')
@login_required
@permission_required('perm_config')
def licenca_exportar():
    """Entrega os dados do cliente (planilhas) mesmo com a licença bloqueada. Só administradores."""
    from exportar_dados import gerar_zip_de_dados
    caminho = os.path.join(basedir, 'patrimonio_ti.db')
    if not os.path.isfile(caminho):
        flash('Não há dados locais para exportar neste computador.', 'warning')
        return redirect(url_for('ativacao'))
    conteudo = gerar_zip_de_dados(caminho)
    nome = f"acervo-ti-dados-{datetime.now().strftime('%Y%m%d')}.zip"
    app.logger.info('Exportação de dados feita por user_id=%s', session.get('user_id'))
    return Response(conteudo, mimetype='application/zip',
                    headers={'Content-Disposition': f'attachment; filename="{nome}"'})

@app.route('/ativacao/online', methods=['POST'])
def ativacao_online():
    """
    Ativação comercial: recebe COLEGIO_ID + PDV_SERIAL + PDV_CHAVE (gerados na
    Central Acervo TI), valida na Edge Function do Supabase e grava o .env local.
    """
    colegio_id = (request.form.get('colegio_id') or '').strip()
    serial_pdv = (request.form.get('serial_pdv') or '').strip()
    chave = (request.form.get('chave_ativacao') or '').strip()

    faltantes = []
    if not colegio_id:
        faltantes.append('ID do Cliente')
    if not serial_pdv:
        faltantes.append('Serial do Dispositivo')
    if not chave:
        faltantes.append('Chave de Ativação')

    if faltantes:
        msg = f"Campo(s) em branco: {', '.join(faltantes)}. Preencha todos os campos obrigatórios."
        app.logger.warning('Ativação rejeitada (campos em branco): %s', msg)
        return jsonify({'sucesso': False, 'mensagem': msg}), 400

    supabase_url = app.config.get('SUPABASE_URL') or os.environ.get('SUPABASE_URL')
    supabase_key = app.config.get('SUPABASE_ANON_KEY') or os.environ.get('SUPABASE_ANON_KEY')
    if not supabase_url or not supabase_key:
        return jsonify({'sucesso': False, 'mensagem': 'Servidor Supabase não configurado nesta instalação local. Contate o suporte técnico.'}), 500

    # 1. Valida os dados direto na Edge Function, antes de gravar qualquer coisa.
    try:
        from licenca_manager import obter_identificacao_computador
        payload = json.dumps({
            'serial_pdv': serial_pdv, 'chave_ativacao': chave, 'colegio_id': colegio_id,
            **obter_identificacao_computador(),
        }).encode('utf-8')
        requisicao = urllib.request.Request(
            f"{supabase_url}/functions/v1/validar-licenca",
            data=payload,
            headers={'Content-Type': 'application/json', 'apikey': supabase_key,
                     'Authorization': f'Bearer {supabase_key}'},
            method='POST',
        )
        with urllib.request.urlopen(requisicao, timeout=15) as resposta:
            data = json.loads(resposta.read().decode('utf-8'))
        if not data.get('valid'):
            mensagem = data.get('mensagem') or 'Licença inválida, expirada ou revogada. Verifique os dados na Central Acervo TI.'
            app.logger.warning('Ativação recusada: %s', mensagem)
            return jsonify({'sucesso': False, 'mensagem': mensagem}), 403
    except urllib.error.HTTPError as http_err:
        mensagem_erro = 'Dados de ativação incorretos ou licença inexistente.'
        try:
            body_err = json.loads(http_err.read().decode('utf-8'))
            if body_err.get('mensagem'):
                mensagem_erro = body_err['mensagem']
        except Exception:
            pass
        app.logger.warning(f'Erro HTTP na ativação ({http_err.code}): {mensagem_erro}')
        return jsonify({'sucesso': False, 'mensagem': mensagem_erro}), http_err.code
    except Exception as exc:
        app.logger.error(f'Falha de comunicação na ativação: {exc}')
        return jsonify({'sucesso': False, 'mensagem': 'Falha na comunicação com a nuvem de licenças. Verifique sua conexão com a internet.'}), 502

    # 2. Licença válida: grava/atualiza o .env local com os dados deste cliente.
    env_path = os.path.join(basedir, '.env')
    linhas = {}
    if os.path.exists(env_path):
        with open(env_path, 'r', encoding='utf-8') as f:
            for linha in f:
                linha = linha.strip()
                if linha and not linha.startswith('#') and '=' in linha:
                    k, v = linha.split('=', 1)
                    linhas[k.strip()] = v.strip()

    linhas.update({
        'SUPABASE_URL': supabase_url,
        'SUPABASE_ANON_KEY': supabase_key,
        'PDV_SERIAL': serial_pdv,
        'PDV_CHAVE': chave,
        'COLEGIO_ID': colegio_id,
    })
    with open(env_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(f'{k}={v}' for k, v in linhas.items()) + '\n')

    # 3. Aplica no processo atual e força revalidação imediata (sem reiniciar).
    os.environ.update({
        'PDV_SERIAL': serial_pdv, 'PDV_CHAVE': chave, 'COLEGIO_ID': colegio_id,
    })
    try:
        from database_local import LocalDatabase
        from licenca_manager import LicencaManager
        local_db = LocalDatabase(os.path.join(basedir, 'pdv_local.db'))
        try:
            LicencaManager(
                db=local_db, serial_pdv=serial_pdv, chave_ativacao=chave,
                colegio_id=colegio_id, supabase_url=supabase_url, supabase_key=supabase_key,
            ).validar_licenca_online()
        finally:
            local_db.close()
    except Exception as exc:
        app.logger.warning(f'Ativação ok, mas estado offline não pôde ser gravado: {exc}')

    get_license_info(force_revalidate=True)
    app.logger.info(f'Ativação concluída para o cliente {colegio_id} (serial {serial_pdv}).')

    # Retorna resposta rica para a interface do cliente
    return jsonify({
        'sucesso': True,
        'mensagem': 'Licença ativada com sucesso!',
        'colegio_id': colegio_id,
        'serial_pdv': serial_pdv,
        'status_licenca': data.get('status_licenca', 'ativa'),
        'data_expiracao': data.get('data_expiracao')
    })

# Nova Rota: Redireciona links curtos (sem /scan) para o histórico ou ação correta
@app.route('/ativo/<string:notebook_id>')
def redirect_notebook_root(notebook_id):
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5)
    # Redireciona para a visualização de histórico/detalhes
    return redirect(url_for('inventory.historico', notebook_id=notebook_id))

@app.route('/ativo/<string:notebook_id>/scan')
def scan_notebook(notebook_id):
    if notebook_id.isdigit():
        notebook_id = notebook_id.zfill(5)
    if 'user_id' not in session:
        flash('Por favor, faça login.', 'warning')
        return redirect(url_for('auth.login', next=request.url))
    return redirect(url_for('movements.registrar_devolucao', auto_load=notebook_id))

@app.route('/ajuda')
@permission_required('perm_ajuda')
def ajuda():
    return render_template('ajuda.html')

@app.route('/desligar_sistema', methods=['POST'])
@permission_required('perm_config')
def desligar_sistema():
    import os
    import threading
    import time

    # 1. Limpa a sessão para forçar o pedido de senha quando voltar
    session.clear()

    # Aguarda 1 segundo para a página carregar a mensagem e "mata" o processo do servidor
    threading.Thread(target=lambda: (time.sleep(1), os._exit(0)), daemon=True).start()

    # 3. Retorna a tela que vai forçar o redirecionamento
    return render_template_string("""
    <html>
    <body style="background:#0f172a;color:white;text-align:center;font-family:sans-serif;padding-top:100px;">
        <h1 style="color:#ef4444;">Sistema encerrado</h1>
        <p style="color:#94a3b8;font-size:1.2rem;">O Acervo TI foi fechado neste computador.</p>
        <p style="color:#cbd5e1;">Você já pode fechar esta janela. Para voltar a usar, abra o Acervo TI pelo atalho.</p>
    </body>
    </html>
    """)

def mostrar_aviso_ao_usuario(titulo, texto):
    """Janela de aviso simples do Windows, para quando o sistema não consegue nem abrir a tela."""
    try:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, texto, titulo, 0x10)  # 0x10 = ícone de erro
        else:
            print(f'{titulo}: {texto}')
    except Exception:
        pass


def totem_esta_fixado():
    """True quando o administrador fixou o modo Totem (Configurações → Fixar Modo Totem)."""
    try:
        from models import ConfiguracaoSistema
        with app.app_context():
            cfg = db.session.get(ConfiguracaoSistema, 'totem_fixado')
            return bool(cfg and (cfg.valor == '1' or cfg.valor in ('1', 'True', 'true')))
    except Exception:
        app.logger.exception('Falha ao ler configuracao totem_fixado; abrindo modo normal.')
        return False


def abrir_navegador_do_sistema(cert_file):
    """Abre a tela do sistema no Chrome: o Totem (tela cheia travada) se estiver fixado, senão o painel.
    Usada na inicialização e quando o atalho é aberto com o sistema já rodando."""
    import platform
    totem_fixado = totem_esta_fixado()
    url = endereco_do_sistema(totem_fixado, servidor_local_ativo())
    if totem_fixado:
        app.logger.info('TOTEM FIXADO: abrindo Chrome em modo Kiosk.')
    else:
        app.logger.info('Totem nao fixado: abrindo dashboard normal.')

    # Windows: fecha SO o Chrome do totem (o Chrome pessoal nunca e fechado) e o reabre
    # confiando apenas no certificado local. O mesmo codigo e usado pelo botao "Fixar Totem".
    aberto = False
    if platform.system() == "Windows":
        try:
            aberto = abrir_chrome(totem_fixado, cert_file, log=app.logger.warning)
        except Exception:
            app.logger.exception('Falha ao abrir o Chrome do totem; usando o navegador padrao.')
    if not aberto:
        import webbrowser
        webbrowser.open(url)


def iniciar_servidor_local():
    """Abre a porta HTTP que so este computador alcanca (127.0.0.1), usada pelo Chrome do sistema.
    Mesmo sistema e mesmo banco da porta HTTPS da rede. Devolve o servidor, ou None se a porta
    estiver ocupada por outro programa (nesse caso o Chrome usa o HTTPS, como antes)."""
    import threading
    from werkzeug.serving import make_server
    try:
        servidor = make_server('127.0.0.1', PORTA_LOCAL, app, threaded=True)
    except (OSError, SystemExit) as erro:
        # Porta ocupada: o Werkzeug chama sys.exit(1) (SystemExit), que encerraria o sistema inteiro.
        app.logger.warning('Porta local %s indisponivel (%s); usando somente o HTTPS.', PORTA_LOCAL, erro)
        return None
    threading.Thread(target=servidor.serve_forever, daemon=True, name='servidor-local').start()
    app.logger.info('Servidor local ativo em http://127.0.0.1:%s (somente neste computador).', PORTA_LOCAL)
    return servidor


if __name__ == '__main__':
    try:
        if os.name == 'nt':
            import ctypes
            instance_mutex = ctypes.windll.kernel32.CreateMutexW(
                None, False, 'Global\\AcervoTI-Servidor-8080'
            )
            if ctypes.windll.kernel32.GetLastError() == 183:
                # Ja esta rodando (o servidor continua ativo mesmo se o Chrome foi fechado):
                # em vez de sair em silencio, traz a tela de volta e encerra so esta segunda abertura.
                print('O Sistema Acervo TI já está em execução neste computador.')
                abrir_navegador_do_sistema(os.path.join(basedir, 'cert_secure.pem'))
                sys.exit(0)

        # --- HTTPS SETUP (MODERNIZADO E CORRIGIDO) ---
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization
        import ipaddress
        from utils import obter_ip_local
        meu_ip = obter_ip_local()

        try:
            backup_path = create_database_backup(
                os.path.join(basedir, 'patrimonio_ti.db'),
                os.path.join(basedir, 'backups')
            )
            app.logger.info(f'Backup automático criado: {backup_path}')
        except FileNotFoundError:
            app.logger.warning('Backup automático ignorado: banco ainda não existe.')
        except Exception:
            app.logger.exception('Falha ao criar backup automático na inicialização.')

        # Cria o banco (instalação nova) ou o atualiza com cópia de segurança antes (versão nova).
        # Falhou? A cópia é devolvida e o sistema avisa em erro_critico.txt, sem perder dados.
        if not database_url:
            from banco_local import preparar_banco
            with app.app_context():
                db.engine.dispose()
                resumo_banco = preparar_banco(
                    os.path.join(basedir, 'patrimonio_ti.db'), db.metadata,
                    os.path.join(basedir, 'backups'), logger=app.logger,
                )
                app.logger.info('Preparo do banco local: %s', resumo_banco['acao'])
                db.engine.dispose()

        tentar_restauracao_automatica()
        start_background_sync()
        start_email_worker()

        cert_file = os.path.join(basedir, 'cert_secure.pem')
        key_file = os.path.join(basedir, 'key_secure.pem')
        ip_file = os.path.join(basedir, 'last_ip.txt')
        last_ip = ""
        if os.path.exists(ip_file):
            with open(ip_file, 'r') as f: last_ip = f.read().strip()

        if not os.path.exists(cert_file) or not os.path.exists(key_file) or last_ip != meu_ip:
            app.logger.info(f"Gerando novo certificado SSL para o IP: {meu_ip}") # Log
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            with open(key_file, "wb") as f:
                f.write(key.private_bytes(
                    encoding=serialization.Encoding.PEM, format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption()))

            subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"Sistema Acervo TI Local")])
            cert_builder = x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc)).not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
            cert_builder = cert_builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(u"localhost"), x509.IPAddress(ipaddress.ip_address(meu_ip)), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            cert = cert_builder.sign(key, hashes.SHA256()) # Fim do builder

            with open(cert_file, "wb") as f:
                f.write(cert.public_bytes(serialization.Encoding.PEM))
            with open(ip_file, "wt") as f: f.write(meu_ip)

        # NOVIDADE: Abre o navegador automaticamente
        import threading
        import time
        import subprocess
        import platform

        # A porta local precisa estar de pe ANTES de o Chrome abrir.
        iniciar_servidor_local()

        def open_browser():
            time.sleep(2)
            abrir_navegador_do_sistema(cert_file)

        threading.Thread(target=open_browser, daemon=True).start()

        print("\n" + "="*50)
        print(" SISTEMA INICIADO COM SUCESSO!")
        print(" O navegador abrira automaticamente em instantes.")
        print("="*50 + "\n")

        app.run(debug=False, use_reloader=False, threaded=True, host='0.0.0.0', port=8080, ssl_context=(cert_file, key_file))
    except ImportError as e:
        with open(os.path.join(basedir, "erro_critico.txt"), "w") as f: f.write(f"ERRO DE BIBLIOTECA: {e}")
    except Exception as e:
        import traceback
        with open(os.path.join(basedir, "erro_critico.txt"), "w") as f: f.write(f"ERRO FATAL:\n{traceback.format_exc()}")
        if type(e).__name__ == 'ErroAtualizacaoBanco':
            mostrar_aviso_ao_usuario(
                'Acervo TI',
                'Não foi possível concluir a atualização do sistema.\n\n'
                'Seus dados estão seguros e foram mantidos como estavam.\n'
                'Feche esta mensagem e entre em contato com o suporte, informando o arquivo erro_critico.txt '
                'que está na pasta do sistema.'
            )
