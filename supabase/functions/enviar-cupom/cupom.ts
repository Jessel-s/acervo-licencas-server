// Logica pura do e-mail do cupom (sem rede), para poder ser testada.

export interface Cupom {
  codigo: string;
  solicitante: string;
  destino: string;
  data: string;
  retirada: string;
  devolucao: string;
  quantidade: number;
  ids: string[];
  outros: number;
  nome_remetente: string;
  responder_para: string;
  qr_png_base64: string;
}

const EMAIL_RE = /^[^@\s<>",;]{1,64}@[^@\s<>",;]{1,190}\.[^@\s<>",;]{2,}$/;
const CODIGO_RE = /^AG\d{4,10}$/;
const HORA_RE = /^\d{2}:\d{2}$/;
const BASE64_RE = /^[A-Za-z0-9+/]+={0,2}$/;
const MAX_QR_BASE64 = 150_000;

export function emailValido(valor: unknown): valor is string {
  return typeof valor === "string" && valor.length <= 254 && EMAIL_RE.test(valor);
}

export function escaparHtml(valor: unknown): string {
  return String(valor ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Nome de exibicao seguro para o cabecalho "From": sem quebras de linha nem aspas/<>. */
export function nomeSeguro(valor: unknown, limite = 60): string {
  const texto = String(valor ?? "").replace(/[\r\n\t<>"]+/g, " ").replace(/\s+/g, " ").trim();
  return texto.slice(0, limite);
}

function texto(valor: unknown, limite: number): string {
  return String(valor ?? "").replace(/[\r\n\t]+/g, " ").trim().slice(0, limite);
}

/** Valida e normaliza o cupom recebido do PDV. Retorna o cupom ou uma mensagem de erro. */
export function validarCupom(bruto: unknown): { ok: true; cupom: Cupom } | { ok: false; mensagem: string } {
  const c = (bruto ?? {}) as Record<string, unknown>;
  const codigo = String(c.codigo ?? "").toUpperCase();
  if (!CODIGO_RE.test(codigo)) return { ok: false, mensagem: "Codigo da reserva invalido" };
  const qr = String(c.qr_png_base64 ?? "");
  if (!qr || qr.length > MAX_QR_BASE64 || !BASE64_RE.test(qr)) return { ok: false, mensagem: "QR invalido" };
  const retirada = String(c.retirada ?? "--:--");
  const devolucao = String(c.devolucao ?? "--:--");
  if (!(HORA_RE.test(retirada) || retirada === "--:--") || !(HORA_RE.test(devolucao) || devolucao === "--:--")) {
    return { ok: false, mensagem: "Horario invalido" };
  }
  const ids = Array.isArray(c.ids) ? c.ids.slice(0, 6).map((i) => texto(i, 40)) : [];
  const quantidade = Number(c.quantidade);
  const outros = Number(c.outros);
  if (!Number.isInteger(quantidade) || quantidade < 1 || quantidade > 5000) return { ok: false, mensagem: "Quantidade invalida" };
  if (!Number.isInteger(outros) || outros < 0 || outros > 5000) return { ok: false, mensagem: "Quantidade invalida" };
  const responder = String(c.responder_para ?? "");
  return {
    ok: true,
    cupom: {
      codigo,
      solicitante: texto(c.solicitante, 80),
      destino: texto(c.destino, 120),
      data: texto(c.data, 20),
      retirada,
      devolucao,
      quantidade,
      ids,
      outros,
      nome_remetente: nomeSeguro(c.nome_remetente) || "Acervo TI",
      responder_para: emailValido(responder) ? responder : "",
      qr_png_base64: qr,
    },
  };
}

export function montarAssunto(cupom: Cupom): string {
  return `Seu cupom de reserva ${cupom.codigo}`;
}

export function montarTexto(cupom: Cupom): string {
  const itens = cupom.ids.join(", ") + (cupom.outros > 0 ? ` + ${cupom.outros} outros` : "");
  return [
    `Reserva ${cupom.codigo}`,
    `Responsavel: ${cupom.solicitante}`,
    `Destino: ${cupom.destino}`,
    `Retirada: ${cupom.data} ${cupom.retirada}`,
    `Devolucao: ${cupom.devolucao}`,
    `Equipamentos: ${cupom.quantidade} item(ns) - ${itens}`,
    "",
    "Apresente o QR code do cupom impresso no leitor para liberar a retirada.",
  ].join("\n");
}

/** HTML do e-mail. Todo dado vindo do PDV passa por escaparHtml. */
export function montarHtml(cupom: Cupom): string {
  const e = escaparHtml;
  const itens = e(cupom.ids.join(", ")) + (cupom.outros > 0 ? ` <em>+ ${e(cupom.outros)} outros</em>` : "");
  const linha = (rotulo: string, valor: string) =>
    `<tr><td style="padding:6px 0;color:#5a6c73;font-size:13px;width:120px;vertical-align:top">${rotulo}</td>` +
    `<td style="padding:6px 0;color:#17252d;font-size:15px;font-weight:600">${valor}</td></tr>`;
  return `<!doctype html><html lang="pt-BR"><body style="margin:0;background:#e6edef;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;border-radius:14px;overflow:hidden">
<tr><td style="background:#17252d;color:#ffffff;padding:18px 22px;font-size:18px;font-weight:700">${e(cupom.nome_remetente)}</td></tr>
<tr><td style="padding:22px">
<div style="font-size:20px;font-weight:700;color:#087f8c;margin-bottom:4px">Reserva confirmada</div>
<div style="font-size:14px;color:#5a6c73;margin-bottom:16px">Guarde este e-mail: o cupom e o QR abaixo liberam a retirada.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
${linha("Responsavel", e(cupom.solicitante))}${linha("Destino", e(cupom.destino))}
${linha("Retirada", `${e(cupom.data)} ${e(cupom.retirada)}`)}${linha("Devolucao", e(cupom.devolucao))}
${linha("Equipamentos", `${e(cupom.quantidade)} item(ns)<br><span style="font-weight:400">${itens}</span>`)}
</table>
<div style="text-align:center;margin-top:20px">
<img src="cid:qrcode" width="190" height="190" alt="QR Code da reserva ${e(cupom.codigo)}" style="display:inline-block">
<div style="font-size:26px;font-weight:700;letter-spacing:2px;color:#17252d;margin-top:6px">${e(cupom.codigo)}</div>
</div>
<div style="font-size:13px;color:#5a6c73;margin-top:18px;text-align:center">Apresente o cupom impresso ao leitor para liberar a porta.</div>
</td></tr></table>
<div style="font-size:12px;color:#7d8d93;margin-top:14px">Mensagem automatica. Nao responda a este e-mail se nao houver endereco de resposta indicado.</div>
</td></tr></table></body></html>`;
}
