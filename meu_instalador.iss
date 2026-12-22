; A versao e AUTOMATICA: o build_seguro.py grava blindado\versao.iss (1.0.N, N = numero de commits). Nao edite aqui.
#if FileExists(SourcePath + "blindado\versao.iss")
  #include "blindado\versao.iss"
#else
  #error Falta blindado\versao.iss. Rode o build_seguro.py antes de compilar o instalador.
#endif

[Setup]
; Configurações Gerais do Instalador
; AppId garante que futuras atualizações substituam a versão antiga corretamente
AppId={{A949E7B3-7330-4DDA-B27D-6ABF66B4991E}
AppName=Acervo TI
AppVersion={#VersaoApp}
VersionInfoVersion={#VersaoApp}
AppPublisher=Seu Nome ou Sua Empresa
DefaultDirName={autopf}\Acervo TI
DefaultGroupName=Acervo TI
DisableProgramGroupPage=yes
OutputDir=InstaladorFinal
OutputBaseFilename=Instalar_AcervoTI
Compression=lzma2/ultra64
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
; Fecha o Acervo TI sozinho durante a atualizacao (senao o Windows trava os arquivos em uso)
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\AcervoTI.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Dirs]
; [IMPORTANTE] Concede permissão total de escrita na pasta de instalação.
; Necessário para que o sistema possa criar/modificar o banco de dados (patrimonio_ti.db),
; a licença (licenca.key) e os logs (sistema_erros.log) sem erros de "Acesso Negado".
Name: "{app}"; Permissions: users-full

[Tasks]
; Opção para criar atalho na área de trabalho
Name: "desktopicon"; Description: "Criar um atalho na Área de Trabalho"; GroupDescription: "Ícones Adicionais:"

[Files]
; Copia TODO o conteúdo da pasta de build (gerada pelo build_seguro.py) para a pasta de instalação do cliente.
; A flag 'recursesubdirs' garante que as pastas 'templates' e 'static' sejam incluídas.
Source: "blindado\dist\AcervoTI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "blindado\dist\ConfigurarCliente.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "blindado\.env.example"; DestDir: "{app}"; Flags: ignoreversion
; Configuracao publica (URL e chave anon do Supabase). So e criada se NAO existir um .env:
; reinstalar ou atualizar nunca sobrescreve a ativacao do cliente. O .env tambem nao e apagado ao desinstalar.
Source: "blindado\instalacao.env"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
; Cria os atalhos no Menu Iniciar e na Área de Trabalho
Name: "{group}\Acervo TI"; Filename: "{app}\AcervoTI.exe"
Name: "{group}\Desinstalar Acervo TI"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Acervo TI"; Filename: "{app}\AcervoTI.exe"; Tasks: desktopicon

[Run]
; Libera o sistema no Firewall do Windows somente para a rede local (celular, tablet e totem acessam a porta 8080).
; A regra antiga e removida antes, para nao duplicar ao reinstalar.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Acervo TI"""; Flags: runhidden; StatusMsg: "Configurando o Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Acervo TI"" dir=in action=allow program=""{app}\AcervoTI.exe"" enable=yes profile=any remoteip=localsubnet"; Flags: runhidden; StatusMsg: "Configurando o Firewall..."
; Abre o sistema ao final. A ativacao do cliente e feita dentro do proprio sistema (tela de ativacao).
Filename: "{app}\AcervoTI.exe"; Description: "Abrir o Acervo TI agora"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Acervo TI"""; Flags: runhidden; RunOnceId: "RemoverRegraFirewall"
