/* Data em formato brasileiro (DD/MM/AAAA) e hora em 24 h para todos os campos
   <input type="date"> e <input type="time"> do sistema.

   - O campo original vira "hidden" e continua guardando AAAA-MM-DD / HH:MM, entao o servidor
     e os scripts das telas nao mudam. Quando um script define .value, o campo visivel acompanha.
   - Para manter o campo nativo em alguma tela: data-nativo="1".
   - Campos ja tratados pelo agendamento (classe ag-input) sao ignorados. */
(function () {
    'use strict';

    const MESES = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'];
    const DIAS = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'];
    const dois = n => String(n).padStart(2, '0');
    const iso = (a, m, d) => `${a}-${dois(m)}-${dois(d)}`;
    const nativo = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
    const abertos = new Set();

    function fecharTodos(exceto) { abertos.forEach(f => { if (f !== exceto) f(); }); }
    document.addEventListener('pointerdown', e => {
        abertos.forEach(f => { if (!f.caixa.contains(e.target)) f(); });
    }, true);
    document.addEventListener('keydown', e => { if (e.key === 'Escape') fecharTodos(); });
    ['scroll', 'resize'].forEach(ev => window.addEventListener(ev, e => {
        if (e.target && e.target.closest && e.target.closest('.dt-pop')) return;   // rolar a lista interna nao fecha
        fecharTodos();
    }, true));

    // Posiciona o painel (fixed) perto do campo: embaixo, senao em cima, senao centralizado
    function posicionar(caixa, painel) {
        painel.style.cssText = '';
        painel.classList.remove('centro');
        const r = caixa.getBoundingClientRect();
        const pw = painel.offsetWidth, ph = painel.offsetHeight;
        const vw = window.innerWidth, vh = window.innerHeight;
        let left = Math.min(Math.max(8, r.left), vw - pw - 8);
        let top = r.bottom + 6;
        if (top + ph > vh - 8) {
            if (r.top - ph - 6 >= 8) top = r.top - ph - 6;
            else { painel.classList.add('centro'); return; }
        }
        painel.style.left = left + 'px';
        painel.style.top = top + 'px';
    }

    function criarCaixa(input, tipo) {
        const rotulo = input.id ? document.querySelector(`label[for="${input.id}"]`) : null;
        const caixa = document.createElement('span');
        caixa.className = 'dt-box';
        const campo = document.createElement('input');
        campo.type = 'text';
        campo.className = (input.className || '') + ' dt-campo';
        if (input.getAttribute('style')) campo.setAttribute('style', input.getAttribute('style'));
        // Largura definida no campo original vale para o conjunto (campo + icone)
        if (input.style.maxWidth) { caixa.style.maxWidth = input.style.maxWidth; campo.style.maxWidth = ''; }
        if (input.style.width) { caixa.style.width = input.style.width; campo.style.width = ''; }
        campo.autocomplete = 'off';
        campo.inputMode = 'numeric';
        campo.dataset.relogio = '1';              // o teclado virtual do totem ignora estes campos
        campo.placeholder = tipo === 'date' ? 'DD/MM/AAAA' : '--:--';
        campo.maxLength = tipo === 'date' ? 10 : 5;
        if (input.title) campo.title = input.title;
        if (input.required) campo.required = true;
        if (input.disabled) campo.disabled = true;
        campo.setAttribute('aria-label', (rotulo && rotulo.textContent.trim()) || input.title || (tipo === 'date' ? 'Data' : 'Hora (24h)'));
        if (input.id) { campo.id = input.id + 'T'; if (rotulo) rotulo.setAttribute('for', campo.id); }
        const icone = document.createElement('button');
        icone.type = 'button';
        icone.className = 'dt-btn';
        icone.tabIndex = -1;
        icone.setAttribute('aria-label', tipo === 'date' ? 'Abrir calendário' : 'Abrir relógio');
        icone.innerHTML = `<span class="material-icons-round">${tipo === 'date' ? 'calendar_month' : 'schedule'}</span>`;
        const painel = document.createElement('div');
        painel.className = 'dt-pop' + (tipo === 'date' ? ' dt-cal' : '');
        painel.hidden = true;
        caixa.append(campo, icone, painel);
        input.required = false;                    // quem valida e o campo visivel
        input.type = 'hidden';
        input.insertAdjacentElement('afterend', caixa);
        return { caixa, campo, icone, painel };
    }

    function ligarAbertura(ctx, desenhar) {
        const { caixa, campo, icone, painel } = ctx;
        function fechar() { painel.hidden = true; caixa.classList.remove('aberto'); abertos.delete(fechar); }
        fechar.caixa = caixa;
        function abrir() {
            fecharTodos(fechar);
            desenhar();
            painel.hidden = false;
            caixa.classList.add('aberto');
            abertos.add(fechar);
            posicionar(caixa, painel);
            painel.querySelectorAll('.dt-col button.sel').forEach(b => {
                const c = b.parentElement; c.scrollTop = b.offsetTop - c.clientHeight / 2 + b.offsetHeight / 2;
            });
        }
        // Enter no campo: nao e leitura de codigo. Filtros (GET) enviam; cadastros so fecham o painel.
        campo.addEventListener('keydown', e => {
            if (e.key !== 'Enter') return;
            e.stopPropagation();
            e.preventDefault();
            fechar();
            campo.blur();
            const f = campo.form;
            if (f && (f.getAttribute('method') || 'get').toLowerCase() === 'get') f.requestSubmit();
        });
        icone.addEventListener('click', () => (painel.hidden ? abrir() : fechar()));
        campo.addEventListener('click', () => { if (painel.hidden && !campo.disabled) abrir(); });
        return { abrir, fechar };
    }

    // ---------------------------------------------------------------- DATA
    function montarData(input) {
        const ctx = criarCaixa(input, 'date');
        const { campo, painel } = ctx;
        const paraTexto = v => /^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v.slice(8)}/${v.slice(5, 7)}/${v.slice(0, 4)}` : '';
        const ler = () => nativo.get.call(input);

        Object.defineProperty(input, 'value', {
            configurable: true,
            get() { return ler(); },
            set(v) { nativo.set.call(this, v); if (document.activeElement !== campo) campo.value = paraTexto(v); validar(); }
        });
        function gravar(valor) {
            if (ler() === valor) return;
            nativo.set.call(input, valor);
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
        }
        function interpretar(txt) {
            const d = txt.replace(/\D/g, '');
            if (d.length !== 8) return '';
            const dia = +d.slice(0, 2), mes = +d.slice(2, 4), ano = +d.slice(4);
            const t = new Date(ano, mes - 1, dia);
            if (ano < 1900 || t.getFullYear() !== ano || t.getMonth() !== mes - 1 || t.getDate() !== dia) return '';
            return iso(ano, mes, dia);
        }
        function validar() {
            const v = ler();
            let msg = '';
            if (campo.value && !v) msg = 'Data inválida. Use DD/MM/AAAA.';
            else if (v && input.min && v < input.min) msg = 'Data anterior ao permitido.';
            else if (v && input.max && v > input.max) msg = 'Data posterior ao permitido.';
            campo.setCustomValidity(msg);
        }
        campo.addEventListener('input', () => {
            const d = campo.value.replace(/\D/g, '').slice(0, 8);
            campo.value = d.length > 4 ? `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}` : d.length > 2 ? `${d.slice(0, 2)}/${d.slice(2)}` : d;
            gravar(interpretar(campo.value));
            validar();
        });
        campo.addEventListener('blur', () => { if (ler()) campo.value = paraTexto(ler()); validar(); });

        let mesVis = null;
        function desenhar() {
            const sel = ler(), min = input.min || '', max = input.max || '';
            const hoje = new Date(); const hojeIso = iso(hoje.getFullYear(), hoje.getMonth() + 1, hoje.getDate());
            if (!mesVis) {
                const base = sel || min || hojeIso;
                mesVis = { a: +base.slice(0, 4), m: +base.slice(5, 7) - 1 };
            }
            const { a, m } = mesVis;
            const primeiro = new Date(a, m, 1).getDay(), total = new Date(a, m + 1, 0).getDate();
            let h = `<div class="dt-cal-cab"><button type="button" data-nav="-1" aria-label="Mês anterior">‹</button><strong>${MESES[m]} ${a}</strong><button type="button" data-nav="1" aria-label="Próximo mês">›</button></div><div class="dt-cal-grade">`;
            DIAS.forEach(x => { h += `<span class="dt-cal-sem">${x}</span>`; });
            for (let i = 0; i < primeiro; i++) h += '<span></span>';
            for (let d = 1; d <= total; d++) {
                const v = iso(a, m + 1, d);
                const cls = (v === sel ? 'sel ' : '') + (v === hojeIso ? 'hoje' : '');
                const bloq = (min && v < min) || (max && v > max);
                h += `<button type="button" data-d="${v}" class="${cls}" ${bloq ? 'disabled' : ''}>${d}</button>`;
            }
            h += '</div><button type="button" class="dt-cal-hoje" data-hoje="1">Hoje</button>';
            painel.innerHTML = h;
        }
        const { abrir, fechar } = ligarAbertura(ctx, () => { mesVis = null; desenhar(); });
        painel.addEventListener('click', e => {
            const b = e.target.closest('button'); if (!b || b.disabled) return;
            if (b.dataset.nav) {
                const n = new Date(mesVis.a, mesVis.m + (+b.dataset.nav), 1);
                mesVis = { a: n.getFullYear(), m: n.getMonth() }; desenhar(); posicionar(ctx.caixa, painel); return;
            }
            let v = b.dataset.d;
            if (b.dataset.hoje) { const t = new Date(); v = iso(t.getFullYear(), t.getMonth() + 1, t.getDate()); }
            if (!v || (input.min && v < input.min) || (input.max && v > input.max)) return;
            campo.value = paraTexto(v); gravar(v); validar(); fechar();
        });
        campo.value = paraTexto(ler());
        validar();
    }

    // ---------------------------------------------------------------- HORA
    function montarHora(input) {
        const ctx = criarCaixa(input, 'time');
        const { campo, painel } = ctx;
        const ler = () => nativo.get.call(input);
        Object.defineProperty(input, 'value', {
            configurable: true,
            get() { return ler(); },
            set(v) { nativo.set.call(this, v); if (document.activeElement !== campo) campo.value = (v || '').slice(0, 5); validar(); }
        });
        function gravar(valor) {
            if (ler() === valor) return;
            nativo.set.call(input, valor);
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
        }
        function interpretar(txt, fechando) {
            const d = txt.replace(/\D/g, '').slice(0, 4);
            let hh = '', mm = '';
            if (d.length >= 3) { hh = d.slice(0, d.length - 2); mm = d.slice(-2); }
            else if (fechando && d.length >= 1) { hh = d; mm = '00'; }
            if (hh === '' || +hh > 23 || +mm > 59) return '';
            return dois(+hh) + ':' + mm;
        }
        function validar() { campo.setCustomValidity(campo.value && !ler() ? 'Hora inválida. Use HH:MM (24 h).' : ''); }
        campo.addEventListener('input', () => {
            const d = campo.value.replace(/\D/g, '').slice(0, 4);
            campo.value = d.length > 2 ? d.slice(0, 2) + ':' + d.slice(2) : d;
            gravar(interpretar(campo.value, false));
            validar();
        });
        campo.addEventListener('blur', () => {
            if (!painel.hidden) return;
            const v = interpretar(campo.value, true);
            campo.value = v; gravar(v); validar();
        });
        function desenhar() {
            const [hAt, mAt] = (ler() || '').split(':');
            let h = '<div class="dt-cols"><div class="dt-col"><div class="dt-col-tit">Hora</div>';
            for (let i = 0; i < 24; i++) h += `<button type="button" data-h="${dois(i)}" class="${hAt === dois(i) ? 'sel' : ''}">${dois(i)}</button>`;
            h += '</div><div class="dt-col"><div class="dt-col-tit">Minuto</div>';
            for (let i = 0; i < 60; i++) h += `<button type="button" data-m="${dois(i)}" class="${mAt === dois(i) ? 'sel' : ''}">${dois(i)}</button>`;
            painel.innerHTML = h + '</div></div>';
            painel.querySelectorAll('.dt-col button.sel').forEach(b => { const c = b.parentElement; c.scrollTop = b.offsetTop - c.clientHeight / 2 + b.offsetHeight / 2; });
        }
        const { fechar } = ligarAbertura(ctx, desenhar);
        painel.addEventListener('click', e => {
            const b = e.target.closest('button'); if (!b) return;
            let [hh, mm] = (ler() || '').split(':');
            if (b.dataset.h !== undefined) { hh = b.dataset.h; mm = mm || '00'; }
            else { mm = b.dataset.m; hh = hh || dois(new Date().getHours()); }
            const v = hh + ':' + mm;
            campo.value = v; gravar(v); validar(); desenhar();
            if (b.dataset.m !== undefined) fechar();      // escolher o minuto conclui
        });
        campo.value = (ler() || '').slice(0, 5);
        validar();
    }

    function iniciar() {
        document.querySelectorAll('input[type="date"], input[type="time"]').forEach(inp => {
            if (inp.dataset.nativo || inp.classList.contains('ag-input') || inp.dataset.dtOk) return;
            inp.dataset.dtOk = '1';
            if (inp.type === 'date') montarData(inp); else montarHora(inp);
        });
    }
    window.iniciarDataHoraPt = iniciar;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
