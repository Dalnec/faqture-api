// Comportamiento común del dashboard: token CSRF, clave para acciones, avisos y botones de la portada.
(function () {
    let csrf = document.querySelector('meta[name="csrf-token"]').content;
    const fetchOriginal = window.fetch.bind(window);

    // Toda petición que cambia algo lleva el token CSRF. Si el servidor pide la clave, se abre el
    // diálogo y se repite la petición una vez.
    window.fetch = async function (url, opciones = {}) {
        const metodo = (opciones.method || 'GET').toUpperCase();
        const preparar = () => {
            if (metodo !== 'GET' && metodo !== 'HEAD') {
                opciones.headers = Object.assign({}, opciones.headers, { 'X-CSRF-Token': csrf });
            }
        };
        preparar();
        let respuesta = await fetchOriginal(url, opciones);
        if (respuesta.status === 401) {
            const datos = await respuesta.clone().json().catch(() => ({}));
            if (datos.requiere_clave && await pedirClave()) {
                preparar();
                respuesta = await fetchOriginal(url, opciones);
            }
        }
        return respuesta;
    };

    function pedirClave() {
        const dialogo = document.getElementById('dlg-clave');
        const formulario = dialogo.querySelector('form');
        const campo = dialogo.querySelector('input[type="password"]');
        const error = dialogo.querySelector('.alert-error');
        error.hidden = true;
        campo.value = '';
        dialogo.showModal();
        campo.focus();
        return new Promise(resolver => {
            const cancelar = () => { limpiar(); resolver(false); };
            const enviar = async evento => {
                evento.preventDefault();
                if (evento.submitter && evento.submitter.value === 'cancelar') { dialogo.close(); return; }
                const r = await fetchOriginal('/api/acceso', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
                    body: JSON.stringify({ clave: campo.value }),
                });
                const datos = await r.json().catch(() => ({}));
                if (r.ok && datos.csrf) {
                    csrf = datos.csrf;
                    document.querySelector('meta[name="csrf-token"]').content = csrf;
                    limpiar();
                    dialogo.close();
                    marcarSesion();
                    resolver(true);
                } else {
                    error.textContent = datos.error || 'No se pudo verificar la clave';
                    error.hidden = false;
                    campo.select();
                }
            };
            function limpiar() {
                formulario.removeEventListener('submit', enviar);
                dialogo.removeEventListener('close', cancelar);
            }
            formulario.addEventListener('submit', enviar);
            dialogo.addEventListener('close', cancelar);
        });
    }

    function marcarSesion() {
        const sesion = document.querySelector('.sesion');
        if (!sesion) return;
        sesion.innerHTML = '<span class="sesion-estado">Desbloqueado</span><form method="POST" action="/salir">' +
            `<input type="hidden" name="csrf_token" value="${esc(csrf)}"><button type="submit">Bloquear</button></form>`;
    }

    window.aviso = function (texto, esError) {
        const toast = document.createElement('div');
        toast.className = 'toast' + (esError ? ' error' : '');
        toast.textContent = texto;
        toast.setAttribute('role', 'status');
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), esError ? 8000 : 4500);
    };

    async function postJson(url, cuerpo) {
        const r = await fetch(url, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo || {}),
        });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok || datos.error) throw new Error(datos.error || `HTTP ${r.status}`);
        return datos;
    }

    function esc(texto) {
        return String(texto ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    // ------------------------------------------------------------ acciones de la portada
    const ACCIONES = {
        'backup-ahora': () => postJson('/api/backup/ahora'),
        'subir-ahora': () => postJson('/api/backup/subir'),
        'reanudar': () => postJson('/api/pausa/reanudar').then(() => ({ message: 'Envío reanudado' })),
        'pausar': () => { document.getElementById('dlg-pausa').showModal(); return null; },
        'probar-conexiones': probarConexiones,
    };

    async function probarConexiones() {
        const dialogo = document.getElementById('dlg-conexiones');
        const cuerpo = dialogo.querySelector('.resultado');
        cuerpo.innerHTML = '<p>Probando conexiones…</p>';
        dialogo.showModal();
        const datos = await postJson('/api/conexiones/probar');
        cuerpo.innerHTML = '<div class="estado-lista">' + datos.resultados.map(r => {
            const clase = r.ok === true ? 'ok' : (r.ok === false ? 'error' : 'off');
            const texto = r.ok === true ? 'Bien' : (r.ok === false ? 'Falla' : 'No aplica');
            return `<div class="estado"><span class="dot ${clase}"></span><div><strong>${esc(r.nombre)}</strong>` +
                `<div class="hint">${esc(r.detalle)}</div></div><span class="detalle">${texto}</span></div>`;
        }).join('') + '</div>';
        return null;
    }

    document.addEventListener('click', async evento => {
        const boton = evento.target.closest('[data-accion]');
        if (!boton) return;
        const accion = ACCIONES[boton.dataset.accion];
        if (!accion) return;
        evento.preventDefault();
        boton.disabled = true;
        try {
            const datos = await accion();
            if (datos && datos.message) aviso(datos.message);
            if (datos) setTimeout(actualizarPortada, 800);
        } catch (e) {
            aviso(e.message, true);
            const dialogo = document.getElementById('dlg-conexiones');
            if (dialogo && dialogo.open) dialogo.querySelector('.resultado').innerHTML = `<p class="alert alert-error">${esc(e.message)}</p>`;
        } finally {
            boton.disabled = false;
        }
    });

    const formPausa = document.getElementById('form-pausa');
    if (formPausa) {
        formPausa.addEventListener('submit', async evento => {
            evento.preventDefault();
            const dialogo = document.getElementById('dlg-pausa');
            if (evento.submitter && evento.submitter.value === 'cancelar') { dialogo.close(); return; }
            const datos = new FormData(formPausa);
            try {
                await postJson('/api/pausa', { minutos: datos.get('minutos') || null, motivo: datos.get('motivo') || '' });
                dialogo.close();
                aviso('Envío pausado en esta PC');
                actualizarPortada();
            } catch (e) {
                aviso(e.message, true);
            }
        });
    }

    // ------------------------------------------------------------ portada que se actualiza sola
    const portada = document.getElementById('portada');
    async function actualizarPortada() {
        if (!portada) return;
        const activo = document.activeElement;
        const escribiendo = activo && portada.contains(activo) && /^(INPUT|SELECT|TEXTAREA)$/.test(activo.tagName);
        if (document.querySelector('dialog[open]') || escribiendo) return;
        try {
            const r = await fetchOriginal('/parcial/portada');
            if (r.ok) portada.innerHTML = await r.text();
        } catch (e) { /* el servicio se está reiniciando: se reintenta en 15 s */ }
    }
    if (portada) setInterval(actualizarPortada, 15000);
})();
