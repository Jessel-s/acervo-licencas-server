import { emailValido, escaparHtml, montarHtml, nomeSeguro, validarCupom } from "./cupom.ts";

function assert(condicao: boolean, mensagem: string) {
  if (!condicao) throw new Error(mensagem);
}

const base = {
  codigo: "ag000123",
  solicitante: "Maria",
  destino: "Sala 12",
  data: "20/12/2026",
  retirada: "09:00",
  devolucao: "10:30",
  quantidade: 30,
  ids: ["00001", "00002", "00003", "00004", "00005", "00006", "00007"],
  outros: 24,
  nome_remetente: "Colegio Teste",
  responder_para: "suporte@escola.com",
  qr_png_base64: "iVBORw0KGgo=",
};

Deno.test("aceita um cupom valido e normaliza", () => {
  const r = validarCupom(base);
  assert(r.ok, "deveria ser valido");
  if (r.ok) {
    assert(r.cupom.codigo === "AG000123", "codigo em maiusculas");
    assert(r.cupom.ids.length === 6, "no maximo 6 ids");
  }
});

Deno.test("recusa codigo, qr e horario invalidos", () => {
  assert(!validarCupom({ ...base, codigo: "XX1" }).ok, "codigo");
  assert(!validarCupom({ ...base, qr_png_base64: "<script>" }).ok, "qr");
  assert(!validarCupom({ ...base, qr_png_base64: "A".repeat(200_000) }).ok, "qr grande");
  assert(!validarCupom({ ...base, retirada: "9h" }).ok, "horario");
  assert(!validarCupom({ ...base, quantidade: 0 }).ok, "quantidade");
  assert(!validarCupom(null).ok, "nulo");
});

Deno.test("e-mail do remetente e do destinatario", () => {
  assert(emailValido("a@escola.com.br"), "valido");
  for (const ruim of ["", "a", "a@b", "a@b.com, c@d.com", 'a"@b.com', "a@b.com>\r\nBcc: x@y.com"]) {
    assert(!emailValido(ruim), `deveria recusar: ${ruim}`);
  }
  assert(nomeSeguro('Colegio "X"\r\nBcc: a@b.com <x>') === "Colegio X Bcc: a@b.com x", "nome sem quebras");
});

Deno.test("html escapa dados vindos do PDV (sem injecao)", () => {
  const r = validarCupom({
    ...base,
    solicitante: '<img src=x onerror="alert(1)">',
    destino: "<script>alert(1)</script>",
    nome_remetente: "<b>Escola</b>",
    ids: ['"><svg onload=1>'],
  });
  assert(r.ok, "valido");
  if (!r.ok) return;
  const html = montarHtml(r.cupom);
  assert(!html.includes("<script>"), "sem script");
  assert(!html.includes("<img src=x"), "sem img injetada");
  assert(!html.includes("<svg"), "sem svg injetado");
  assert(html.includes("&lt;script&gt;"), "script escapado");
  assert(html.includes('src="cid:qrcode"'), "qr inline");
  assert(escaparHtml("a&b") === "a&amp;b", "escape &");
});
