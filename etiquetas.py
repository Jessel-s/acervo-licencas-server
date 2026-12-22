"""Motor único de etiquetas (Acervo e Almoxarifado).

Catálogo de modelos pré-configurados (térmicas e folhas A4). O layout se adapta ao tamanho do modelo e ao tipo de
código escolhido na hora de imprimir: QR, código de barras (Code 128) ou os dois. Se o código pedido não couber de
forma legível naquele modelo, o motor usa o que cabe e informa qual foi usado (nunca gera etiqueta ilegível).

A imagem sai em 8 pontos por mm (203 dpi, o padrão das térmicas) e é impressa em tamanho real (mm) pelo navegador.
"""
import base64
import io
import os
from dataclasses import dataclass, field

import qrcode
from PIL import Image, ImageDraw, ImageFont

import codigo_barras

PX_MM = 8
TIPOS_CODIGO = {'qr': 'QR Code', 'barras': 'Código de barras', 'ambos': 'QR e código de barras'}
PADRAO = 'd110'


@dataclass(frozen=True)
class Modelo:
    chave: str
    nome: str
    largura: float                 # mm
    altura: float                  # mm
    nota: str = ''
    folha: dict = field(default_factory=dict)   # vazio = térmica (uma etiqueta por página)

    @property
    def e_folha(self):
        return bool(self.folha)

    @property
    def px(self):
        return round(self.largura * PX_MM), round(self.altura * PX_MM)

    @property
    def descricao(self):
        base = f'{self.largura:g} × {self.altura:g} mm'
        return f'{base} · {self.nota}' if self.nota else base


def _folha(colunas, linhas, margem_sup, intervalo_h=2.5, intervalo_v=0.0):
    return {'colunas': colunas, 'linhas': linhas, 'margem_sup': margem_sup, 'intervalo_h': intervalo_h, 'intervalo_v': intervalo_v}


MODELOS = (
    Modelo('25x25', 'Quadrada pequena', 25, 25, 'térmica'),
    Modelo('30x20', 'Retangular pequena', 30, 20, 'térmica'),
    Modelo('d110', 'Padrão 40 × 30', 40, 30, 'Niimbot D110/D11 e similares'),
    Modelo('50x25', 'Retangular baixa', 50, 25, 'térmica'),
    Modelo('50x30', 'Retangular média', 50, 30, 'térmica'),
    Modelo('60x40', 'Média grande', 60, 40, 'Zebra, Elgin, Argox'),
    Modelo('70x50', 'Grande', 70, 50, 'térmica'),
    Modelo('80x50', 'Larga 80 mm', 80, 50, 'térmica de 80 mm'),
    Modelo('100x50', 'Larga 100 mm', 100, 50, 'Zebra, Elgin, Argox'),
    Modelo('a4-14', 'Folha A4 · 14 por folha', 99.1, 38.1, 'papel adesivo A4 (2 × 7)', _folha(2, 7, 15.1)),
    Modelo('a4-21', 'Folha A4 · 21 por folha', 63.5, 38.1, 'papel adesivo A4 (3 × 7)', _folha(3, 7, 15.1)),
    Modelo('a4-65', 'Folha A4 · 65 por folha', 38.1, 21.2, 'papel adesivo A4 (5 × 13)', _folha(5, 13, 10.7)),
)
_POR_CHAVE = {m.chave: m for m in MODELOS}


def modelo(chave):
    """Modelo pela chave; chave desconhecida volta ao padrão."""
    return _POR_CHAVE.get(chave) or _POR_CHAVE[PADRAO]


def tipo_codigo(valor):
    return valor if valor in TIPOS_CODIGO else 'qr'


def codigo_efetivo(m, pedido, barras_dados=None):
    """O que cabe com legibilidade no modelo. Barras exige largura; os dois exigem etiqueta mais alta."""
    pedido = tipo_codigo(pedido)
    if pedido in ('barras', 'ambos') and barras_dados is None:
        return 'qr'
    if pedido == 'ambos' and not (m.altura >= 25 and m.largura >= 38):
        pedido = 'barras' if m.largura >= 28 else 'qr'
    if pedido == 'barras' and m.largura < 28:
        pedido = 'qr'
    return pedido


# ---------------------------------------------------------------- fontes
def _caminhos_de_fonte():
    pasta_windows = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    raiz = os.path.dirname(os.path.abspath(__file__))
    return [os.path.join(raiz, 'arialbd.ttf'), os.path.join(pasta_windows, 'arialbd.ttf'),
            os.path.join(pasta_windows, 'segoeuib.ttf'), '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']


def fonte(tamanho):
    """Arial negrito do Windows (sem distribuir o arquivo); plano B: fonte embutida do Pillow no tamanho pedido."""
    tamanho = max(6, int(tamanho))
    for caminho in _caminhos_de_fonte():
        try:
            return ImageFont.truetype(caminho, tamanho)
        except OSError:
            continue
    return ImageFont.load_default(tamanho)


def _quebrar(texto, f, largura, max_linhas):
    palavras, linhas, atual = str(texto).split(), [], ''
    for p in palavras:
        teste = f'{atual} {p}'.strip()
        if f.getlength(teste) <= largura or not atual:
            atual = teste
        else:
            linhas.append(atual)
            atual = p
    linhas.append(atual)
    return linhas if len(linhas) <= max_linhas else None


def _ajustar(texto, largura, altura, max_linhas, tamanho_max):
    """Maior fonte em que o texto cabe na caixa (quebrando em até `max_linhas`); no mínimo, corta com reticências."""
    texto = str(texto or '').strip()
    tamanho = int(min(tamanho_max, altura))
    while tamanho >= 7:
        f = fonte(tamanho)
        linhas = _quebrar(texto, f, largura, max_linhas)
        passo = int(tamanho * 1.12)
        if linhas and len(linhas) * passo <= altura and all(f.getlength(l) <= largura for l in linhas):
            return f, linhas, passo
        tamanho -= 1
    f = fonte(7)
    cortado = texto
    while cortado and f.getlength(cortado + '…') > largura:
        cortado = cortado[:-1]
    return f, [cortado + '…' if cortado != texto else texto], 8


def _desenhar_texto(d, caixa, conteudo):
    x0, y0, x1, y1 = caixa
    largura, altura = x1 - x0, y1 - y0
    if largura < 10 or altura < 10:
        return
    blocos = [('titulo', 0.28, 2, 0.30), ('codigo', 0.42, 1, 0.62), ('subtitulo', 0.20, 2, 0.20), ('rodape', 0.10, 1, 0.12)]
    blocos = [b for b in blocos if str(conteudo.get(b[0]) or '').strip()]
    if not blocos:
        return
    soma = sum(b[1] for b in blocos)
    y = y0
    for chave, parte, linhas_max, escala in blocos:
        faixa = altura * parte / soma
        f, linhas, passo = _ajustar(conteudo[chave], largura, faixa, linhas_max, altura * escala + 4)
        for i, linha in enumerate(linhas):
            d.text((x0, y + i * passo), linha, font=f, fill='black')
        y += faixa


def _qr(dados, lado):
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_Q, box_size=1, border=1)
    qr.add_data(dados)
    qr.make(fit=True)
    modulos = qr.modules_count + 2
    caixa = max(1, lado // modulos)
    imagem = qr.make_image(fill_color='black', back_color='white').convert('RGB')
    imagem = imagem.resize((modulos * caixa, modulos * caixa), Image.NEAREST)   # módulos inteiros: nítido na térmica
    return imagem


def _barras(d, dados, caixa):
    """Desenha o Code 128 ocupando a caixa; devolve False se os módulos ficariam finos demais para ler."""
    x0, y0, x1, y1 = caixa
    larguras = codigo_barras.modulos(dados)
    total = sum(larguras) + 2 * codigo_barras.ZONA_SILENCIO
    modulo = (x1 - x0) // total
    if modulo < 2:
        return False
    inicio = x0 + ((x1 - x0) - total * modulo) // 2 + codigo_barras.ZONA_SILENCIO * modulo
    x = inicio
    for i, w in enumerate(larguras):
        if i % 2 == 0:
            d.rectangle([x, y0, x + w * modulo - 1, y1 - 1], fill='black')
        x += w * modulo
    return True


def renderizar(m, conteudo, pedido='qr'):
    """Imagem da etiqueta no tamanho do modelo. `conteudo`: titulo, codigo, subtitulo, rodape, qr_dados, barras_dados.
    Devolve (imagem, tipo de código realmente usado)."""
    usado = codigo_efetivo(m, pedido, conteudo.get('barras_dados'))
    barras_dados = conteudo.get('barras_dados')
    if usado in ('barras', 'ambos'):
        try:
            codigo_barras.modulos(barras_dados)
        except ValueError:
            usado = 'qr'
    largura, altura = m.px
    pad = max(6, round(min(largura, altura) * 0.06))
    imagem = Image.new('RGB', (largura, altura), 'white')
    d = ImageDraw.Draw(imagem)
    larga = largura / altura >= 1.3
    altura_barras = int(altura * (0.30 if usado == 'barras' else 0.26))

    def colocar_qr(lado, x, y):
        qr = _qr(conteudo['qr_dados'], lado)
        imagem.paste(qr, (x + (lado - qr.width) // 2, y + (lado - qr.height) // 2))
        return qr.width

    def tentar_barras(caixa):
        if not _barras(d, barras_dados, caixa):
            raise _BarrasFinas

    try:
        if usado == 'qr':
            if larga:
                lado = altura - 2 * pad
                colocar_qr(lado, pad, pad)
                _desenhar_texto(d, (2 * pad + lado, pad, largura - pad, altura - pad), conteudo)
            else:
                lado = min(largura - 2 * pad, int(altura * 0.58))
                colocar_qr(lado, (largura - lado) // 2, pad)
                _desenhar_texto(d, (pad, 2 * pad + lado, largura - pad, altura - pad), conteudo)
        elif usado == 'barras':
            tentar_barras((pad, altura - pad - altura_barras, largura - pad, altura - pad))
            _desenhar_texto(d, (pad, pad, largura - pad, altura - 2 * pad - altura_barras), conteudo)
        else:   # ambos
            if larga:
                lado = altura - 2 * pad
                colocar_qr(lado, pad, pad)
                esquerda = 2 * pad + lado
                tentar_barras((esquerda, altura - pad - altura_barras, largura - pad, altura - pad))
                _desenhar_texto(d, (esquerda, pad, largura - pad, altura - 2 * pad - altura_barras), conteudo)
            else:
                lado = int(altura * 0.40)
                colocar_qr(lado, (largura - lado) // 2, pad)
                tentar_barras((pad, altura - pad - altura_barras, largura - pad, altura - pad))
                _desenhar_texto(d, (pad, 2 * pad + lado, largura - pad, altura - 2 * pad - altura_barras), conteudo)
    except _BarrasFinas:
        # Código longo demais para as barras ficarem legíveis neste tamanho: refaz só com QR.
        return renderizar(m, conteudo, 'qr')[0], 'qr'
    return imagem, usado


class _BarrasFinas(Exception):
    pass


# ---------------------------------------------------------------- conteúdo de cada módulo
def conteudo_ativo(ativo_id, tipo, url):
    """Acervo: equipamento. Barras levam o número do equipamento (o leitor USB já entende)."""
    return {'titulo': (tipo or '').upper() or None, 'codigo': ativo_id, 'qr_dados': url, 'barras_dados': ativo_id}


def conteudo_produto(produto):
    local = produto.endereco.codigo if produto.endereco else ''
    return {'codigo': produto.sku, 'subtitulo': produto.nome,
            'rodape': ' · '.join(x for x in (produto.unidade, local) if x),
            'qr_dados': produto.sku, 'barras_dados': produto.sku}


def conteudo_endereco(endereco, prefixo='END:'):
    return {'codigo': endereco.codigo, 'subtitulo': endereco.descricao, 'rodape': 'ENDEREÇO',
            'qr_dados': prefixo + endereco.codigo, 'barras_dados': endereco.codigo}


def paginas(m, imagens):
    """Agrupa as imagens por página: folha A4 = colunas × linhas por página; térmica = uma por página."""
    por_pagina = m.folha['colunas'] * m.folha['linhas'] if m.e_folha else 1
    return [imagens[i:i + por_pagina] for i in range(0, len(imagens), por_pagina)]


def geometria_folha(m):
    f = m.folha
    esquerda = (210 - f['colunas'] * m.largura - (f['colunas'] - 1) * f['intervalo_h']) / 2
    return {**f, 'margem_esq': round(max(esquerda, 0), 2)}


def para_data_uri(imagem):
    buf = io.BytesIO()
    imagem.save(buf, format='PNG', dpi=(203, 203))
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')
