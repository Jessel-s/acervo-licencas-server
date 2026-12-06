import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
const supabaseKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
// Segredo compartilhado com o gateway (configurar em Edge Functions > Secrets).
// Nunca versionar este valor.
const webhookSecret = Deno.env.get("WEBHOOK_PAGAMENTO_SECRET") || "";
// Opcional: valor minimo (R$) para considerar o pagamento valido. 0 = sem checagem.
const valorMinimo = Number(Deno.env.get("WEBHOOK_VALOR_MINIMO") || "0");
const GATEWAY = Deno.env.get("WEBHOOK_GATEWAY") || "asaas";
const DIAS_RENOVACAO = 30;

const supabase = createClient(supabaseUrl, supabaseKey);

function resposta(corpo: Record<string, unknown>, status = 200) {
  return new Response(JSON.stringify(corpo), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function normalizeStatus(status: string | undefined): string {
  const value = (status || "").toLowerCase();
  if (["paid", "confirmed", "approved", "pago", "aprovado", "payment_received", "payment_confirmed"].includes(value)) return "ativo";
  if (["pending", "waiting", "processing"].includes(value)) return "pendente";
  return "bloqueado";
}

// Comparacao em tempo constante para evitar vazamento por timing.
function segredoValido(recebido: string): boolean {
  const a = new TextEncoder().encode(recebido);
  const b = new TextEncoder().encode(webhookSecret);
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

Deno.serve(async (req: Request) => {
  try {
    if (req.method !== "POST") return resposta({ ok: false, mensagem: "Metodo nao permitido" }, 405);

    // Fail-closed: sem segredo configurado, o webhook fica desativado.
    if (!webhookSecret) {
      console.error("WEBHOOK_PAGAMENTO_SECRET nao configurado; webhook desativado");
      return resposta({ ok: false, mensagem: "Webhook indisponivel" }, 503);
    }

    // Asaas envia o token no cabecalho asaas-access-token; aceitamos tambem x-webhook-secret.
    const recebido = req.headers.get("asaas-access-token") || req.headers.get("x-webhook-secret") || "";
    if (!segredoValido(recebido)) {
      return resposta({ ok: false, mensagem: "Nao autorizado" }, 401);
    }

    const body = await req.json();
    const statusGateway = body?.payment?.status || body?.status || body?.event || body?.data?.status;
    const colegioId = body?.metadata?.colegio_id || body?.data?.metadata?.colegio_id || body?.payment?.externalReference || body?.colegio_id;
    const referencia = String(body?.payment?.id || body?.id || body?.data?.id || "").trim();

    if (!colegioId || !UUID_RE.test(String(colegioId))) {
      return resposta({ ok: false, mensagem: "colegio_id ausente ou invalido" }, 400);
    }
    // Referencia obrigatoria: e a chave de idempotencia do evento.
    if (!referencia) {
      return resposta({ ok: false, mensagem: "referencia do pagamento ausente" }, 400);
    }

    const statusFinal = normalizeStatus(statusGateway);
    if (statusFinal !== "ativo") {
      return resposta({ ok: true, mensagem: "Pagamento ainda nao confirmado", status: statusFinal });
    }

    const valor = Number(body?.payment?.value ?? body?.value ?? 0);
    if (valorMinimo > 0 && !(valor >= valorMinimo)) {
      return resposta({ ok: false, mensagem: "Valor abaixo do minimo esperado" }, 422);
    }

    const { data: colegio, error: erroColegio } = await supabase
      .from("colegios")
      .select("id, status_assinatura, data_expiracao")
      .eq("id", colegioId)
      .maybeSingle();
    if (erroColegio) throw erroColegio;
    if (!colegio) return resposta({ ok: false, mensagem: "Cliente nao encontrado" }, 404);

    // Idempotencia: indice unico (gateway, referencia). Evento repetido nao renova de novo.
    const { error: erroPagamento } = await supabase.from("pagamentos").insert({
      colegio_id: colegioId,
      gateway: GATEWAY,
      referencia,
      valor,
      status: "confirmado",
      payload: body,
    });
    if (erroPagamento) {
      if (erroPagamento.code === "23505") {
        return resposta({ ok: true, mensagem: "Evento ja processado", duplicado: true });
      }
      throw erroPagamento;
    }

    // Suspensao feita pelo administrador nao e revertida por pagamento: o pagamento
    // fica registrado para conciliacao manual.
    if (colegio.status_assinatura === "suspenso") {
      return resposta({ ok: true, mensagem: "Pagamento registrado; cliente suspenso, assinatura nao alterada", aplicado: false });
    }

    // Renova a partir do maior entre hoje e o vencimento atual (nao perde dias ja pagos).
    const agora = new Date();
    const atual = colegio.data_expiracao ? new Date(colegio.data_expiracao) : null;
    const base = atual && atual.getTime() > agora.getTime() ? atual : agora;
    const novaExpiracao = new Date(base);
    novaExpiracao.setDate(base.getDate() + DIAS_RENOVACAO);

    const { error } = await supabase
      .from("colegios")
      .update({ status_assinatura: "ativo", data_expiracao: novaExpiracao.toISOString() })
      .eq("id", colegioId);
    if (error) {
      console.error("Erro ao atualizar assinatura", error.message);
      // Desfaz o registro para que o gateway possa reenviar o evento e ele seja reaplicado.
      await supabase.from("pagamentos").delete().eq("gateway", GATEWAY).eq("referencia", referencia);
      return resposta({ ok: false, mensagem: "Erro ao atualizar assinatura" }, 500);
    }

    return resposta({ ok: true, mensagem: "Assinatura renovada com sucesso", novo_expira_em: novaExpiracao.toISOString(), aplicado: true });
  } catch (err) {
    console.error("Erro interno no webhook", String(err));
    return resposta({ ok: false, mensagem: "Erro interno no webhook" }, 500);
  }
});
