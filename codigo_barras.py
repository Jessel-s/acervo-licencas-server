"""Gerador de codigo de barras Code 128 (subconjunto B: texto e numeros) em SVG, sem dependencias externas.

Cada simbolo e uma sequencia de 6 larguras (barra, espaco, barra, espaco, barra, espaco) somando 11 modulos;
o simbolo de parada tem 7 larguras (13 modulos). Usado nas etiquetas do almoxarifado.
"""

PADROES = (
    '212222', '222122', '222221', '121223', '121322', '131222', '122213', '122312',
    '132212', '221213', '221312', '231212', '112232', '122132', '122231', '113222',
    '123122', '123221', '223211', '221132', '221231', '213212', '223112', '312131',
    '311222', '321122', '321221', '312212', '322112', '322211', '212123', '212321',
    '232121', '111323', '131123', '131321', '112313', '132113', '132311', '211313',
    '231113', '231311', '112133', '112331', '132131', '113123', '113321', '133121',
    '313121', '211331', '231131', '213113', '213311', '213131', '311123', '311321',
    '331121', '312113', '312311', '332111', '314111', '221411', '431111', '111224',
    '111422', '121124', '121421', '141122', '141221', '112214', '112412', '122114',
    '122411', '142112', '142211', '241211', '221114', '413111', '241112', '134111',
    '111242', '121142', '121241', '114212', '124112', '124211', '411212', '421112',
    '421211', '212141', '214121', '412121', '111143', '111341', '131141', '114113',
    '114311', '411113', '411311', '113141', '114131', '311141', '411131', '211412',
    '211214', '211232', '2331112',
)
INICIO_B = 104
PARADA = 106
ZONA_SILENCIO = 10  # modulos livres de cada lado


def valores(texto):
    texto = str(texto)
    if not texto or any(not 32 <= ord(c) <= 126 for c in texto):
        raise ValueError('Codigo de barras aceita apenas caracteres ASCII imprimiveis.')
    cods = [INICIO_B] + [ord(c) - 32 for c in texto]
    soma = cods[0] + sum(i * v for i, v in enumerate(cods[1:], start=1))
    return cods + [soma % 103, PARADA]


def modulos(texto):
    """Lista de larguras alternadas barra/espaco (comecando por barra), em modulos."""
    larguras = []
    for v in valores(texto):
        larguras += [int(n) for n in PADROES[v]]
    return larguras


def svg(texto, altura=60, modulo=2):
    larguras = modulos(texto)
    total = sum(larguras) + 2 * ZONA_SILENCIO
    x = ZONA_SILENCIO
    barras = []
    for i, w in enumerate(larguras):
        if i % 2 == 0:
            barras.append(f'<rect x="{x * modulo}" y="0" width="{w * modulo}" height="{altura}"/>')
        x += w
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total * modulo} {altura}" '
            f'preserveAspectRatio="none" role="img" aria-label="Codigo de barras {texto}">'
            f'<rect width="100%" height="100%" fill="#fff"/><g fill="#000">{"".join(barras)}</g></svg>')
