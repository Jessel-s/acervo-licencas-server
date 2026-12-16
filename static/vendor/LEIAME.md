# Bibliotecas de terceiros (servidas localmente)

Tudo o que as telas usam de bibliotecas, fontes e ícones fica nesta pasta, em **versão fixa**.
Nada é carregado da internet: o sistema abre igual com a internet fora do ar, e uma alteração
num site externo (CDN) não chega ao sistema do cliente.

Baixado em 16/12/2026 dos endereços oficiais indicados abaixo.

| Biblioteca | Versão | Arquivo(s) | Origem | Licença |
|---|---|---|---|---|
| jQuery | 3.7.0 | `jquery/` | code.jquery.com | MIT |
| DataTables | 1.13.6 | `datatables/css`, `datatables/js` | cdn.datatables.net | MIT |
| DataTables Buttons (+ HTML5, colVis) | 2.4.1 | `datatables/` | cdn.datatables.net | MIT |
| JSZip | 3.10.1 | `jszip/` | cdnjs.cloudflare.com | MIT ou GPLv3 |
| pdfmake (+ fontes) | 0.1.53 | `pdfmake/` | cdnjs.cloudflare.com | MIT |
| SweetAlert2 | 11.26.28 | `sweetalert2/` | cdn.jsdelivr.net (npm) | MIT |
| html5-qrcode | 2.3.9 | `html5-qrcode/` | cdn.jsdelivr.net (npm) | Apache 2.0 |
| qrcodejs | 1.0.0 | `qrcodejs/` | cdnjs.cloudflare.com | MIT |
| Chart.js | 4.6.3 | `chartjs/` | cdn.jsdelivr.net (npm) | MIT |
| IBM Plex Sans / Mono | v23 (Google Fonts) | `fonts/plex.css` | fonts.googleapis.com | SIL OFL 1.1 |
| Plus Jakarta Sans, JetBrains Mono, Inter | Google Fonts | `fonts/*.css` | fonts.googleapis.com | SIL OFL 1.1 |
| Material Icons Round | v109 (Google Fonts) | `fonts/material-icons-round.*` | fonts.googleapis.com | Apache 2.0 |

As fontes incluem só os conjuntos `latin` e `latin-ext` (cobrem o português).

## Como atualizar uma biblioteca
1. Baixe a nova versão do endereço oficial e coloque ao lado da antiga, com a versão no nome.
2. Troque o nome do arquivo nas telas (`templates/`) e atualize a tabela acima.
3. Teste as telas que usam a biblioteca (tabelas, popups, leitor de QR, gráficos) antes de remover a antiga.
4. Nunca volte a apontar para um endereço externo.
