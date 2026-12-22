import os
import subprocess
import shutil
import sys

# Garante que o script rode na pasta correta do projeto, independente de onde for chamado
os.chdir(os.path.abspath(os.path.dirname(__file__)))

# Uso:  python build_seguro.py                    -> build oficial, com PyArmor (precisa de licenca paga do PyArmor)
#       python build_seguro.py --sem-blindagem    -> build SEM PyArmor (codigo legivel): so para teste interno
SEM_BLINDAGEM = "--sem-blindagem" in sys.argv

print("=== INICIANDO BLINDAGEM E COMPILACAO DO ACERVO TI ===")
if SEM_BLINDAGEM:
    print("*** MODO SEM BLINDAGEM: o codigo fica legivel. Use apenas para teste interno. ***")

# 1. Instalar ferramentas garantindo que estão atualizadas
print("\n1. Instalando todas as dependencias do projeto via requirements.txt...")
subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])

# 2. Obfuscar o código fonte
print("\n2. Blindando o codigo fonte com PyArmor...")
arquivos_py = (
    "app.py auth.py database.py inventory.py maintenance.py movements.py settings.py "
    "storeroom.py storeroom_inventory.py storeroom_recebimento.py produto_codigos.py estoque_indicadores.py storeroom_notas.py utils.py models.py availability.py backup.py database_local.py "
    "licenca_manager.py supabase_login.py supabase_session.py sync_queue.py "
    "sync_supabase.py restaurar_supabase.py configurar_cliente.py email_cupom.py "
    "banco_local.py exportar_dados.py navegador_totem.py restauracao_nuvem.py auditoria.py entrada_totem.py codigo_barras.py etiquetas.py mensagens.py versao.py"
)
if SEM_BLINDAGEM:
    os.makedirs("blindado", exist_ok=True)
    for arquivo in arquivos_py.split():
        shutil.copy2(arquivo, os.path.join("blindado", arquivo))
else:
    subprocess.run(f"pyarmor gen -O blindado {arquivos_py}", shell=True)

# 2b. Versao automatica: BASE.N (N = commits do projeto). Vai para o sistema (versao_gerada.py) e para o Inno Setup (versao.iss).
import versao as _versao
numero_versao, commit_versao, data_versao = _versao.calcular_do_git()
with open(os.path.join("blindado", "versao_gerada.py"), "w", encoding="utf-8", newline="\n") as arq:
    arq.write(f'NUMERO = "{numero_versao}"\nCOMMIT = "{commit_versao}"\nDATA = "{data_versao}"\n')
with open(os.path.join("blindado", "versao.iss"), "w", encoding="utf-8", newline="\r\n") as arq:
    arq.write(f'#define VersaoApp "{numero_versao}"\r\n')
print(f"\n2b. Versao desta entrega: {numero_versao} (commit {commit_versao}, {data_versao})")

# 3. Copiar interface e pastas necessárias
print("\n3. Copiando arquivos de interface para a area segura...")
for pasta in ['templates', 'static']:
    if os.path.exists(pasta):
        shutil.copytree(pasta, f"blindado/{pasta}", dirs_exist_ok=True)

    shutil.copy2('.env.example', 'blindado/.env.example')

# 3b. Configuracao publica do instalador (URL e chave anon). Para o build se a chave nao for publica.
print("\n3b. Gerando a configuracao publica do instalador...")
try:
    from config_instalador import montar_configuracao, ErroConfiguracaoInstalador
    conteudo_env = montar_configuracao(".env")
except ErroConfiguracaoInstalador as erro:
    print(f"\n[ERRO CRITICO] {erro}")
    print("Defina SUPABASE_URL e SUPABASE_ANON_KEY (chave anon) no .env da pasta do projeto e rode de novo.")
    exit(1)
with open(os.path.join("blindado", "instalacao.env"), "w", encoding="utf-8", newline="\n") as arquivo_env:
    arquivo_env.write(conteudo_env)

# 4. Encontrar a biblioteca criptografada que o PyArmor gera
runtime_folder = None
if not SEM_BLINDAGEM:
    try:
        runtime_folder = [f for f in os.listdir('blindado') if f.startswith('pyarmor_runtime_')][0]
    except IndexError:
        print("Erro: Pasta do PyArmor runtime nao encontrada. A blindagem falhou.")
        exit(1)

# 5. Compilar tudo em .exe usando PyInstaller
print("\n4. Gerando o Executavel (.exe) protegido...")
os.chdir('blindado')

# --- CORREÇÃO CRÍTICA: Força a inclusão da DLL do Python ---
# PyInstaller pode se perder com o código ofuscado e não incluir o motor principal do Python.
py_version_str = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
python_dll_path = os.path.join(os.path.dirname(sys.executable), py_version_str)

if not os.path.exists(python_dll_path):
    print(f"\n[ERRO CRÍTICO] A DLL do Python '{py_version_str}' não foi encontrada em '{os.path.dirname(sys.executable)}'.")
    print("O build não pode continuar. Verifique a integridade da sua instalação do Python.")
    exit(1)

pyinstaller_args = [
    'pyinstaller',
    '--name', 'AcervoTI',
    '--add-data', 'templates;templates',
    '--add-data', 'static;static',
    '--add-data', '../templates/ticket_58mm.html;templates', # Inclui o template usado pela rota de impressão
    '--add-data', '../license_secret.bin;.', # CRÍTICO: Inclui a chave secreta para validação de licença
    '--add-data', '../arialbd.ttf;.',
    '--add-binary', f'{python_dll_path};.',
    '--icon', '../static/icone_acervo.ico',
    '--windowed',
    # Layout "tudo ao lado do .exe": o sistema procura templates, static e fontes ao lado do executavel.
    # (Sem isto, o PyInstaller 6 poe tudo em _internal e as telas nao sao encontradas.)
    '--contents-directory', '.',
    # Pacotes instalados no Python mas que o sistema nao usa (reduzem ~80 MB do instalador).
    '--exclude-module', 'PyQt6', '--exclude-module', 'MySQLdb',
    '--noconfirm',
    # Lista de imports ocultos para o PyInstaller encontrar dentro do código blindado
    # Coleta de dados de pacotes complexos
    '--collect-data', 'lxml',
    '--collect-data', 'pytz',
    '--collect-data', 'tzdata',
    # Imports que o PyInstaller pode ter dificuldade de achar em código ofuscado
    '--hidden-import', 'cryptography',
    '--hidden-import', 'cryptography.fernet',
    '--hidden-import', 'PIL.Image',
    '--hidden-import', 'pandas._libs.tslibs.base',
    '--hidden-import', 'werkzeug.security',
    '--hidden-import', 'logging.handlers',
    '--hidden-import', 'requests',
    '--hidden-import', 'serial',
    '--hidden-import', 'serial.tools.list_ports',
    '--hidden-import', 'dotenv',
    '--hidden-import', 'supabase',
    # Módulos do próprio projeto
    '--hidden-import', 'auth', '--hidden-import', 'database', '--hidden-import', 'inventory',
    '--hidden-import', 'utils', '--hidden-import', 'maintenance', '--hidden-import', 'movements', '--hidden-import', 'storeroom', '--hidden-import', 'storeroom_inventory', '--hidden-import', 'storeroom_recebimento', '--hidden-import', 'produto_codigos', '--hidden-import', 'estoque_indicadores', '--hidden-import', 'storeroom_notas',
    '--hidden-import', 'settings', '--hidden-import', 'models', '--hidden-import', 'availability', '--hidden-import', 'backup',
    '--hidden-import', 'database_local', '--hidden-import', 'licenca_manager', '--hidden-import', 'supabase_login',
    '--hidden-import', 'supabase_session', '--hidden-import', 'sync_queue', '--hidden-import', 'sync_supabase', '--hidden-import', 'email_cupom',
    '--hidden-import', 'banco_local', '--hidden-import', 'exportar_dados', '--hidden-import', 'navegador_totem', '--hidden-import', 'restauracao_nuvem', '--hidden-import', 'auditoria', '--hidden-import', 'entrada_totem', '--hidden-import', 'codigo_barras', '--hidden-import', 'etiquetas', '--hidden-import', 'mensagens', '--hidden-import', 'versao', '--hidden-import', 'versao_gerada',
    # Arquivo de entrada
    'app.py'
]
if runtime_folder:
    pyinstaller_args[1:1] = ['--add-data', f'{runtime_folder};{runtime_folder}']

try:
    subprocess.run(pyinstaller_args, check=True)
    subprocess.run([
        'pyinstaller', '--name', 'ConfigurarCliente', '--console', '--onefile', '--noconfirm',
        '--hidden-import', 'cryptography.fernet', '--hidden-import', 'dotenv',
        'configurar_cliente.py',
    ], check=True)
except subprocess.CalledProcessError:
    print("\n[ERRO CRITICO] A compilacao falhou! Verifique os erros no texto acima.")
    exit(1)

print("\n=== SUCESSO! ===")
print(f"Seu sistema blindado esta pronto na pasta: {os.path.abspath(os.path.join('dist', 'AcervoTI'))}")