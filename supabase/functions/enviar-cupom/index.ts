import { createClient } from "https://esm.sh/@supabase/supabase-js@2";
import { emailValido, montarAssunto, montarHtml, montarTexto, nomeSeguro, validarCupom } from "./cupom.ts";

// Envia a copia do cupom da reserva por e-mail (Resend).
// A chave do Resend (RESEND_API_KEY) existe SOMENTE como segredo desta funcao no Supabase:
// nunca vai para o PDV (.exe), para o repositorio nem para o navegador.

const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const supabase = createClient(supabaseUrl, serviceRoleKey);

const RESEND_API_KEY = Deno.env.get("RESEND_API_KEY") ?? "";
const EMAIL_REMETENTE = Deno.env.get("RESEND_FROM_EMAIL") ?? "cupom@mail.jltech.net.br";
const LIMITE_POR_HORA = Math.max(1, Number(Deno.env.get("EMAIL_LIMITE_POR_HORA") ?? "30") || 30);
const MAX_CORPO_BYTES = 300_000;

function json(body: Record<string, unknown>, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

Deno.serve(async (request: Request) => {
  if (request.method !== "POST") {
    return json({ ok: false, mensagem: "Metodo nao permitido" }, 405);
  }

  try {
    const textoCorpo = await request.text();
    if (textoCorpo.length > MAX_CORPO_BYTES) {
      return json({ ok: false, mensagem: "Pedido grande demais" }, 400);
    }
    let body: Record<string, unknown>;
    try {
      body = JSON.parse(textoCorpo);
    } catch {
      return json({ ok: false, mensagem: "Pedido invalido" }, 400);
    }

    // 1) Licenca do PDV (mesma regra da sincronizacao)
    const device = (body?.device_license ?? {}) as Record<string, unknown>;
    const colegioIdInformado = typeof device.colegio_id === "string" ? device.colegio_id.trim() : "";
    const serialPdv = typeof device.serial_pdv === "string" ? device.serial_pdv.trim() : "";
    const chaveAtivacao = typeof device.chave_ativacao === "string" ? device.chave_ativacao.trim() : "";
    if (!colegioIdInformado || !serialPdv || !chaveAtivacao) {
      return json({ ok: false, mensagem: "Credenciais da licenca sao necessarias" }, 401);
    }

    const { data: license, error: licenseError } = await supabase
      .from("licencas")
      .select("id, colegio_id, status")
      .eq("colegio_id", colegioIdInformado)
      .eq("serial_pdv", serialPdv)
      .eq("chave_ativacao", chaveAtivacao)
      .maybeSingle();
    if (licenseError || !license || license.status !== "ativa") {
      return json({ ok: false, mensagem: "Licenca deste dispositivo invalida, revogada ou inativa" }, 403);
    }

    const { data: colegio, error: colegioError } = await supabase
      .from("colegios")
      .select("status_assinatura, data_expiracao")
      .eq("id", license.colegio_id)
      .maybeSingle();
    if (colegioError || !colegio || !["ativo", "trial"].includes(colegio.status_assinatura)) {
      return json({ ok: false, mensagem: "Assinatura do cliente nao esta ativa" }, 403);
    }
    if (colegio.data_expiracao && new Date(colegio.data_expiracao).getTime() < Date.now()) {
      return json({ ok: false, mensagem: "Assinatura do cliente expirou" }, 403);
    }
    const colegioId = license.colegio_id as string;

    // 2) Dados do pedido
    const destinatario = typeof body.destinatario === "string" ? body.destinatario.trim() : "";
    if (!emailValido(destinatario)) {
      return json({ ok: false, mensagem: "E-mail do destinatario invalido" }, 400);
    }
    const validacao = validarCupom(body.cupom);
    if (!validacao.ok) {
      return json({ ok: false, mensagem: validacao.mensagem }, 400);
    }
    const cupom = validacao.cupom;

    if (!RESEND_API_KEY) {
      // Servico ainda nao configurado no servidor: o PDV mantem o pedido na fila e tenta depois.
      return json({ ok: false, mensagem: "Envio de e-mail ainda nao configurado no servidor" }, 503);
    }

    // 3) Idempotencia: o mesmo cupom nao e enviado duas vezes para o mesmo e-mail
    const { data: jaEnviado } = await supabase
      .from("email_envios")
      .select("id")
      .eq("colegio_id", colegioId)
      .eq("codigo", cupom.codigo)
      .eq("destinatario", destinatario)
      .eq("status", "enviado")
      .limit(1)
      .maybeSingle();
    if (jaEnviado) return json({ ok: true, ja_enviado: true });

    // 4) Limite por hora (protege contra abuso e custo)
    const desde = new Date(Date.now() - 60 * 60 * 1000).toISOString();
    const { count } = await supabase
      .from("email_envios")
      .select("id", { count: "exact", head: true })
      .eq("colegio_id", colegioId)
      .gte("criado_em", desde);
    if ((count ?? 0) >= LIMITE_POR_HORA) {
      return json({ ok: false, mensagem: "Limite de e-mails por hora atingido. Tente mais tarde." }, 429);
    }

    const { data: registro, error: logError } = await supabase
      .from("email_envios")
      .insert({ colegio_id: colegioId, codigo: cupom.codigo, destinatario, status: "tentando" })
      .select("id")
      .single();
    if (logError) throw logError;

    // 5) Envio pelo Resend
    const resposta = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${RESEND_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from: `${nomeSeguro(cupom.nome_remetente)} <${EMAIL_REMETENTE}>`,
        to: [destinatario],
        ...(cupom.responder_para ? { reply_to: cupom.responder_para } : {}),
        subject: montarAssunto(cupom),
        html: montarHtml(cupom),
        text: montarTexto(cupom),
        attachments: [
          {
            filename: "qrcode.png",
            content: cupom.qr_png_base64,
            content_type: "image/png",
            content_id: "qrcode",
          },
        ],
      }),
    });

    if (!resposta.ok) {
      const detalhe = (await resposta.text()).slice(0, 300);
      console.error("Resend recusou o envio", resposta.status, detalhe);
      await supabase.from("email_envios").update({ status: "erro", detalhe: `HTTP ${resposta.status}` }).eq("id", registro.id);
      // Erro do servico de e-mail: o PDV tenta de novo mais tarde
      return json({ ok: false, mensagem: "Servico de e-mail indisponivel no momento" }, 502);
    }

    await supabase.from("email_envios").update({ status: "enviado" }).eq("id", registro.id);
    return json({ ok: true });
  } catch (error) {
    console.error("Falha ao enviar cupom", error);
    return json({ ok: false, mensagem: "Falha ao enviar o cupom por e-mail" }, 500);
  }
});
