from flask import Blueprint, render_template, request, redirect, url_for, flash, session, g, jsonify, current_app
import os
import threading
import time
from werkzeug.security import check_password_hash, generate_password_hash
from functools import wraps
from datetime import datetime
from urllib.parse import urlparse
from models import db, Usuario
from supabase_session import SupabaseSessionStore
from sync_queue import enqueue_user
from auditoria import registrar_evento_sistema

try:
    from supabase_login import sign_in_with_supabase, request_password_reset
except Exception:
    sign_in_with_supabase = None
    request_password_reset = None

auth_bp = Blueprint('auth', __name__)


class DeviceTenantMismatchError(Exception):
    pass


# --- Limite de tentativas de senha (login, desbloqueio e saída do totem) ---
# Conta só as falhas recentes. Cada usuário+computador tem 5 tentativas a cada 15 minutos;
# um mesmo computador da rede tem 20 (cobre quem testa vários usuários). Fica na memória:
# reiniciar o sistema zera, o que é aceitável para uma proteção contra adivinhação.
LOGIN_MAX_POR_USUARIO = 5
LOGIN_MAX_POR_ORIGEM = 20
LOGIN_JANELA_SEGUNDOS = 15 * 60
_login_falhas = {}
_login_lock = threading.Lock()


def _chaves_tentativa(username):
    origem = request.remote_addr or '?'
    return (f"u|{(username or '').strip().lower()}|{origem}", f"o|{origem}")


def _agora():
    return time.monotonic()


def login_segundos_bloqueado(username):
    """0 se pode tentar; senão, quantos segundos faltam para a próxima tentativa."""
    agora = _agora()
    restante = 0
    with _login_lock:
        for chave, limite in zip(_chaves_tentativa(username), (LOGIN_MAX_POR_USUARIO, LOGIN_MAX_POR_ORIGEM)):
            instantes = [t for t in _login_falhas.get(chave, []) if agora - t < LOGIN_JANELA_SEGUNDOS]
            _login_falhas[chave] = instantes
            if len(instantes) >= limite:
                restante = max(restante, int(LOGIN_JANELA_SEGUNDOS - (agora - instantes[len(instantes) - limite])) + 1)
        if not _login_falhas.get(_chaves_tentativa(username)[0]):
            _login_falhas.pop(_chaves_tentativa(username)[0], None)
    return restante


def login_registrar_falha(username):
    agora = _agora()
    with _login_lock:
        for chave in _chaves_tentativa(username):
            _login_falhas.setdefault(chave, []).append(agora)
        if len(_login_falhas) > 5000:  # nunca cresce sem limite
            for chave in [c for c, v in _login_falhas.items() if not v or agora - v[-1] >= LOGIN_JANELA_SEGUNDOS]:
                _login_falhas.pop(chave, None)


def login_limpar_falhas(username):
    with _login_lock:
        _login_falhas.pop(_chaves_tentativa(username)[0], None)


def _mensagem_bloqueio(segundos):
    minutos = max(1, (segundos + 59) // 60)
    return f"Muitas tentativas. Aguarde {minutos} minuto{'s' if minutos != 1 else ''} e tente de novo."


# --- "Esqueci minha senha": limite local de pedidos (além do limite do próprio Supabase) ---
_RESET_MAX_POR_JANELA = 3
_RESET_JANELA_SEGUNDOS = 300
_reset_tentativas = []  # instantes (time.monotonic) dos pedidos recentes, para qualquer e-mail


def _reset_pode_pedir(agora=None):
    """True se ainda cabe um pedido de recuperação; registra o pedido quando cabe."""
    agora = time.monotonic() if agora is None else agora
    _reset_tentativas[:] = [t for t in _reset_tentativas if agora - t < _RESET_JANELA_SEGUNDOS]
    if len(_reset_tentativas) >= _RESET_MAX_POR_JANELA:
        return False
    _reset_tentativas.append(agora)
    return True


def _reset_email_valido(email):
    email = (email or '').strip()
    return bool(email) and len(email) <= 254 and ' ' not in email and email.count('@') == 1 \
        and '.' in email.split('@')[1]


def _validate_device_tenant(profile):
    device_tenant_id = os.getenv('COLEGIO_ID')
    if device_tenant_id and profile.get('colegio_id') != device_tenant_id:
        raise DeviceTenantMismatchError(
            'Este dispositivo está vinculado a outro cliente e não pode acessar seus dados locais.'
        )


def _permissions_for_role(role):
    permissions = {
        'perm_movimentacao': False,
        'perm_cadastro': False,
        'perm_config': False,
        'perm_kiosk': False,
        'perm_chamados': False,
        'perm_ajuda': True,
        'perm_almoxarifado': False,
    }
    if role == 'admin_geral':
        return {key: True for key in permissions}
    if role == 'gestor_colegio':
        permissions.update({
            'perm_movimentacao': True,
            'perm_cadastro': True,
            'perm_chamados': True,
            'perm_almoxarifado': True,
        })
    elif role == 'tecnico_ti':
        permissions.update({
            'perm_movimentacao': True,
            'perm_cadastro': True,
            'perm_chamados': True,
            'perm_almoxarifado': True,
        })
    return permissions

def _entrar_com_supabase(username, password):
    """Confere e-mail e senha no Supabase Auth (o mesmo caminho do login e das telas do totem).

    Devolve o resultado validado, ou None quando o Supabase nao esta disponivel ou recusou a conta
    (quem chama tenta entao o usuario local). Levanta DeviceTenantMismatchError se a conta
    pertence a outro cliente que nao o deste computador."""
    if sign_in_with_supabase is None or not username or not password:
        return None
    try:
        resultado = sign_in_with_supabase(username, password)
        perfil = resultado['profile']
        if not perfil:
            raise ValueError('Usuário autenticado sem perfil de acesso.')
        _validate_device_tenant(perfil)
        if not resultado['access_token'] or not resultado['refresh_token']:
            raise ValueError('Sessão de autenticação indisponível.')
        return resultado
    except DeviceTenantMismatchError:
        raise
    except Exception as erro:
        # CORREÇÃO: registra o motivo real da falha no log em vez de engolir o erro.
        from flask import current_app
        current_app.logger.warning('Falha no login via Supabase para %s: %s', username, erro)
        return None


def _iniciar_sessao_supabase(resultado):
    """Abre a sessao do sistema para uma conta do Supabase ja validada por _entrar_com_supabase."""
    perfil = resultado['profile']
    SupabaseSessionStore().save(resultado['access_token'], resultado['refresh_token'])
    session.clear()
    session.permanent = True
    session['user_id'] = resultado['user_id']
    session['username'] = resultado['email']
    session['supabase_auth'] = True
    session['colegio_id'] = perfil['colegio_id']
    session['papel'] = perfil['papel']
    session.update(_permissions_for_role(perfil['papel']))
    session['modules'] = getattr(g, 'modules', {})


def _destino_apos_login(next_url):
    """Tela que a pessoa tentou abrir antes de entrar (ex.: /kiosk), se for do proprio sistema.
    Devolve None para enderecos de outro site, do proprio login ou invalidos (vai ao painel)."""
    if not next_url or '\\' in next_url:
        return None
    analisado = urlparse(next_url)
    if analisado.netloc and analisado.netloc != request.host:
        return None
    caminho = analisado.path or '/'
    if not caminho.startswith('/') or caminho.startswith('//'):
        return None
    if caminho in ('/login', '/logout') or caminho.startswith('/login/'):
        return None
    return caminho + (f'?{analisado.query}' if analisado.query else '')


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Por favor, faça login para acessar esta página.', 'warning')
            session['next_url'] = request.url
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function

def api_login_required(f):
    """Como login_required, mas para rotas de API: responde 401 em JSON (sem redirecionar)."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"sucesso": False, "autorizado": False, "mensagem": "Sessão expirada. Entre novamente."}), 401
        return f(*args, **kwargs)
    return decorated_function


def permission_required(permission):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                session['next_url'] = request.url
                return redirect(url_for('auth.login'))
            if not session.get(permission):
                flash('Acesso negado. Você não tem permissão para realizar esta ação.', 'error')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

@auth_bp.route('/logout')
def logout():
    SupabaseSessionStore().clear()
    session.clear()
    return redirect(url_for('auth.login'))

RESET_MSG_NEUTRA = 'Se este e-mail estiver cadastrado, enviamos as instruções para criar uma nova senha. Confira também o spam.'


@auth_bp.route('/login/esqueci-senha', methods=('GET', 'POST'))
def esqueci_senha():
    """Pede o e-mail de redefinição ao Supabase. A resposta é sempre a mesma, exista ou não o e-mail."""
    enviado = False
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        if not _reset_email_valido(email):
            flash('Informe o e-mail de acesso.', 'error')
        elif request_password_reset is None:
            flash('Recuperação de senha indisponível neste computador. Peça ao administrador para redefinir.', 'error')
        elif not _reset_pode_pedir():
            flash('Muitos pedidos seguidos. Aguarde alguns minutos e tente de novo.', 'error')
        else:
            try:
                request_password_reset(email)
                enviado = True
            except Exception as erro:
                from flask import current_app
                current_app.logger.warning('Falha ao pedir recuperação de senha: %s', erro)
                texto = str(erro).lower()
                if 'rate limit' in texto or 'too many' in texto or 'security purposes' in texto:
                    flash('Já enviamos um e-mail há pouco. Aguarde 1 minuto e tente de novo.', 'error')
                elif 'connect' in texto or 'network' in texto or 'timed out' in texto or 'resolve' in texto:
                    flash('Sem internet. Conecte-se para recuperar a senha.', 'error')
                else:
                    # Não revela se o e-mail existe: mesma resposta de sucesso.
                    enviado = True
    return render_template('esqueci_senha.html', enviado=enviado, mensagem=RESET_MSG_NEUTRA)


@auth_bp.route('/login', methods=('GET', 'POST'))
def login():
    # CORREÇÃO DEFINITIVA: Verifica o status da licença ANTES de processar o login.
    # Se estiver expirada, redireciona para a tela de bloqueio imediatamente.
    from app import get_license_info
    status, _, _ = get_license_info() # Não força revalidação aqui, pois o before_request já fará isso.
    if status in ['EXPIRED', 'INVALID']: # CORREÇÃO: Bloqueia também se a licença for INVÁLIDA
        return redirect(url_for('ativacao'))

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        # Guardado ANTES de abrir a sessao (abrir a sessao limpa tudo, inclusive este destino).
        destino = _destino_apos_login(session.get('next_url'))

        espera = login_segundos_bloqueado(username)
        if espera:
            flash(_mensagem_bloqueio(espera), 'error')
            return render_template('login.html')

        # Primeiro tenta autenticar no Supabase quando configurado.
        try:
            resultado_supabase = _entrar_com_supabase(username, password)
        except DeviceTenantMismatchError as error:
            flash(str(error), 'error')
            return render_template('login.html')
        if resultado_supabase:
            login_limpar_falhas(username)
            _iniciar_sessao_supabase(resultado_supabase)
            registrar_evento_sistema('Login', 'Entrada pela conta da Central.', operador=username)
            # Computador novo ou reinstalacao: banco local vazio -> traz os dados da nuvem (em segundo plano).
            from restauracao_nuvem import iniciar_em_segundo_plano
            iniciar_em_segundo_plano(current_app.logger)
            if destino and urlparse(destino).path == '/kiosk' and not g.modules.get('kiosk', False):
                flash('Módulo Totem não licenciado. Acesso redirecionado para o painel principal.', 'warning')
                destino = None
            if destino:
                return redirect(destino)
            flash('Login realizado com autenticação Supabase.', 'success')
            return redirect(url_for('dashboard'))

        user = Usuario.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):
            login_limpar_falhas(username)
            user.last_login = datetime.now()
            db.session.commit()
            try:
                enqueue_user(user, "upsert")
            except Exception:
                pass
            registrar_evento_sistema('Login', 'Entrada no sistema.', operador=user.username)

            session.clear()
            session.permanent = True
            session['user_id'] = user.id
            if hasattr(g, 'modules'):
                session['modules'] = g.modules

            session['username'] = user.username
            session['perm_movimentacao'] = user.perm_movimentacao
            session['perm_cadastro'] = user.perm_cadastro
            session['perm_config'] = user.perm_config
            session['perm_kiosk'] = user.perm_kiosk
            session['perm_chamados'] = user.perm_chamados
            session['perm_ajuda'] = user.perm_ajuda
            session['perm_almoxarifado'] = user.perm_almoxarifado

            if destino and urlparse(destino).path == '/kiosk' and not session.get('modules', {}).get('kiosk', False):
                flash('Módulo Totem não licenciado. Acesso redirecionado para o painel principal.', 'warning')
                return redirect(url_for('dashboard'))
            # Cliente (só totem): sempre entra direto no totem, sem tela principal.
            if user.perm_kiosk and not user.perm_config:
                if not session.get('modules', {}).get('kiosk', False):
                    flash('Módulo Totem não licenciado. Contate o suporte.', 'error')
                    session.clear()
                    return render_template('login.html')
                return redirect(url_for('kiosk_home'))
            if destino:
                return redirect(destino)
            return redirect(url_for('dashboard'))
        else:
            login_registrar_falha(username)
            registrar_evento_sistema('Login recusado', 'Usuário ou senha inválidos.', operador=str(username)[:40])
            flash('E-mail/usuário ou senha inválidos. Para contas criadas pela Central, use o e-mail de acesso do administrador, não o e-mail comercial.', 'error')

    return render_template('login.html')

@auth_bp.route('/api/kiosk_unlock', methods=['POST'])
def kiosk_unlock():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False})
    username = data.get('username')
    password = data.get('password')
    espera = login_segundos_bloqueado(username)
    if espera:
        return jsonify({"success": False, "msg": _mensagem_bloqueio(espera)})
    # Contas criadas pela Central existem so no Supabase: confere la primeiro, depois o usuario local.
    try:
        resultado_supabase = _entrar_com_supabase(username, password)
    except DeviceTenantMismatchError as error:
        return jsonify({"success": False, "msg": str(error)})
    if resultado_supabase:
        login_limpar_falhas(username)
        _iniciar_sessao_supabase(resultado_supabase)
        registrar_evento_sistema('Login', 'Desbloqueio do totem pela conta da Central.', operador=username)
        return jsonify({"success": True})
    user = Usuario.query.filter_by(username=username).first()
    if user and check_password_hash(user.password, password or ''):
        login_limpar_falhas(username)
        # ATUALIZA O HORÁRIO DO ÚLTIMO LOGIN
        user.last_login = datetime.now()
        db.session.commit()
        registrar_evento_sistema('Login', 'Desbloqueio do totem.', operador=user.username)

        session.clear()
        session.permanent = True
        session['user_id'] = user.id
        session['username'] = user.username
        session['perm_movimentacao'] = user.perm_movimentacao
        session['perm_cadastro'] = user.perm_cadastro
        session['perm_config'] = user.perm_config
        session['perm_kiosk'] = user.perm_kiosk
        session['perm_chamados'] = user.perm_chamados
        session['perm_ajuda'] = user.perm_ajuda
        session['perm_almoxarifado'] = user.perm_almoxarifado

        return jsonify({"success": True})
    login_registrar_falha(username)
    registrar_evento_sistema('Login recusado', 'Desbloqueio do totem com usuário ou senha inválidos.', operador=str(username)[:40])
    return jsonify({"success": False})

@auth_bp.route('/api/kiosk_exit', methods=['POST'])
def kiosk_exit():
    """Desliga o modo Totem e devolve o PC para o Dashboard se for Admin"""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "msg": "Dados vazios"})
    username = data.get('username')
    password = data.get('password')
    espera = login_segundos_bloqueado(username)
    if espera:
        return jsonify({"success": False, "msg": _mensagem_bloqueio(espera)})
    # Contas criadas pela Central existem so no Supabase: confere la primeiro, depois o usuario local.
    try:
        resultado_supabase = _entrar_com_supabase(username, password)
    except DeviceTenantMismatchError as error:
        return jsonify({"success": False, "msg": str(error)})
    if resultado_supabase:
        login_limpar_falhas(username)
        if _permissions_for_role(resultado_supabase['profile']['papel'])['perm_config']:
            _iniciar_sessao_supabase(resultado_supabase)
            return jsonify({"success": True})
        return jsonify({"success": False, "msg": "Apenas Administradores podem desligar o Totem."})
    user = Usuario.query.filter_by(username=username).first()
    if user and check_password_hash(user.password, password or ''):
        login_limpar_falhas(username)
        if user.perm_config:
            # ATUALIZA O HORÁRIO DO ÚLTIMO LOGIN
            user.last_login = datetime.now()
            db.session.commit()

            session.clear()
            session.permanent = True
            session['user_id'] = user.id
            # CORREÇÃO: Transfere os módulos da licença para a sessão do usuário
            if hasattr(g, 'modules'):
                session['modules'] = g.modules
            session['username'] = user.username
            session['perm_movimentacao'] = user.perm_movimentacao
            session['perm_cadastro'] = user.perm_cadastro
            session['perm_config'] = user.perm_config
            session['perm_kiosk'] = user.perm_kiosk
            session['perm_chamados'] = user.perm_chamados
            session['perm_ajuda'] = user.perm_ajuda
            session['perm_almoxarifado'] = user.perm_almoxarifado

            return jsonify({"success": True})
        else:
            return jsonify({"success": False, "msg": "Apenas Administradores podem desligar o Totem."})
    login_registrar_falha(username)
    registrar_evento_sistema('Login recusado', 'Saída do totem com usuário ou senha inválidos.', operador=str(username)[:40])
    return jsonify({"success": False, "msg": "Credenciais inválidas."})

@auth_bp.route('/api/current_user')
def current_user():
    """Informa ao JavaScript quem está usando a tela agora"""
    if 'user_id' in session:
        return jsonify({
            "logged_in": True,
            "username": session.get('username'),
            "is_admin": session.get('perm_config') == 1
        })
    return jsonify({"logged_in": False})