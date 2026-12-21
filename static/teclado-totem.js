/* Teclado preto na tela do Totem (componente unico).
   Usado no agendamento e na tela de bloqueio do totem. Aparece embaixo, sem cobrir o campo, e substitui o
   teclado do Windows (os campos ficam com inputmode="none").
   Uso: TecladoTotem.iniciar({ ativo: () => true, maiusculas: false }); */
(function () {
    'use strict';

    const LETRAS = ['1234567890', 'qwertyuiop', 'asdfghjkl'];
    const ULTIMA_LINHA = 'zxcvbnm';
    const SIMBOLOS = ['1234567890', '@#$%&*()-_', '+=/\\:;"\'!?', '.,~^[]{}|'];
    const TIPOS_DE_TEXTO = /^(text|search|email|password|)$/;

    function botao(c, texto, classe) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'k' + (classe ? ' ' + classe : '');
        b.dataset.c = c;
        b.textContent = texto === undefined ? c : texto;
        return b;
    }

    function linha(...itens) {
        const d = document.createElement('div');
        d.className = 'kr';
        itens.flat().forEach(i => d.appendChild(i));
        return d;
    }

    function iniciar(opcoes) {
        const config = Object.assign({ ativo: () => true, maiusculas: false, espaco: 340 }, opcoes || {});
        let kbd = document.getElementById('kbdTouch');
        if (!kbd) {
            kbd = document.createElement('div');
            kbd.id = 'kbdTouch';
            kbd.setAttribute('aria-hidden', 'true');
            document.body.appendChild(kbd);
        }
        let camada = 'letras';
        let shift = false;

        const teclas = texto => texto.split('').map(c => botao(config.maiusculas ? c.toUpperCase() : (shift ? c.toUpperCase() : c)));

        function desenhar() {
            kbd.textContent = '';
            if (config.maiusculas) {   // agendamento: numeros e letras maiusculas
                ['1234567890', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm'].forEach(l => kbd.appendChild(linha(teclas(l))));
                kbd.appendChild(linha(botao('-'), botao('.'), botao(' ', 'espaço', 'w'), botao('<', '⌫'), botao('ok', 'OK', 'ok')));
                return;
            }
            if (camada === 'simbolos') {
                SIMBOLOS.forEach(l => kbd.appendChild(linha(l.split('').map(c => botao(c)))));
                kbd.appendChild(linha(botao('abc', 'ABC', 'fn'), botao(' ', 'espaço', 'w'), botao('<', '⌫'), botao('ok', 'OK', 'ok')));
                return;
            }
            LETRAS.forEach(l => kbd.appendChild(linha(teclas(l))));
            kbd.appendChild(linha(botao('shift', '⇧', 'fn' + (shift ? ' ligado' : '')), teclas(ULTIMA_LINHA), botao('<', '⌫')));
            kbd.appendChild(linha(botao('sim', '?123', 'fn'), botao('@'), botao(' ', 'espaço', 'w'), botao('.'), botao('ok', 'OK', 'ok')));
        }
        desenhar();

        const ehTexto = el => !!el && el.tagName === 'INPUT' && TIPOS_DE_TEXTO.test(el.getAttribute('type') || '')
            && !el.readOnly && !el.disabled && !el.dataset.relogio;

        // Toque na tela = usa o teclado virtual; mouse = nao usa. (?touch=1 forca, para testes)
        const forcado = /[?&]touch=1/.test(location.search);
        let usaToque = forcado || (config.ativo() && navigator.maxTouchPoints > 0);
        document.addEventListener('pointerdown', e => {
            if (e.pointerType === 'touch' || e.pointerType === 'pen') usaToque = true;
            else if (e.pointerType === 'mouse' && !forcado) usaToque = false;
        }, true);

        // No totem o teclado do Windows fica desligado: so aparece este, que nao cobre o conteudo.
        if (config.ativo()) document.querySelectorAll('input').forEach(i => { if (ehTexto(i)) i.inputMode = 'none'; });

        function abrir(el) {
            kbd.classList.add('aberto');
            document.body.style.paddingBottom = config.espaco + 'px';
            document.dispatchEvent(new CustomEvent('teclado-totem', { detail: { aberto: true } }));
            setTimeout(() => el.scrollIntoView({ block: 'center', behavior: 'smooth' }), 60);
        }
        function fechar() {
            kbd.classList.remove('aberto');
            document.body.style.paddingBottom = '';
            document.dispatchEvent(new CustomEvent('teclado-totem', { detail: { aberto: false } }));
        }

        document.addEventListener('focusin', e => { if (config.ativo() && usaToque && ehTexto(e.target)) abrir(e.target); });
        document.addEventListener('focusout', () => setTimeout(() => { if (!ehTexto(document.activeElement)) fechar(); }, 250));
        kbd.addEventListener('mousedown', e => e.preventDefault());
        kbd.addEventListener('pointerdown', e => e.preventDefault());
        kbd.addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b) return;
            const el = document.activeElement, c = b.dataset.c;
            if (c === 'ok') {
                if (ehTexto(el)) el.dispatchEvent(new KeyboardEvent('keypress', { key: 'Enter', bubbles: true }));
                // OK pode levar ao proximo campo (ex.: usuario -> senha): nesse caso o teclado continua aberto
                if (document.activeElement !== el && ehTexto(document.activeElement)) return;
                if (el) el.blur();
                fechar();
                return;
            }
            if (c === 'shift') { shift = !shift; desenhar(); return; }
            if (c === 'sim') { camada = 'simbolos'; desenhar(); return; }
            if (c === 'abc') { camada = 'letras'; desenhar(); return; }
            if (!ehTexto(el)) return;
            const a = el.selectionStart, z = el.selectionEnd;
            if (c === '<') {
                if (a === z && a > 0) el.setRangeText('', a - 1, z, 'end'); else el.setRangeText('', a, z, 'end');
            } else {
                const max = el.maxLength > 0 ? el.maxLength : 999;
                if (el.value.length - (z - a) < max) el.setRangeText(c, a, z, 'end');
                if (shift && !config.maiusculas) { shift = false; desenhar(); }   // maiuscula so para a proxima letra
            }
            el.dispatchEvent(new Event('input', { bubbles: true }));
        });
        return { abrir, fechar };
    }

    window.TecladoTotem = { iniciar };
})();
