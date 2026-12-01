# 🤖 Documentación del Bot de Telegram — Boda

Guía completa de formatos de mensajes, emojis, comandos, flujos interactivos, `callback_data`, estados conversacionales y notificaciones automáticas implementados en [`api/app/telegram_bot.py`](api/app/telegram_bot.py) y [`api/app/app.py`](api/app/app.py).

---

## 1. Arquitectura y Autenticación

- **Modo de ejecución**: Long-polling en segundo plano (`start_telegram_bot`) y webhook opcional `POST /telegram/webhook` (validado con `X-Telegram-Bot-Api-Secret-Token`).
- **Suscriptores autorizados**: Persistidos en `/data/telegram_subscribers.json` (`TELEGRAM_SUBSCRIBERS_FILE`).
- **Deep-link de autorización**: `GET /telegram/auth-link` (protegido con `API_KEY`) devuelve `https://t.me/<TELEGRAM_BOT_NAME>?start=<TELEGRAM_AUTH_SECRET>`.
- **Comandos de sesión**:
  - `/start <secret>`: Suscribe el `chat_id` y envía el menú principal. Si falta el secreto o es inválido, responde `🔒 Acceso no autorizado`.
  - `/stop`: Elimina el `chat_id` de la lista de suscriptores.
- **Formato y zona horaria**: Todos los mensajes usan `parse_mode="HTML"` (`disable_web_page_preview=True`) y hora en zona `America/Argentina/Buenos_Aires` (`dd/mm/YYYY HH:MM hs`).

---

## 2. Menú Principal y Comandos

Cualquier texto libre (sin estado conversacional activo) o comando no reconocido muestra el menú principal (`_send_main_menu`):

```text
👋 Hola <Nombre>. ¿Qué querés hacer?
```

**Botones del menú principal (`_get_main_menu_markup`):**

| Botón | `callback_data` | Acción |
|---|---|---|
| `📊 Estado / Resumen` | `cmd:status` | Muestra estadísticas generales (`/status`) |
| `📤 Enviar Invitaciones` | `cmd:send` | Flujo de envío por `dequien` (`/send`) |
| `🔍 Buscar y Reenviar` | `send:search` | Búsqueda de invitados para reenviar (`/buscar`) |
| `📵 Sin Teléfono` | `cmd:sintelefono` | Lista tarjetas sin teléfono (`/sintelefono`) |
| `💳 Pagos` | `cmd:pagos` | Menú de gestión de pagos (`/pagos`) |
| `📣 Recordatorios` | `cmd:recordatorios` | Wizard de recordatorios por WhatsApp (`/recordatorios`) |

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

---

## 3. Notificaciones Automáticas (Broadcast)

Todas las notificaciones se envían de forma asíncrona (`broadcast_message` / `broadcast_comprobante_preview`) a todos los suscriptores autorizados.

### 3.1. Invitación abierta (`notify_invitation_opened`)
- **Cooldown**: `OPEN_COOLDOWN_SECONDS` (default `60s`) por `invitacion_id`.
- **Lista vertical de invitados**: cada invitado aparece en una línea propia con sus emojis de estado (asistencia, nivel, pago y menú, sin palabras extra ni `👀`).
- **Celebración Top #1 en visitas** (cuando `open_count > 1` y supera o iguala al líder previo):
  - **Empate (`open_count == other_max`)**:
    ```text
    🤝👑 ¡EMPATE EN EL #1 DE VISITAS!
    ⚡ Alcanzó a <Otro Grupo> (<N> visitas)
    ```
  - **Nuevo #1 (`open_count > other_max` y `open_count - 1 <= other_max`)**:
    ```text
    🏆👑 ¡NUEVO #1 EN VISITAS!
    🔥 Superó a <Otro Grupo> (<N> visitas)
    ```
  - **Mantiene el #1 (`open_count - 1 > other_max`)**:
    ```text
    👑 ¡Sigue #1 en visitas! (2.º: <Otro Grupo> · <N>)
    ```
- **Formato completo**:
  ```text
  [Banner Top #1 opcional]
  💌 Invitación abierta (Visita #<N>)
  👥 Grupo: <Grupo>
  • <Nombre Apellido> — 🟢 🎫 💳 🍽️
  • <Nombre Apellido> — ⏳ 💌
  🕒 Hora: dd/mm/YYYY HH:MM hs
  ```

### 3.2. Confirmación RSVP (`notify_rsvp_on_flush`)
- **Disparador**: Se marca el grupo como modificado (`mark_invitation_dirty`) con debounce de 5 segundos o flush inmediato al salir de la página/slide.
- **Formato**:
  ```text
  📋 Confirmación RSVP actualizada
  💌 Grupo: <Grupo>

  • <Nombre>: ✅ Asiste (Menú: <Menú>, 🌾 Sin gluten)
  • <Nombre>: ❌ No asiste
  • <Nombre>: ⏳ Pendiente

  🕒 Hora: dd/mm/YYYY HH:MM hs
  ```

### 3.3. Comprobante recibido (`notify_comprobante_uploaded`)
- **Disparador**: Al subir un comprobante desde el formulario RSVP (`POST /<token>/comprobante`).
- **Envío directo de imagen**: No envía link al navegador; envía directamente la imagen vía `broadcast_comprobante_preview` (`sendPhoto`, convirtiendo PDFs a PNG página por página; fallback a `sendDocument` o texto si falla).
- **Caption y botón**:
  ```text
  💳 Comprobante de pago recibido
  💌 Grupo: <Grupo>
  👤 Invitados: <Lista de nombres>
  🕒 Hora: dd/mm/YYYY HH:MM hs
  ```
  Botón inline: `💵 Confirmar monto` (`pagos_comp_m:<inv_prefix>:-1`).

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
- Sin argumento: lista cada `dequien` con la cantidad de contactos que tienen teléfono y `enviado != si`, más botón `🔍 Buscar para Reenviar` (`send:search`).
- Con argumento (`send:<dequien>` o `/send <dequien>`): lista los destinatarios ordenados alfabéticamente con link `<BASE_URL>/send/<tel>?id=<gid>` (al tocarlo marca `enviado="si"` y redirige a `wa.me`), indicando acompañantes de la misma tarjeta y `👀` si ya fue abierta. Se divide en chunks de hasta 3500 caracteres.

### 5.2. `/buscar [query]`
- Busca sin distinguir acentos ni mayúsculas por nombre, apellido, `invitacion`, `invitacion_id` o `dequien`.
- Muestra tarjetas coincidentes (hasta 10 mensajes) con sus integrantes, íconos (`_format_guest_icons`), link directo a WhatsApp (`/send/<tel>?id=<gid>`) y URL de la tarjeta.

### 5.3. `/sintelefono [dequien|todos]`
- Agrupa tarjetas que no tienen ningún teléfono cargado, permitiendo filtrar por `dequien` (`sintelefono:<origen>`) o ver `todos`.

---

## 6. Gestión de Pagos (`/pagos`)

### 6.1. Menú Principal (`_handle_pagos_menu`)
```text
💳 Gestión de Pagos

• Comprobantes por confirmar: <N> tarjetas
• Total pagado: $<total> (<tarjetas> tarjetas · <invitados> invitados)
  🍽️ Cena: $<cena_total> (<cena_tarjetas> tarjetas · <cena_invitados> invitados)
  🎉 Baile: $<baile_total> (<baile_tarjetas> tarjetas · <baile_invitados> invitados)
```

**Botones:**
- `⏳ Comprobantes por confirmar (N)` → `pagos:por_confirmar`
- `💳 Pago sin confirmación (N)` → `pagos:pago_sin_conf`
- `⏳ Confirmación sin pago (N)` → `pagos:conf_sin_pago`
- `🔍 Buscar` → `pagos:buscar`
- `🏠 Menú` → `cmd:menu`

### 6.2. Vistas de Pagos
- **`pagos:por_confirmar`**: Tarjetas con comprobantes cuyo monto aún no fue confirmado o que aún tienen saldo `Disponible > 0` con invitados pendientes. Muestra cada integrante (`_format_guest_monto_line`: `💰 Pagado`, `🌓 Parcial ($X / faltan $Y)`, `🔴 No asiste`, `Sin pagar`, `💌 Invitado`), links de comprobantes y botones de confirmación según saldo disponible.
- **`pagos:pago_sin_conf`**: Tarjetas con al menos un invitado que tiene pago registrado (`_get_paid_amount > 0`) pero cuya asistencia no es `si`/`confirmado`.
- **`pagos:conf_sin_pago`**: Tarjetas con al menos un invitado que paga (`_is_paying_guest`) con asistencia confirmada (`si`) y pago incompleto (`not _is_paid_record`), con botón `📎 Subir comprobante`.
- **`pagos:buscar`**: Busca tarjetas para ver estado de pago, gestionar comprobantes (`Ver comprobante`, `Monto`, `Subir comprobante`), confirmar o desmarcar pagos (`pagos_unok_p:<gid>`).

### 6.3. Comprobantes y Montos
- **Subida por Telegram (`pagos_up:<inv_prefix>`)**: Activa estado `awaiting_comprobante:<inv_id>`. Acepta foto o documento (`.pdf`, `.jpg`, `.jpeg`, `.png`, `.webp`), guarda el archivo en `COMPROBANTES_DIR` y actualiza la columna `comprobante`.
- **Ver comprobante (`pagos_ver:<inv_prefix>:<idx>`)**: Envía el archivo como imagen (convirtiendo PDF a PNG con PyMuPDF `fitz` o fallback a documento). Si `idx == -1` y hay varios, envía el último.
- **Confirmar / editar monto (`pagos_comp_m:<inv_prefix>:<idx>`)**:
  - Ofrece botones rápidos (`pagos_comp_set:<inv_prefix>:<idx>:<monto>`) con los valores de tarjeta individuales, el total esperado y el restante, o ingreso manual (`awaiting_comp_monto:<inv_prefix>:<idx>`).
  - Guarda en `montocomprobante` (`archivo1: monto1\narchivo2: monto2`).
  - **Reinicio por déficit**: Si ya había pagos asignados (`total_assigned > 0`) y el nuevo `total_comp < total_assigned`, reinicia `pagado = ""` en los invitados de esa tarjeta, avisa en el mensaje y muestra las opciones para reasignar.
  - **Sobra respecto a lo asignado (`total_comp > total_assigned`)**: Conserva las asignaciones previas; si `total_comp >= expected_total` auto-distribuye `montotarjeta` a todos los pendientes (e informa excedente si sobra), y si `total_comp < expected_total` muestra el saldo `Disponible` y botones para asignar lo restante.
- **Confirmar pago por persona / grupo (`pagos_ok_p:<gid>`, `pagos_ok_g:<inv_prefix>`, `pagos_unok_p:<gid>`)**:
  - Si `available >= faltan`, marca el total restante; si `0 < available < faltan`, registra un pago parcial (`🌓 Pago parcial: ... (+$...)`).
  - Si tras confirmar a una persona todavía queda saldo `Disponible > 0` e invitados pendientes, muestra automáticamente la UI para seguir asignando sin volver al menú.

---

## 7. Recordatorios (`/recordatorios`)

Flujo guiado en 4 pasos para enviar recordatorios personalizados por WhatsApp con tracking automático en la columna `recordatorios` del Google Sheet:

1. **Segmento (`rec_seg:<tag>`)** — excluye a quienes no tienen teléfono o ya tienen `<tag>` en `recordatorios`:
   - `no_abrio`: `👀 No abrieron` (`enviado == si` y `abierto == 0`)
   - `sin_confirmar`: `⏳ Sin confirmar` (`confirmacion` vacía)
   - `fecha`: `📅 Recordar fecha` (`confirmacion == si`)
   - `pago`: `💳 Pago pendiente` (`_is_paying_guest`, `confirmacion == si`, `not _is_paid_record`)
2. **Filtro por origen (`rec_dq:<dq>`)**: `Todos` (`all`) o un `dequien` específico.
3. **Slide opcional (`rec_sl:<slide>`)**: `🏠 Inicio (sin slide)` o cualquier slide visible de `/data/slides.json` (ej. `#rsvp`, `#lugar`).
4. **Mensaje (`rec_go` / `rec_edit` → `awaiting_rec_msg` → `rec_go_custom`)**:
   - Permite usar la plantilla sugerida o escribir un texto libre con `{nombre}`, `{grupo}` y `{link}` (que incluye `#<slide>` si se eligió uno).
   - Muestra una **vista previa** con el primer destinatario antes de generar los links.
5. **Tracking y redirección (`GET /r/<tag>/<gid>`)**:
   - Guarda `{message, slide, updated_at}` en `/data/recordatorios.json` (`RECORDATORIOS_FILE`).
   - Genera links `<BASE_URL>/r/<tag>/<gid>` deduplicados por `(invitacion, telefono)`.
   - Al tocar el link (ignorando crawlers de WhatsApp/Meta/Telegram), el servidor agrega `<tag>` en la columna `recordatorios` del invitado y redirige (`302`) a `https://wa.me/<tel>?text=<mensaje_renderizado>`.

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
| `pagos_ok_p:<gid>`, `pagos_unok_p:<gid>`, `pagos_ok_g:<inv>` | Confirmar / desmarcar pagos |
| `cmd:recordatorios`, `rec_seg:<tag>`, `rec_dq:<dq>`, `rec_sl:<slide>`, `rec_edit`, `rec_go`, `rec_go_custom` | Wizard de recordatorios |
