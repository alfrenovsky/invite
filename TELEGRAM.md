# 🤖 Documentación del Bot de Telegram — Boda

Guía completa de formatos de mensajes, emojis, comandos, flujos interactivos, `callback_data`, estados conversacionales, notificaciones automáticas y **ejemplos reales de cada salida** implementados en [`api/app/telegram_bot.py`](api/app/telegram_bot.py) y [`api/app/app.py`](api/app/app.py).

---

## 1. Arquitectura y Autenticación

- **Modo de ejecución**: Long-polling en segundo plano (`start_telegram_bot`) y webhook opcional `POST /telegram/webhook` (validado con `X-Telegram-Bot-Api-Secret-Token`).
- **Suscriptores autorizados**: Persistidos en `/data/telegram_subscribers.json` (`TELEGRAM_SUBSCRIBERS_FILE`).
- **Deep-link de autorización**: `GET /telegram/auth-link` (protegido con `API_KEY`) devuelve `https://t.me/<TELEGRAM_BOT_NAME>?start=<TELEGRAM_AUTH_SECRET>`.
- **Formato y zona horaria**: Todos los mensajes usan `parse_mode="HTML"` (`disable_web_page_preview=True`) y hora en zona `America/Argentina/Buenos_Aires` (`dd/mm/YYYY HH:MM hs`).

### Ejemplos de Autenticación

**`/start <secret>` válido:**
```text
🎉 ¡Autorizado con éxito!

Hola Alfredo, quedaste registrado en @celiayalfredo_bot.

A partir de ahora vas a recibir acá las notificaciones de la boda:
• 💌 Apertura de invitaciones
• 📋 Confirmaciones RSVP (al salir del formulario)
• 💳 Comprobantes de transferencia

¿Qué querés hacer?

[ 📊 Estado / Resumen ] [ 📤 Enviar Invitaciones ]
[ 🔍 Buscar y Reenviar ] [ 📵 Sin Teléfono ]
[ 💳 Pagos ]             [ 📣 Recordatorios ]
```

**Acceso no autorizado (sin `/start <secret>` válido):**
```text
🔒 Acceso no autorizado

Por favor ingresá usando el enlace de autorización.
```

**`/stop`:**
```text
🔕 Notificaciones desactivadas. Podés volver a activarlas con el enlace de autorización.
```

---

## 2. Menú Principal y Comandos

Cualquier texto libre (sin estado conversacional activo) o comando no reconocido muestra el menú principal (`_send_main_menu`):

```text
👋 Hola Alfredo. ¿Qué querés hacer?

[ 📊 Estado / Resumen ] [ 📤 Enviar Invitaciones ]
[ 🔍 Buscar y Reenviar ] [ 📵 Sin Teléfono ]
[ 💳 Pagos ]             [ 📣 Recordatorios ]
```

**Comandos disponibles:**

| Comando | Alias | Descripción |
|---|---|---|
| `/start <secret>` | — | Autoriza y suscribe el chat |
| `/status` | — | Resumen general de invitados, tarjetas y pagos |
| `/send [dequien]` | `/send_<dequien>` | Lista contactos pendientes con link `/send/<tel>?id=<gid>` |
| `/buscar [query]` | `/search` | Busca invitados/tarjetas (insensible a acentos) |
| `/sintelefono [dequien\|todos]` | `/nophone`, `/sin_telefono` | Lista tarjetas sin teléfono |
| `/pagos` | — | Menú principal de gestión de pagos |
| `/recordatorios` | `/recordatorio` | Wizard de recordatorios segmentados |
| `/cancel` | `/cancelar` | Cancela el estado conversacional activo y vuelve al menú |
| `/stop` | — | Desuscribe el chat de notificaciones |

### Ejemplo de `/status`

```text
📊 Resumen de la Boda

👥 Personas:
• Total invitados: 472
• ✅ Confirman asistencia: 128
• ❌ No asisten: 14
• ⏳ Pendientes: 330

📁 Por origen:
• Celia: 210 (✅ 62 · ❌ 5 · ⏳ 143 · 💳 6)
• Alfredo: 262 (✅ 66 · ❌ 9 · ⏳ 187 · 💳 10)

💌 Tarjetas / Grupos:
• Total tarjetas: 220
• 📖 Abiertas: 112
• ✅ Completas confirmadas: 54
• ❌ Tarjetas completas que no asisten: 6
• ⚠️ Tarjetas con confirmación parcial: 8
• ⏳ Sin responder: 152

💳 Pagos:
• ✅ Grupos completos pagados: 7
• ⚠️ Invitaciones con pago parcial: 2
• 🎫 Invitaciones individuales pagadas: 16

🔄 Sincronizado con Google Sheets: 01/12/2026 15:00 hs
🎵 Link Spotify: vence el 07/12/2026 15:00 hs (en 6 días)
📊 Ver Stats 2 (Sankey)  ← enlace a <BASE_URL>/panel/stats2?token=<token_24h>
```

---

## 3. Notificaciones Automáticas (Broadcast)

Todas las notificaciones se envían de forma asíncrona (`broadcast_message` / `broadcast_comprobante_preview`) a todos los suscriptores autorizados.

### 3.1. Invitación abierta (`notify_invitation_opened`)
- **Cooldown**: `OPEN_COOLDOWN_SECONDS` (default `60s`) por `invitacion_id`.
- Incluye `📁 De quién:` (si el grupo tiene `dequien`), `🏆 Puesto #<rank>` **solo cuando está entre los primeros 10 puestos** (`1 <= rank <= 10`), y cada invitado uno debajo del otro con sus emojis (sin palabras extra ni `👀`).

**Ejemplo primera visita (`open_count == 1`, sin `(Visita #N)` ni puesto si está fuera del Top 10):**
```text
💌 Invitación abierta
👥 Grupo: Familia Gomez
📁 De quién: Celia
• Juan Gomez — ⏳ 🎫
• Maria Gomez — ⏳ 💌
🕒 Hora: 01/12/2026 15:00 hs
```

**Ejemplo visita repetida en Top 10 (`open_count > 1`):**
```text
💌 Invitación abierta (Visita #12)
👥 Grupo: Familia Gomez
📁 De quién: Celia
🏆 Puesto #3
• Juan Gomez — 🟢 🎫 💳 🍽️
• Maria Gomez — ⏳ 💌
🕒 Hora: 01/12/2026 15:02 hs
```

**Ejemplo cuando empata al #1 (`open_count == other_max`):**
```text
🤝👑 ¡EMPATE EN EL #1 DE VISITAS!
⚡ Alcanzó a Marcos Y Mariangeles (17 visitas)

💌 Invitación abierta (Visita #17)
👥 Grupo: Familia Gomez
📁 De quién: Celia
🏆 Puesto #1
• Juan Gomez — 🟢 🎫 🍽️
• Maria Gomez — ⏳ 💌
🕒 Hora: 01/12/2026 15:03 hs
```

**Ejemplo cuando recién pasa al #1 (`open_count > other_max` y `open_count - 1 <= other_max`):**
```text
🏆👑 ¡NUEVO #1 EN VISITAS!
🔥 Superó a Marcos Y Mariangeles (17 visitas)

💌 Invitación abierta (Visita #18)
👥 Grupo: Familia Gomez
📁 De quién: Celia
🏆 Puesto #1
• Juan Gomez — 🟢 🎫 🍽️
• Maria Gomez — ⏳ 💌
🕒 Hora: 01/12/2026 15:04 hs
```

**Ejemplo cuando ya era #1 y sigue liderando (`open_count - 1 > other_max`):**
```text
👑 ¡Sigue #1 en visitas! (2.º: Marcos Y Mariangeles · 17)

💌 Invitación abierta (Visita #19)
👥 Grupo: Familia Gomez
📁 De quién: Celia
🏆 Puesto #1
• Juan Gomez — 🟢 🎫 🍽️
• Maria Gomez — ⏳ 💌
🕒 Hora: 01/12/2026 15:05 hs
```

### 3.2. Confirmación RSVP (`notify_rsvp_on_flush`)
- **Disparador**: Se marca el grupo como modificado (`mark_invitation_dirty`) con debounce de 5 segundos o flush inmediato al salir de la página/slide.

```text
📋 Confirmación RSVP actualizada
💌 Grupo: Familia Perez

• Juan Perez: ✅ Asiste (Menú: Vegano, 🌾 Sin gluten)
• Ana Perez: ❌ No asiste
• Lucas Perez: ⏳ Pendiente

🕒 Hora: 01/12/2026 15:06 hs
```

### 3.3. Comprobante recibido (`notify_comprobante_uploaded`)
- **Disparador**: Al subir un comprobante desde el formulario RSVP (`POST /<token>/comprobante`).
- **Envío directo de imagen**: Envía directamente la imagen vía `broadcast_comprobante_preview` (`sendPhoto`, convirtiendo PDFs a PNG página por página; fallback a `sendDocument` o texto si falla).

```text
[ 📸 Imagen / páginas PNG del comprobante ]

💳 Comprobante de pago recibido
💌 Grupo: Gaby Luna
👤 Invitados: Diana Kessler, Gaby Luna
🕒 Hora: 01/12/2026 15:08 hs

[ 💵 Confirmar monto ]
```

---

## 4. Convención de Emojis de Invitados (`_format_guest_icons`)

| Categoría | Emoji | Significado |
|---|---|---|
| Asistencia | `🟢` | Confirma (`si`, `sí`, `confirmado`) |
| Asistencia | `🔴` | No asiste (`no`, `rechazado`) |
| Asistencia | `⏳` | Pendiente de respuesta |
| Nivel | `🎫` | Reserva (tarjeta paga) |
| Nivel | `💌` | Invitado (sin costo) |
| Pago | `💳` | Tiene monto pagado (`_get_paid_amount > 0`) |
| Menú | `🌱` | Vegano |
| Menú | `🥬` | Vegetariano |
| Menú | `🍽️` | General |
| Restricción | `🌾` | Sin gluten / Celíaco |
| Apertura | `👀` | Invitación abierta (`abierto > 0`, omitido en notificación de apertura) |

---

## 5. Invitaciones, Búsqueda y Sin Teléfono

### 5.1. `/send [dequien]`

**Sin argumento:**
```text
📤 ¿De quién querés enviar invitaciones?

Elegí una opción para ver los contactos pendientes:

[ Alfredo (12) ] [ Celia (8) ]
[ 🔍 Buscar para Reenviar ]
```

**Con argumento (`/send Celia`):**
```text
📤 Invitaciones para enviar (Celia) - 2 pendientes:

• 📱 Ana Perez (+54 9 11 1234-5678) — tarjeta con: Juan Perez
• 📱 Carlos Gomez (+54 9 11 8765-4321) 👀

👀 = ya abrieron su invitación
```
*(Cada nombre es un enlace a `<BASE_URL>/send/<tel>?id=<gid>` que marca `enviado="si"` y redirige a `wa.me`.)*

### 5.2. `/buscar [query]`

**Prompt (`/buscar` sin argumento):**
```text
🔍 Buscar invitado

Escribí un nombre, apellido, tarjeta o palabra para buscar:

[ ❌ Cancelar ]
```

**Resultado (`/buscar perez`):**
```text
🔍 Resultados para "perez" (1 tarjeta):

💌 Familia Perez (Celia)
• Juan Perez — 🟢 🎫 💳 🍽️
• Ana Perez — ⏳ 🎫
🔗 WhatsApp Juan Perez (+54 9 11 1234-5678)
🌐 https://nos.vamos.acas.ar/familia_perez_a1b2c3
```

### 5.3. `/sintelefono [dequien|todos]`

**Menú:**
```text
📱 ¿De quién querés ver tarjetas sin teléfono? (5 en total)

Elegí una opción:

[ Celia (3) ] [ Alfredo (2) ]
[ 📋 Ver Todas (5) ]
```

**Listado:**
```text
📵 Tarjetas sin teléfono (Celia - 3):

💌 familia_lopez (Celia)
👥 Carlos Lopez, María Lopez
🔗 https://nos.vamos.acas.ar/familia_lopez_112233
```

---

## 6. Gestión de Pagos (`/pagos`)

### 6.1. Menú Principal (`_handle_pagos_menu`)
```text
💳 Gestión de Pagos

• Comprobantes por confirmar: 1 tarjetas
• Total pagado: $1.440.000 (9 tarjetas · 16 invitados)
  🍽️ Cena: $1.260.000 (8 tarjetas · 12 invitados)
  🎉 Baile: $180.000 (1 tarjetas · 4 invitados)

[ ⏳ Comprobantes por confirmar (1) ]
[ 💳 Pago sin confirmación (0) ]
[ ⏳ Confirmación sin pago (3) ]
[ 🔍 Buscar ]
[ 🏠 Menú ]
```

### 6.2. Vistas de Pagos

**`⏳ Comprobantes por confirmar` (`pagos:por_confirmar`):**
```text
⏳ Gaby Luna
• Diana Kessler — $105.000 · Sin pagar
• Gaby Luna — $105.000 · 💰 Pagado
🔗 Ver comprobante 1 — 💰 $150.000
🧾 Comprobantes: $150.000 · Asignado: $105.000 · Disponible: $45.000

[ 👁️ Ver comprobante ] [ ✏️ Monto ($150.000) ]
[ 🌓 Pago parcial: Diana Kessler (+$45.000) ]
[ 💳 Volver a Pagos ]
```

**`💳 Pago sin confirmación` (`pagos:pago_sin_conf`):**
```text
💳 Familia Test
⏳ • Ana Perez — $105.000 · 💰 Pagado

[ 💳 Volver a Pagos ]
```

**`⏳ Confirmación sin pago` (`pagos:conf_sin_pago`):**
```text
⏳ Familia Gomez
🟢 • Luis Gomez — $105.000 · Sin pagar

[ 📎 Subir comprobante (Familia Gomez) ]
[ 💳 Volver a Pagos ]
```

**`🔍 Buscar` en pagos (`pagos:buscar`):**
```text
💳 Marcos Y Mariangeles · 📎 1 comp.
• Abril Masramon — $45.000 · 💰 Pagado
• Analuz Masramon — $45.000 · 💰 Pagado
• Gabriel Molina — $45.000 · 💰 Pagado
• Marcos Rezinovsky — $0 · 💌 Invitado
• Mariangeles Giuliani — $0 · 💌 Invitado
• Roberto Tato Herrera — $45.000 · 💰 Pagado
📎 Comprobante 1 — 💰 $180.000
🧾 Comprobantes: $180.000 · Asignado: $180.000 · Disponible: $0

[ ↩️ Desmarcar pago: Abril Masramon ]
...
[ 👁️ Ver comprobante ] [ ✏️ Monto ($180.000) ]
[ 📎 Subir comprobante (Marcos Y Mariangeles) ]
[ 🔍 Buscar otro ] [ 💳 Volver a Pagos ]
```

### 6.3. Comprobantes y Montos

**Subida por Telegram (`pagos_up:<inv>`):**
```text
📎 Subir comprobante para Familia Perez

Enviame ahora la foto o PDF del comprobante:

[ ❌ Cancelar ]
```
Al recibir el archivo, notifica al resto de suscriptores (excluyendo a quien lo subió) y pide inmediatamente confirmar el monto:
```text
✅ Comprobante guardado para Familia Perez
🔗 Ver archivo
```
*(Seguido del prompt `💵 Confirmar monto del Comprobante` con los botones rápidos.)*

**Confirmar / editar monto (`pagos_comp_m:<inv>:<idx>`):**
```text
💵 Confirmar monto del Comprobante 1/1
💌 Tarjeta: Gaby Luna

Escribí el monto (ej: 105000) o elegí una opción:

[ 💰 $105.000 ] [ 💰 $210.000 ]
[ ❌ Cancelar ]
```

**Respuesta tras confirmar monto — Caso A (Cubre el total, auto-distribuye):**
```text
✅ Monto confirmado para Comprobante 1/1 de Gaby Luna: $210.000

🎉 ¡Los comprobantes cubren el total ($210.000)! Se marcó automáticamente como pagado a: Diana Kessler, Gaby Luna.

[ ⏳ Ver pendientes por confirmar ]
[ 💳 Menú Pagos ]
```

**Respuesta tras confirmar monto — Caso B (Parcial, pregunta cómo asignar):**
```text
✅ Monto confirmado para Comprobante 1/1 de Gaby Luna: $150.000

• Diana Kessler — $105.000 · Sin pagar
• Gaby Luna — $105.000 · Sin pagar
🧾 Comprobantes: $150.000 · Asignado: $0 · Disponible: $150.000

¿Cómo querés asignar el saldo disponible?

[ 💰 Confirmar pago: Diana Kessler ($105.000) ]
[ 💰 Confirmar pago: Gaby Luna ($105.000) ]
[ ⏳ Ver pendientes por confirmar ]
[ 💳 Menú Pagos ]
```

**Respuesta tras confirmar monto — Caso C (Déficit al editar, reinicia asignaciones previas):**
```text
✅ Monto confirmado para Comprobante 1/1 de Familia Perez: $150.000

⚠️ El nuevo monto total ($150.000) es menor a lo ya asignado ($210.000). Se reiniciaron las asignaciones previas de: Ana Perez, Luis Perez. Elegí cómo asignar de nuevo:

• Ana Perez — $105.000 · Sin pagar
• Luis Perez — $105.000 · Sin pagar
🧾 Comprobantes: $150.000 · Asignado: $0 · Disponible: $150.000

¿Cómo querés asignar el saldo disponible?

[ 💰 Confirmar pago: Ana Perez ($105.000) ]
[ 💰 Confirmar pago: Luis Perez ($105.000) ]
[ ⏳ Ver pendientes por confirmar ]
[ 💳 Menú Pagos ]
```

**Respuesta tras confirmar pago de una persona cuando aún queda saldo (`pagos_ok_p:<gid>`):**
```text
✅ Pago confirmado para Gaby Luna ($105.000).

• Diana Kessler — $105.000 · Sin pagar
• Gaby Luna — $105.000 · 💰 Pagado
🧾 Comprobantes: $150.000 · Asignado: $105.000 · Disponible: $45.000

¿Cómo querés asignar el saldo disponible?

[ 🌓 Pago parcial: Diana Kessler (+$45.000) ]
[ ⏳ Ver pendientes por confirmar ]
[ 💳 Menú Pagos ]
```

---

## 7. Recordatorios (`/recordatorios`)

**Paso 1 — Segmento (`cmd:recordatorios`):**
```text
📣 Recordatorios por WhatsApp

Elegí a quiénes querés enviar un recordatorio:
• 👀 No abrieron: 12 pendientes
• ⏳ Sin confirmar: 45 pendientes
• 📅 Recordar fecha: 80 pendientes
• 💳 Pago pendiente: 9 pendientes

[ 👀 No abrieron (12) ]
[ ⏳ Sin confirmar (45) ]
[ 📅 Recordar fecha (80) ]
[ 💳 Pago pendiente (9) ]
[ 🏠 Menú ]
```

**Paso 2 — Filtro por origen (`rec_seg:sin_confirmar`):**
```text
📣 ⏳ Sin confirmar

¿De quién querés filtrar? (45 pendientes):

[ 👥 Todos (45) ]
[ Alfredo (25) ] [ Celia (20) ]
[ ◀️ Volver ]
```

**Paso 3 — Slide opcional para `{link}` (`rec_dq:Celia`):**
```text
📣 ⏳ Sin confirmar

¿Querés que {link} abra en algún slide específico?

[ 🏠 Inicio (sin slide) ]
[ 📝 #rsvp ] [ 📍 #lugar ]
[ ◀️ Volver ]
```

**Paso 4 — Plantilla o mensaje propio (`rec_sl:rsvp`):**
```text
✉️ Mensaje del recordatorio (Link: #rsvp)

Plantilla sugerida:
¡Hola {nombre}! Te recordamos confirmar tu asistencia a nuestro casamiento ingresando acá: {link}

Podés usar {nombre}, {grupo} y {link}.

[ ✅ Usar esta plantilla ]
[ ✏️ Escribir mensaje propio ]
[ ◀️ Volver ]
```

**Paso 4b — Vista previa si se escribió mensaje propio (`awaiting_rec_msg`):**
```text
👀 Vista previa (20 destinatarios):

Hola Ana, confirmá tu asistencia en https://nos.vamos.acas.ar/inv_1_abc123#rsvp

[ ✅ Generar links (20) ]
[ ✏️ Cambiar texto ]
[ ❌ Cancelar ]
```

**Resultado final — Lista de links (`rec_go` / `rec_go_custom`):**
```text
📣 Recordatorio: ⏳ Sin confirmar (20 pendientes)
Al tocar cada link se abre WhatsApp y queda marcado en la planilla:

📱 Ana Perez (+54 9 11 1234-5678)
📱 Carlos Gomez (+54 9 11 8765-4321)

[ 📣 Volver a Recordatorios ]
```
*(Cada nombre enlaza a `<BASE_URL>/r/<tag>/<gid>`, que ignora crawlers, agrega `<tag>` en la columna `recordatorios` del Google Sheet y redirige a `https://wa.me/<tel>?text=<mensaje_renderizado>`.)*

---

## 8. Referencia de `callback_data` y Estados

### Estados conversacionales (`_user_states`)
| Estado | Origen | Qué espera |
|---|---|---|
| `awaiting_search_query` | `send:search`, `/buscar` | Texto libre de búsqueda |
| `awaiting_pagos_search` | `pagos:buscar` | Texto libre para buscar en pagos |
| `awaiting_comprobante:<inv_id>` | `pagos_up:<inv_prefix>` | Foto o documento (PDF/imagen) |
| `awaiting_comp_monto:<inv_id>:<idx>` | `pagos_comp_m:<inv_prefix>:<idx>` | Monto numérico (ej. `105000`) |
| `awaiting_rec_msg` | `rec_edit` | Mensaje personalizado para recordatorio |

### Callbacks (`inline_keyboard`)
| Prefijo / Valor | Handler |
|---|---|
| `cmd:menu`, `cmd:cancel` | Menú principal |
| `cmd:status` | Estadísticas generales |
| `cmd:send`, `send:search`, `send:<dq>` | Envío y búsqueda de invitaciones |
| `cmd:sintelefono`, `sintelefono:<dq>` | Tarjetas sin teléfono |
| `cmd:pagos` | Menú de pagos |
| `pagos:por_confirmar`, `pagos:pago_sin_conf`, `pagos:conf_sin_pago`, `pagos:buscar` | Vistas y filtros de pagos |
| `pagos_up:<inv>` | Solicita subir comprobante |
| `pagos_ver:<inv>:<idx>` | Envía preview de comprobante |
| `pagos_comp_m:<inv>:<idx>`, `pagos_comp_set:<inv>:<idx>:<monto>` | Confirmar / editar monto |
| `pagos_comp_del:<inv>:<idx>`, `pagos_comp_del_ok:<inv>:<idx>` | Solicita confirmación y elimina comprobante + archivo |
| `pagos_ok_p:<gid>`, `pagos_unok_p:<gid>`, `pagos_ok_g:<inv>` | Confirmar / desmarcar pagos |
| `cmd:recordatorios`, `rec_seg:<tag>`, `rec_dq:<dq>`, `rec_sl:<slide>`, `rec_edit`, `rec_go`, `rec_go_custom` | Wizard de recordatorios |
