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
TIPOS_CODIGO = {'barras': 'Código de barras', 'qr': 'QR Code', 'ambos': 'Código de barras e QR'}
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
    return valor if valor in TIPOS_CODIGO else 'barras'


def codigo_efetivo(m, pedido, barras_dados=None):
    """O que cabe com legibilidade no modelo. Barras exige largura; os dois exigem etiqueta mais alta."""
    pedido = tipo_codigo(pedido)
    if pedido in ('barras', 'ambos') and not barras_dados:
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
    """Desenha o codigo de barras (EAN-13 ou Code 128) preenchendo a caixa na largura, com a zona de silencio;
    devolve False se os modulos ficariam finos demais para ler."""
    x0, y0, x1, y1 = caixa
    larguras = codigo_barras.modulos_auto(dados)
    total = sum(larguras) + 2 * codigo_barras.ZONA_SILENCIO
    modulo = (x1 - x0) // total
    if modulo < 2:
        return False
    x = x0 + ((x1 - x0) - total * modulo) // 2 + codigo_barras.ZONA_SILENCIO * modulo
    for i, w in enumerate(larguras):
        if i % 2 == 0:
            d.rectangle([x, y0, x + w * modulo - 1, y1 - 1], fill='black')
        x += w * modulo
    return True


def _legivel(dados):
    """Numero impresso abaixo das barras: EAN-13 no agrupamento padrao (1 + 6 + 6), outros como estao."""
    dados = str(dados)
    return f'{dados[0]} {dados[1:7]} {dados[7:]}' if codigo_barras.ean13_valido(dados) else dados


class _BarrasFinas(Exception):
    pass


def _texto_ajustado(d, caixa, texto, max_linhas=1, tamanho_max=400, fill='black', alinhar='esquerda'):
    x0, y0, x1, y1 = caixa
    if not str(texto or '').strip() or x1 - x0 < 8 or y1 - y0 < 8:
        return
    f, linhas, passo = _ajustar(texto, x1 - x0, y1 - y0, max_linhas, tamanho_max)
    altura_total = len(linhas) * passo
    y = y0 + (y1 - y0 - altura_total) // 2
    for i, linha in enumerate(linhas):
        largura = f.getlength(linha)
        x = x0 if alinhar == 'esquerda' else x0 + (x1 - x0 - largura) / 2
        d.text((x, y + i * passo), linha, font=f, fill=fill)


def renderizar(m, conteudo, pedido='barras'):
    """Etiqueta no padrao de empresa, adaptada ao tamanho do modelo. `conteudo`: titulo (nome), codigo (SKU ou numero do
    equipamento), subtitulo, destaque (endereco, em faixa invertida), rodape (unidade), qr_dados, barras_dados.
    Devolve (imagem, tipo de codigo realmente usado)."""
    usado = codigo_efetivo(m, pedido, conteudo.get('barras_dados'))
    barras_dados = conteudo.get('barras_dados')
    if usado in ('barras', 'ambos'):
        try:
            codigo_barras.modulos_auto(barras_dados)
        except ValueError:
            usado = 'qr'
    largura, altura = m.px
    pad = max(6, round(min(largura, altura) * 0.05))
    imagem = Image.new('RGB', (largura, altura), 'white')
    d = ImageDraw.Draw(imagem)
    pequena = altura < 190                      # menos de ~24 mm de altura: cabecalho de uma linha e sem SKU separado
    interno = (pad, pad, largura - pad, altura - pad)
    x0, y0, x1, y1 = interno

    # cabecalho: nome do item
    topo = y0
    if str(conteudo.get('titulo') or '').strip():
        h = int((y1 - y0) * (0.30 if pequena else 0.27))
        _texto_ajustado(d, (x0, y0, x1, y0 + h), conteudo['titulo'], 1 if pequena else 2, 400)
        topo = y0 + h + pad // 2

    # rodape: faixa invertida com o endereco (ou o codigo do equipamento) e a unidade
    base = y1
    destaque, apoio = conteudo.get('destaque'), ' · '.join(x for x in (conteudo.get('codigo'), conteudo.get('rodape')) if x)
    if str(destaque or '').strip():
        h = int((y1 - y0) * (0.24 if pequena else 0.22))
        largura_faixa = int((x1 - x0) * (0.58 if apoio and not pequena else 1.0))
        d.rectangle([x0, y1 - h, x0 + largura_faixa, y1], fill='black')
        _texto_ajustado(d, (x0 + pad // 2, y1 - h, x0 + largura_faixa - pad // 2, y1), destaque, 1, 400, fill='white', alinhar='centro')
        if apoio and not pequena:
            _texto_ajustado(d, (x0 + largura_faixa + pad, y1 - h, x1, y1), apoio, 1, 400)
        base = y1 - h - pad // 2
    elif apoio and not pequena:
        h = int((y1 - y0) * 0.16)
        _texto_ajustado(d, (x0, y1 - h, x1, y1), apoio, 1, 400)
        base = y1 - h - pad // 2

    zona = (x0, topo, x1, base)
    zl, zh = x1 - x0, base - topo
    if zh < 30:
        zona = (x0, y0, x1, y1)
        zl, zh = x1 - x0, y1 - y0
    zx0, zy0, zx1, zy1 = zona

    def qr(lado, x, y):
        img = _qr(conteudo['qr_dados'], lado)
        imagem.paste(img, (x + (lado - img.width) // 2, y + (lado - img.height) // 2))

    def barras_com_numero(caixa):
        bx0, by0, bx1, by1 = caixa
        digitos = int((by1 - by0) * 0.26)
        if not _barras(d, barras_dados, (bx0, by0, bx1, by1 - digitos - 2)):
            raise _BarrasFinas
        _texto_ajustado(d, (bx0, by1 - digitos, bx1, by1), _legivel(barras_dados), 1, 400, alinhar='centro')

    try:
        if usado == 'qr':
            lado = min(zh, zl)
            qr(lado, zx0, zy0)
            sobra = (zx0 + lado + pad, zy0, zx1, zy1)
            _texto_ajustado(d, sobra, conteudo.get('codigo') or _legivel(barras_dados or ''), 2, 400)
        elif usado == 'barras':
            barras_com_numero(zona)
        else:
            lado = min(zh, int(zl * 0.34))
            qr(lado, zx1 - lado, zy0 + (zh - lado) // 2)
            barras_com_numero((zx0, zy0, zx1 - lado - pad, zy1))
    except _BarrasFinas:
        # Codigo longo demais para as barras ficarem legiveis neste tamanho: refaz so com QR.
        return renderizar(m, conteudo, 'qr')[0], 'qr'
    return imagem, usado


# ---------------------------------------------------------------- conteudo de cada modulo
def conteudo_ativo(ativo_id, tipo, url):
    """Acervo: equipamento. O QR abre a ficha; as barras levam o numero do equipamento (o leitor USB ja entende)."""
    return {'titulo': (tipo or '').upper() or None, 'destaque': str(ativo_id), 'qr_dados': url, 'barras_dados': str(ativo_id)}


def conteudo_produto(produto, codigo_barra):
    """Almoxarifado: nome, barras do codigo (fabricante ou interno EAN-13), SKU, unidade e endereco em faixa invertida."""
    return {'titulo': produto.nome, 'codigo': produto.sku, 'rodape': produto.unidade,
            'destaque': produto.endereco.codigo if produto.endereco else None,
            'qr_dados': produto.sku, 'barras_dados': codigo_barra}


def conteudo_endereco(endereco, prefixo='END:'):
    return {'titulo': endereco.descricao or 'ENDEREÇO', 'destaque': endereco.codigo,
            'qr_dados': prefixo + endereco.codigo, 'barras_dados': endereco.codigo}


def paginas(m, imagens):
    """Agrupa as imagens por pagina: folha A4 = colunas x linhas por pagina; termica = uma por pagina."""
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
