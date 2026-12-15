import json
import os
os.environ["TESTING"] = "1"
os.environ["FLASK_ENV"] = "testing"
os.environ["DATA_DIR"] = "/tmp/boda_test_data"
os.environ["CACHE_FILE_PATH"] = "/tmp/boda_test_data/sheet_cache.json"
os.environ["LOG_FILE_PATH"] = "/tmp/boda_test_data/api.log"
os.environ["COMPROBANTES_DIR"] = "/tmp/boda_test_data/comprobantes"
os.environ["TELEGRAM_SUBSCRIBERS_FILE"] = "/tmp/boda_test_data/telegram_subscribers.json"
os.environ["TELEGRAM_LOG_FILE"] = "/tmp/boda_test_data/telegram.log"
os.makedirs("/tmp/boda_test_data", exist_ok=True)
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock

import telegram_bot


class TestTelegramBot(unittest.TestCase):

    def setUp(self):
        # Create a temporary file for subscribers
        self.temp_dir = tempfile.TemporaryDirectory()
        self.subscribers_path = os.path.join(self.temp_dir.name, "subscribers.json")
        self.log_path = os.path.join(self.temp_dir.name, "telegram.log")
        telegram_bot.SUBSCRIBERS_FILE = self.subscribers_path
        telegram_bot.TELEGRAM_LOG_FILE = self.log_path
        telegram_bot._subscribers_cache = None
        telegram_bot._last_opened.clear()
        telegram_bot._dirty_rsvp_sessions.clear()
        telegram_bot._user_states.clear()

        # Mock token and secret
        telegram_bot.TELEGRAM_BOT_TOKEN = "test_bot_token_123"
        telegram_bot.TELEGRAM_BOT_NAME = "celiayalfredo_bot"
        telegram_bot.TELEGRAM_AUTH_SECRET = "boda_cya_admin_telegram_2027"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_get_auth_link(self):
        link = telegram_bot.get_auth_link()
        self.assertEqual(link, "https://t.me/celiayalfredo_bot?start=boda_cya_admin_telegram_2027")

    def test_subscriber_management(self):
        self.assertFalse(telegram_bot.is_subscribed(123456))
        
        # Add subscriber
        added = telegram_bot.add_subscriber(123456, {"username": "alfredo", "first_name": "Alfredo"})
        self.assertTrue(added)
        self.assertTrue(telegram_bot.is_subscribed(123456))

        # Adding same subscriber again returns False
        self.assertFalse(telegram_bot.add_subscriber(123456))

        # Verify persisted on disk
        self.assertTrue(os.path.exists(self.subscribers_path))
        with open(self.subscribers_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            self.assertEqual(len(data["subscribers"]), 1)
            self.assertEqual(data["subscribers"][0]["chat_id"], 123456)

        # Remove subscriber
        removed = telegram_bot.remove_subscriber(123456)
        self.assertTrue(removed)
        self.assertFalse(telegram_bot.is_subscribed(123456))

    @patch("telegram_bot.send_message")
    def test_handle_start_unauthorized(self, mock_send):
        update = {
            "update_id": 1,
            "message": {
                "chat": {"id": 99999},
                "from": {"first_name": "Intruder"},
                "text": "/start"
            }
        }
        telegram_bot._handle_update(update)
        self.assertFalse(telegram_bot.is_subscribed(99999))
        mock_send.assert_called_once()
        self.assertIn("Bot privado", mock_send.call_args[0][1])

    @patch("telegram_bot.send_message")
    def test_handle_start_authorized(self, mock_send):
        update = {
            "update_id": 2,
            "message": {
                "chat": {"id": 88888},
                "from": {"first_name": "Alfredo", "username": "alfrenovsky"},
                "text": "/start boda_cya_admin_telegram_2027"
            }
        }
        telegram_bot._handle_update(update)
        self.assertTrue(telegram_bot.is_subscribed(88888))
        mock_send.assert_called_once()
        self.assertIn("Autorizado con éxito", mock_send.call_args[0][1])
        self.assertNotIn("/status", mock_send.call_args[0][1])
        btns = [b["callback_data"] for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("cmd:pagos", btns)
        self.assertIn("cmd:recordatorios", btns)

    @patch("telegram_bot.send_message")
    def test_handle_status_authorized(self, mock_send):
        # First subscribe
        telegram_bot.add_subscriber(88888)

        mock_table = MagicMock()
        sample_records = [
            {"nombre": "Celia", "dequien": "Celia Familia", "confirmacion": "si", "pagado": "si"},
            {"nombre": "Alfredo", "dequien": "Alfredo Amigos", "confirmacion": "si", "pagado": ""},
            {"nombre": "Ari", "dequien": "Alfredo Familia", "confirmacion": "no", "pagado": ""},
            {"nombre": "Invitado", "dequien": "Celia Amigos", "confirmacion": "", "pagado": ""},
        ]
        mock_table.get_all.return_value = sample_records
        mock_table.get_all_records.return_value = sample_records

        update = {
            "update_id": 3,
            "message": {
                "chat": {"id": 88888},
                "from": {"first_name": "Alfredo"},
                "text": "/status"
            }
        }
        telegram_bot._handle_update(update, table=mock_table)
        mock_table.flush_local_to_remote.assert_called_once()
        mock_table.get_all.assert_called_once_with(force_remote=True)
        mock_send.assert_called_once()
        text = mock_send.call_args[0][1]
        self.assertIn("• Total: <b>4</b>", text)
        self.assertIn("• ✅ Confirmados: <b>2</b>", text)
        self.assertIn("• ❌ No asisten: <b>1</b>", text)
        self.assertIn("• ⏳ Pendientes: <b>1</b>", text)
        self.assertIn("👥 <b>Por origen (de quién):</b>", text)
        self.assertIn("• <b>Celia:</b> <b>2</b> (✅ 1 · ❌ 0 · ⏳ 1 · 💳 1)", text)
        self.assertIn("• <b>Alfredo:</b> <b>2</b> (✅ 1 · ❌ 1 · ⏳ 0 · 💳 0)", text)
        self.assertIn("• 📖 Abiertas: <b>0</b>", text)
        self.assertIn("💳 <b>Pagos:</b>", text)
        self.assertIn("• ✅ Grupos completos pagados: <b>0</b>", text)
        self.assertIn("• ⚠️ Invitaciones con pago parcial: <b>1</b>", text)
        self.assertIn("• 🎫 Invitaciones individuales pagadas: <b>1</b>", text)
        self.assertIn("Sincronizado con Google Sheets", text)

    @patch("telegram_bot.send_message")
    def test_handle_stop(self, mock_send):
        telegram_bot.add_subscriber(88888)
        self.assertTrue(telegram_bot.is_subscribed(88888))

        update = {
            "update_id": 4,
            "message": {
                "chat": {"id": 88888},
                "from": {"first_name": "Alfredo"},
                "text": "/stop"
            }
        }
        telegram_bot._handle_update(update)
        self.assertFalse(telegram_bot.is_subscribed(88888))
        mock_send.assert_called_once()
        self.assertIn("Notificaciones desactivadas", mock_send.call_args[0][1])

    @patch("telegram_bot.broadcast_message")
    def test_notify_invitation_opened_and_cooldown(self, mock_broadcast):
        guests = [
            {"nombre": "Celia", "apellido": "Muzaber", "confirmacion": "si", "nivel": "Invitado", "pa": "vegano"},
            {"nombre": "Alfredo", "apellido": "Rezinovsky", "confirmacion": "", "nivel": "Reserva", "pa": "general"},
        ]
        
        # 1st open: triggers notification
        telegram_bot.notify_invitation_opened("celia_y_alfredo", guests, open_count=2)
        self.assertEqual(mock_broadcast.call_count, 1)
        msg = mock_broadcast.call_args[0][0]
        self.assertIn("Invitación abierta (Visita #2)", msg)
        self.assertIn("• Celia Muzaber — 🟢 💌 🌱\n• Alfredo Rezinovsky — ⏳ 🎫 🍽️", msg)
        self.assertNotIn("Invitados:", msg)

        # 2nd open immediately after: suppressed by cooldown!
        telegram_bot.notify_invitation_opened("celia_y_alfredo", guests)
        self.assertEqual(mock_broadcast.call_count, 1)

        # 3rd open after 61 seconds (past 1-min cooldown): triggers notification
        now = time.time()
        with patch("time.time", return_value=now + 65):
            telegram_bot.notify_invitation_opened("celia_y_alfredo", guests)
            self.assertEqual(mock_broadcast.call_count, 2)

    @patch("telegram_bot.broadcast_message")
    def test_rsvp_dirty_session_and_flush_notification(self, mock_broadcast):
        # Modifying form marks session dirty with uppercase/spaces/dashes (no broadcast)
        telegram_bot.mark_invitation_dirty("Celia_y_Alfredo")
        self.assertEqual(mock_broadcast.call_count, 0)

        # Leaving form calls flush with lowercase slug -> triggers single consolidated broadcast
        guests = [
            {"nombre": "Celia", "apellido": "Muzaber", "confirmacion": "si", "menu": "general", "celiaco": "si"},
            {"nombre": "Alfredo", "apellido": "Rezinovsky", "confirmacion": "si", "menu": "general", "celiaco": ""},
            {"nombre": "Ari", "apellido": "Gato", "confirmacion": "no"}
        ]
        telegram_bot.notify_rsvp_on_flush("celia_y_alfredo", guests)
        self.assertEqual(mock_broadcast.call_count, 1)
        msg = mock_broadcast.call_args[0][0]
        self.assertIn("Confirmación RSVP actualizada", msg)
        self.assertIn("Celia Muzaber", msg)
        self.assertIn("✅ Asiste (Menú: General, 🌾 Sin gluten)", msg)
        self.assertIn("Alfredo Rezinovsky", msg)
        self.assertIn("Ari Gato", msg)
        self.assertIn("❌ No asiste", msg)

        # Next flush without changes -> does NOT broadcast again (no spam)
        telegram_bot.notify_rsvp_on_flush("celia_y_alfredo", guests)
        self.assertEqual(mock_broadcast.call_count, 1)

    @patch("telegram_bot.broadcast_comprobante_preview")
    def test_notify_comprobante_uploaded(self, mock_broadcast_preview):
        guests = [{"nombre": "Celia", "apellido": "Muzaber"}]
        telegram_bot.notify_comprobante_uploaded("celia_y_alfredo", "comprobante_123.pdf", "https://example.com/comprobante_123.pdf", guests)
        self.assertEqual(mock_broadcast_preview.call_count, 1)
        self.assertEqual(mock_broadcast_preview.call_args[0][0], "https://example.com/comprobante_123.pdf")
        caption = mock_broadcast_preview.call_args[1]["caption"]
        self.assertIn("Comprobante de pago recibido", caption)
        self.assertNotIn("https://example.com/comprobante_123.pdf", caption)
        btns = [b for row in mock_broadcast_preview.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertTrue(any(b["callback_data"] == "pagos_comp_m:celia_y_alfredo:-1" for b in btns))

    @patch("telegram_bot.send_message")
    def test_handle_webhook_update(self, mock_send):
        update = {
            "update_id": 10,
            "message": {
                "chat": {"id": 11111},
                "from": {"first_name": "Alfredo"},
                "text": "/start boda_cya_admin_telegram_2027"
            }
        }
        res = telegram_bot.handle_webhook_update(update)
        self.assertTrue(res)
        self.assertTrue(telegram_bot.is_subscribed(11111))
        mock_send.assert_called_once()

    def test_flask_webhook_endpoint(self):
        from app import app
        client = app.test_client()

        # 1. Invalid secret token header -> 403
        res = client.post(
            "/telegram/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong_secret"}
        )
        self.assertEqual(res.status_code, 403)

        # 2. Valid secret token header -> 200
        with patch("telegram_bot.handle_webhook_update") as mock_handler:
            mock_handler.return_value = True
            res = client.post(
                "/telegram/webhook",
                json={"update_id": 1},
                headers={"X-Telegram-Bot-Api-Secret-Token": "boda_cya_admin_telegram_2027"}
            )
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertTrue(data["ok"])
            mock_handler.assert_called_once()

    @patch("telegram_bot.send_message")
    def test_handle_send_command(self, mock_send):
        telegram_bot.add_subscriber(88888)
        mock_table = MagicMock()
        mock_table.get_all.return_value = [
            {"id": "0", "invitacion_id": "zara_123", "nombre": "Zara", "apellido": "Alvarez", "dequien": "Celia Amigos", "telefono": "0000", "abierto": "", "url": "http://nos.vamos.acas.ar/i/zara_123"},
            {"id": "1", "invitacion_id": "camila_123", "nombre": "Camila", "apellido": "Perez", "dequien": "Celia Familia", "telefono": "1111", "abierto": "", "url": "http://nos.vamos.acas.ar/i/camila_123"},
            {"id": "1b", "invitacion_id": "camila_123", "nombre": "Mateo", "apellido": "Perez", "dequien": "Celia Familia", "telefono": "", "abierto": "", "url": "http://nos.vamos.acas.ar/i/camila_123"},
            {"id": "2", "invitacion_id": "sofia_123", "nombre": "Sofia", "apellido": "Gomez", "dequien": "Celia Amigos", "telefono": "2222", "abierto": "si", "url": "http://nos.vamos.acas.ar/i/sofia_123"},
            {"id": "2b", "invitacion_id": "alvaro_123", "nombre": "Álvaro", "apellido": "Benitez", "dequien": "Celia Amigos", "telefono": "2223", "abierto": "", "url": "http://nos.vamos.acas.ar/i/alvaro_123"},
            {"id": "3", "invitacion_id": "lucia_123", "nombre": "Lucia", "apellido": "Lopez", "dequien": "Celia Trabajo", "telefono": "", "abierto": "", "url": "http://nos.vamos.acas.ar/i/lucia_123"},
            {"id": "4", "invitacion_id": "martin_123", "nombre": "Martin", "apellido": "Diaz", "dequien": "Alfredo Amigos", "telefono": "3333", "abierto": "", "url": "http://nos.vamos.acas.ar/i/martin_123"},
        ]

        # 1. /send with no argument -> interactive options
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/send"}}, table=mock_table)
        self.assertIn("¿De quién querés enviar invitaciones?", mock_send.call_args[0][1])

        # 2. /send Celia -> includes Álvaro, Camila (with companion Mateo), Sofia, and Zara sorted alphabetically
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/send Celia"}}, table=mock_table)
        call_text = mock_send.call_args[0][1]
        self.assertIn("Álvaro Benitez", call_text)
        self.assertIn("Camila Perez", call_text)
        self.assertIn("/send/1111?id=1", call_text)
        self.assertIn("— Mateo Perez", call_text)
        self.assertIn("Sofia Gomez", call_text)
        self.assertIn("Zara Alvarez", call_text)
        self.assertIn("👀", call_text)
        self.assertNotIn("Lucia Lopez", call_text)

        # Check alphabetical sorting
        pos_alvaro = call_text.find("Álvaro Benitez")
        pos_camila = call_text.find("Camila Perez")
        pos_sofia = call_text.find("Sofia Gomez")
        pos_zara = call_text.find("Zara Alvarez")
        self.assertTrue(pos_alvaro < pos_camila < pos_sofia < pos_zara)

        # 3. /send Alfredo -> includes Martin
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/send Alfredo"}}, table=mock_table)
        self.assertIn("Martin Diaz", mock_send.call_args[0][1])

        # 4. /send Amigos -> no matches
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/send Amigos"}}, table=mock_table)
        self.assertIn("No hay invitaciones pendientes", mock_send.call_args[0][1])

    @patch("telegram_bot.send_message")
    def test_handle_sintelefono_command(self, mock_send):
        telegram_bot.add_subscriber(88888)
        mock_table = MagicMock()
        mock_table.get_all.return_value = [
            # Group 1: fam_garcia (Celia) - 2 guests, NO phone
            {"id": "1", "invitacion_id": "fam_garcia", "nombre": "Juan", "apellido": "Garcia", "dequien": "Celia Familia", "telefono": "", "url": "http://test/i/fam_garcia_111"},
            {"id": "2", "invitacion_id": "fam_garcia", "nombre": "Maria", "apellido": "Garcia", "dequien": "Celia Familia", "telefono": "", "url": "http://test/i/fam_garcia_111"},
            # Group 2: fam_perez (Alfredo) - 1 guest with phone, 1 without
            {"id": "3", "invitacion_id": "fam_perez", "nombre": "Carlos", "apellido": "Perez", "dequien": "Alfredo Amigos", "telefono": "4444", "url": "http://test/i/fam_perez_222"},
            {"id": "4", "invitacion_id": "fam_perez", "nombre": "Ana", "apellido": "Perez", "dequien": "Alfredo Amigos", "telefono": "", "url": "http://test/i/fam_perez_222"},
            # Group 3: amigos_rock (Amigos) - 1 guest, NO phone
            {"id": "5", "invitacion_id": "amigos_rock", "nombre": "Diego", "apellido": "Torres", "dequien": "Amigos Banda", "telefono": "", "url": "http://test/i/amigos_rock_333"},
        ]

        # 1. /sintelefono (interactive menu with inline keyboard, without /sintelefono text list)
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/sintelefono"}}, table=mock_table)
        summary_text = mock_send.call_args[0][1]
        reply_markup = mock_send.call_args[1].get("reply_markup") or {}
        self.assertIn("tarjetas sin teléfono", summary_text.lower())
        self.assertNotIn("/sintelefono", summary_text)
        self.assertIn("inline_keyboard", reply_markup)
        # Check buttons contain Celia Familia and callback_data sintelefono:Celia Familia
        buttons = [btn for row in reply_markup["inline_keyboard"] for btn in row]
        self.assertTrue(any(b["callback_data"] == "sintelefono:Celia Familia" for b in buttons))
        self.assertTrue(any(b["callback_data"] == "sintelefono:Amigos Banda" for b in buttons))
        self.assertTrue(any(b["callback_data"] == "sintelefono:todos" for b in buttons))

        # 2. /sintelefono Celia -> prefix match returns fam_garcia with URL and names
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/sintelefono Celia"}}, table=mock_table)
        celia_text = mock_send.call_args[0][1]
        self.assertIn("fam_garcia", celia_text)
        self.assertIn("Juan Garcia, Maria Garcia", celia_text)
        self.assertIn("http://test/i/fam_garcia_111", celia_text)
        self.assertNotIn("amigos_rock", celia_text)
        self.assertNotIn("fam_perez", celia_text)

        # 2b. /sintelefono Celia Familia -> exact full dequien match
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/sintelefono Celia Familia"}}, table=mock_table)
        celia_fam_text = mock_send.call_args[0][1]
        self.assertIn("fam_garcia", celia_fam_text)

        # 3. /sintelefono todos -> includes both fam_garcia and amigos_rock, excludes fam_perez
        mock_send.reset_mock()
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/sintelefono todos"}}, table=mock_table)
        todos_text = mock_send.call_args[0][1]
        self.assertIn("fam_garcia", todos_text)
        self.assertIn("amigos_rock", todos_text)
        self.assertNotIn("fam_perez", todos_text)

        # 4. callback_query tap on 'sintelefono:Amigos Banda'
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {
                    "id": "cq_sin_1",
                    "data": "sintelefono:Amigos Banda",
                    "message": {"chat": {"id": 88888}}
                }
            }, table=mock_table)
        cb_text = mock_send.call_args[0][1]
        self.assertIn("amigos_rock", cb_text)
        self.assertIn("Diego Torres", cb_text)
        self.assertNotIn("fam_garcia", cb_text)

    @patch("telegram_bot.send_message")
    def test_any_text_shows_clickable_menu(self, mock_send):
        telegram_bot.add_subscriber(88888)
        mock_table = MagicMock()
        mock_table.get_all.return_value = []

        # Any arbitrary text shows clickable inline menu
        telegram_bot._handle_update(
            {"message": {"chat": {"id": 88888}, "from": {"first_name": "Alfredo"}, "text": "hola"}},
            table=mock_table,
        )
        mock_send.assert_called_once()
        reply_markup = mock_send.call_args[1].get("reply_markup") or {}
        buttons = [btn for row in reply_markup.get("inline_keyboard", []) for btn in row]
        callbacks = {b["callback_data"] for b in buttons}
        self.assertIn("cmd:status", callbacks)
        self.assertIn("cmd:send", callbacks)
        self.assertIn("send:search", callbacks)
        self.assertIn("cmd:sintelefono", callbacks)
        self.assertIn("cmd:pagos", callbacks)

        # Clicking cmd:status triggers stats
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {
                    "id": "cq_menu_1",
                    "data": "cmd:status",
                    "from": {"first_name": "Alfredo"},
                    "message": {"chat": {"id": 88888}},
                }
            }, table=mock_table)
        self.assertIn("Estado de la boda", mock_send.call_args[0][1])

    @patch("telegram_bot.send_message")
    def test_send_search_flow_and_icons(self, mock_send):
        telegram_bot.add_subscriber(88888)
        mock_table = MagicMock()
        mock_table.get_all.return_value = [
            {
                "id": "1", "invitacion_id": "fam_perez", "nombre": "Juan", "apellido": "Pérez",
                "dequien": "Celia Amigos", "telefono": "1111", "enviado": "si",
                "confirmacion": "si", "nivel": "Reserva", "pagado": "si",
                "pa": "general", "celiaco": "si", "abierto": "si",
            },
            {
                "id": "2", "invitacion_id": "fam_perez", "nombre": "Ana", "apellido": "Perez",
                "dequien": "Celia Amigos", "telefono": "2222", "enviado": "si",
                "confirmacion": "no", "nivel": "Invitado", "pagado": "",
                "pa": "vegetariano", "celiaco": "", "abierto": "",
            },
            {
                "id": "3", "invitacion_id": "fam_perez", "nombre": "Lucas", "apellido": "Perez",
                "dequien": "Celia Amigos", "telefono": "", "enviado": "",
                "confirmacion": "", "nivel": "Reserva", "pagado": "",
                "pa": "vegano", "celiaco": "", "abierto": "",
            },
            {
                "id": "4", "invitacion_id": "otro_grupo", "nombre": "Carlos", "apellido": "Gomez",
                "dequien": "Alfredo Amigos", "telefono": "4444", "enviado": "",
                "confirmacion": "si", "nivel": "Invitado", "pagado": "",
                "pa": "general", "celiaco": "", "abierto": "",
            },
        ]

        # 1. /send includes search button
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/send"}}, table=mock_table)
        reply_markup = mock_send.call_args[1].get("reply_markup") or {}
        buttons = [btn for row in reply_markup.get("inline_keyboard", []) for btn in row]
        self.assertTrue(any(b["callback_data"] == "send:search" for b in buttons))

        # 2. Clicking send:search sets state and asks for word
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {
                    "id": "cq_search_1",
                    "data": "send:search",
                    "from": {"first_name": "Alfredo"},
                    "message": {"chat": {"id": 88888}},
                }
            }, table=mock_table)
        self.assertEqual(telegram_bot._user_states.get("88888"), "awaiting_search_query")
        self.assertIn("Buscar invitado", mock_send.call_args[0][1])

        # 3. Typing "perez" (accent-insensitive) returns all 3 Perez guests (including sent & no-phone) with only icons
        mock_send.reset_mock()
        telegram_bot._handle_update(
            {"message": {"chat": {"id": 88888}, "from": {"first_name": "Alfredo"}, "text": "perez"}},
            table=mock_table,
        )
        self.assertNotIn("88888", telegram_bot._user_states)
        res_text = mock_send.call_args[0][1]
        self.assertIn("Juan Pérez", res_text)
        self.assertIn("/send/1111?id=1", res_text)
        self.assertIn("Ana Perez", res_text)
        self.assertIn("/send/2222?id=2", res_text)
        self.assertIn("Lucas Perez", res_text)
        self.assertNotIn("Carlos Gomez", res_text)

        # Verify icons per guest line and no extra words
        lines = res_text.splitlines()
        juan_line = next(l for l in lines if "Juan Pérez" in l)
        ana_line = next(l for l in lines if "Ana Perez" in l)
        lucas_line = next(l for l in lines if "Lucas Perez" in l)

        self.assertIn("🟢", juan_line)
        self.assertIn("🎫", juan_line)
        self.assertIn("💳", juan_line)
        self.assertIn("🍽️", juan_line)
        self.assertIn("🌾", juan_line)
        self.assertIn("👀", juan_line)
        self.assertNotIn("Asiste", juan_line)
        self.assertNotIn("Sin gluten", juan_line)

        self.assertIn("🔴", ana_line)
        self.assertIn("💌", ana_line)
        self.assertNotIn("💳", ana_line)
        self.assertIn("🥬", ana_line)
        self.assertIn("👀", ana_line)  # group fam_perez is opened

        self.assertIn("⏳", lucas_line)
        self.assertIn("🎫", lucas_line)
        self.assertNotIn("💳", lucas_line)
        self.assertIn("🌱", lucas_line)
        self.assertIn("👀", lucas_line)

        # 4. Searching a term that only exists in dequien ("Amigos") should NOT match
        mock_send.reset_mock()
        telegram_bot._handle_update(
            {"message": {"chat": {"id": 88888}, "from": {"first_name": "Alfredo"}, "text": "/buscar Amigos"}},
            table=mock_table,
        )
        self.assertIn("No se encontraron invitados", mock_send.call_args[0][1])

    @patch("telegram_bot.send_message")
    def test_telegram_log_file(self, mock_send):
        telegram_bot.add_subscriber(88888, {"first_name": "Alfredo"})
        telegram_bot._handle_update(
            {"message": {"chat": {"id": 88888}, "from": {"first_name": "Alfredo"}, "text": "hola"}},
            table=MagicMock(get_all=MagicMock(return_value=[])),
        )
        self.assertTrue(os.path.exists(self.log_path))
        with open(self.log_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("[TELEGRAM] [SUBSCRIBER:ADD] chat_id=88888", content)
        self.assertIn("[TELEGRAM] [MSG] chat_id=88888", content)

    @patch("telegram_bot.send_message")
    def test_pagos_menu_upload_and_confirm_per_person(self, mock_send):
        telegram_bot.add_subscriber(88888)
        records = [
            # Card 1: paid without comprobante
            {"id": "p1", "invitacion_id": "fam_pagada", "nombre": "Carlos", "apellido": "Lopez", "nivel": "Reserva", "montotarjeta": "50000", "pagado": "si", "comprobante": ""},
            # Card 2: with comprobante, 1 paid + 1 unpaid
            {"id": "p2", "invitacion_id": "fam_comp", "nombre": "Juan", "apellido": "Perez", "nivel": "Reserva", "montotarjeta": "50000", "pagado": "si", "comprobante": "https://test/comp1.pdf"},
            {"id": "p3", "invitacion_id": "fam_comp", "nombre": "Ana", "apellido": "Perez", "nivel": "Reserva", "montotarjeta": "45000", "pagado": "", "comprobante": "https://test/comp1.pdf"},
        ]

        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        def fake_update(gid, payload):
            for r in records:
                if r["id"] == gid:
                    r.update(payload)

        mock_table.update_record.side_effect = fake_update

        # 1. /pagos summary (only Comprobantes por confirmar and Buscar)
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/pagos"}}, table=mock_table)
        menu_text = mock_send.call_args[0][1]
        menu_markup = mock_send.call_args[1].get("reply_markup") or {}
        menu_cbs = [b["callback_data"] for row in menu_markup.get("inline_keyboard", []) for b in row]
        self.assertIn("Comprobantes por confirmar: <b>1</b>", menu_text)
        self.assertIn("pagos:por_confirmar", menu_cbs)
        self.assertIn("pagos:buscar", menu_cbs)
        self.assertNotIn("pagos:sin_comp", menu_cbs)

        # 2. Tap pagos_up:fam_pagada -> prompts for photo/PDF, then send photo
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_p2", "data": "pagos_up:fam_pagada", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
        self.assertEqual(telegram_bot._user_states.get("88888"), "awaiting_comprobante:fam_pagada")

        mock_resp = MagicMock()
        mock_resp.read.return_value = b"fake-jpeg-bytes"
        mock_resp.__enter__.return_value = mock_resp
        with patch("telegram_bot.call_telegram_api", return_value={"ok": True, "result": {"file_path": "photos/file_1.jpg"}}), \
             patch("urllib.request.urlopen", return_value=mock_resp), \
             patch("telegram_bot.notify_comprobante_uploaded") as mock_notify_comp, \
             patch.dict(os.environ, {"COMPROBANTES_DIR": self.temp_dir.name}):
            telegram_bot._handle_update({
                "message": {"chat": {"id": 88888}, "photo": [{"file_id": "small"}, {"file_id": "large_id"}]}
            }, table=mock_table)

        self.assertTrue(records[0]["comprobante"].endswith(".jpg"))
        self.assertEqual(telegram_bot._user_states.get("88888"), "awaiting_comp_monto:fam_pagada:0")
        self.assertEqual(mock_notify_comp.call_count, 1)
        self.assertEqual(mock_notify_comp.call_args[1]["exclude_chat_id"], 88888)
        telegram_bot._user_states.pop("88888", None)

        # 4. List with comprobante awaiting confirmation -> shows both fam_comp (unpaid Ana) and fam_pagada (unconfirmed monto)
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_p3", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
        self.assertEqual(len(mock_send.call_args_list), 2)
        conf_text = mock_send.call_args_list[0][0][1]
        conf_markup = mock_send.call_args_list[0][1].get("reply_markup") or {}
        pagada_text = mock_send.call_args_list[1][0][1]
        self.assertIn("Monto sin confirmar", pagada_text)
        conf_buttons = [b for row in conf_markup.get("inline_keyboard", []) for b in row]
        self.assertIn("Ana Perez", conf_text)
        self.assertIn("$45.000", conf_text)
        self.assertIn("Sin pagar", conf_text)
        self.assertIn("💰 Pagado", conf_text)
        self.assertIn("https://test/comp1.pdf", conf_text)
        self.assertTrue(any(
            b["callback_data"] == "pagos_ok_p:p3"
            and "Confirmar pago:" in b["text"]
            and "✅" not in b["text"]
            and "$45.000" in b["text"]
            for b in conf_buttons
        ))
        self.assertFalse(any(b["callback_data"] == "pagos_ok_p:p2" for b in conf_buttons))

        # 5. Confirm payment for Ana Perez (p3)
        mock_send.reset_mock()
        with patch("telegram_bot.call_telegram_api"):
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_p4", "data": "pagos_ok_p:p3", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
        self.assertEqual(records[2]["pagado"], "45000")
        self.assertIn("Ana Perez", mock_send.call_args[0][1])
        self.assertIn("$45.000", mock_send.call_args[0][1])

    def test_ver_comprobante_image_and_pdf_conversion(self):
        import os
        import tempfile
        import types

        with tempfile.TemporaryDirectory() as tmp_comp_dir:
            jpg_path = os.path.join(tmp_comp_dir, "foto_comp.jpg")
            pdf_path = os.path.join(tmp_comp_dir, "recibo.pdf")
            with open(jpg_path, "wb") as f:
                f.write(b"\xff\xd8\xff\xe0FAKE_JPG")
            with open(pdf_path, "wb") as f:
                f.write(b"%PDF-1.4\nFAKE_PDF")

            records = [
                {
                    "id": "p1",
                    "invitacion": "familia_lopez",
                    "nombre": "Juan",
                    "apellido": "Lopez",
                    "asiste": "si",
                    "pagado": "no",
                    "montotarjeta": "45000",
                    "comprobante": "https://test/comprobantes/foto_comp.jpg\nhttps://test/comprobantes/recibo.pdf",
                },
            ]
            mock_table = MagicMock()
            mock_table.get_all.return_value = records

            with patch.dict(os.environ, {"COMPROBANTES_DIR": tmp_comp_dir}), \
                 patch("telegram_bot.is_subscribed", return_value=True):
                # (a) Image (.jpg) sends directly via send_photo_bytes
                with patch("telegram_bot.call_telegram_api"), \
                     patch("telegram_bot.send_photo_bytes", return_value=True) as mock_photo, \
                     patch("telegram_bot.send_document_bytes", return_value=True) as mock_doc:
                    telegram_bot._handle_update({
                        "callback_query": {
                            "id": "cq_v1",
                            "data": "pagos_ver:familia_lopez:0",
                            "message": {"chat": {"id": 88888}},
                        }
                    }, table=mock_table)
                    mock_photo.assert_called_once()
                    self.assertEqual(mock_photo.call_args[0][1], b"\xff\xd8\xff\xe0FAKE_JPG")
                    self.assertIn("1/2", mock_photo.call_args[1]["caption"])
                    mock_doc.assert_not_called()

                # (b) PDF converts via PyMuPDF (fitz) to PNG and sends via send_photo_bytes
                fake_pix = MagicMock()
                fake_pix.tobytes.return_value = b"\x89PNG\r\n\x1a\nFAKE_PNG"
                fake_page = MagicMock()
                fake_page.get_pixmap.return_value = fake_pix
                fake_doc = MagicMock()
                fake_doc.__len__.return_value = 1
                fake_doc.__getitem__.return_value = fake_page
                fake_fitz = types.SimpleNamespace(open=MagicMock(return_value=fake_doc))

                with patch.dict("sys.modules", {"fitz": fake_fitz}), \
                     patch("telegram_bot.call_telegram_api"), \
                     patch("telegram_bot.send_photo_bytes", return_value=True) as mock_photo, \
                     patch("telegram_bot.send_document_bytes", return_value=True) as mock_doc:
                    telegram_bot._handle_update({
                        "callback_query": {
                            "id": "cq_v2",
                            "data": "pagos_ver:familia_lopez:1",
                            "message": {"chat": {"id": 88888}},
                        }
                    }, table=mock_table)
                    mock_photo.assert_called_once()
                    self.assertEqual(mock_photo.call_args[0][1], b"\x89PNG\r\n\x1a\nFAKE_PNG")
                    self.assertTrue(mock_photo.call_args[1]["filename"].endswith(".png"))
                    self.assertIn("2/2", mock_photo.call_args[1]["caption"])
                    mock_doc.assert_not_called()

                # (c) Fallback to send_document_bytes when fitz is unavailable or fails
                with patch("telegram_bot._render_pdf_to_png_pages", return_value=[]), \
                     patch("telegram_bot.call_telegram_api"), \
                     patch("telegram_bot.send_photo_bytes", return_value=True) as mock_photo, \
                     patch("telegram_bot.send_document_bytes", return_value=True) as mock_doc:
                    telegram_bot._handle_update({
                        "callback_query": {
                            "id": "cq_v3",
                            "data": "pagos_ver:familia_lopez:-1",
                            "message": {"chat": {"id": 88888}},
                        }
                    }, table=mock_table)
                    mock_photo.assert_not_called()
                    mock_doc.assert_called_once()
                    self.assertEqual(mock_doc.call_args[0][1], b"%PDF-1.4\nFAKE_PDF")
                    self.assertEqual(mock_doc.call_args[1]["filename"], "recibo.pdf")

    def test_pagos_search_and_lista(self):
        records = [
            {
                "id": "g1",
                "invitacion": "familia_rodriguez",
                "nombre": "María",
                "apellido": "Rodríguez",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "no",
                "montotarjeta": "45000",
                "comprobante": "",
            },
            {
                "id": "g2",
                "invitacion": "familia_rodriguez",
                "nombre": "Carlos",
                "apellido": "Rodríguez",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "si",
                "montotarjeta": "45000",
                "comprobante": "https://test/comp.jpg",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        def fake_update(rec_id, fields):
            for r in records:
                if r["id"] == rec_id:
                    r.update(fields)
            return True

        mock_table.update_record.side_effect = fake_update

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Click "Buscar para marcar pago"
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_s1", "data": "pagos:buscar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertIn("Buscar para gestionar pago", mock_send.call_args[0][1])

            # 2. Send search text (accent-insensitive)
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "message": {"chat": {"id": 88888}, "from": {"first_name": "Admin"}, "text": "rodriguez"}
            }, table=mock_table)
            res_text = mock_send.call_args[0][1]
            res_markup = mock_send.call_args[1].get("reply_markup") or {}
            res_buttons = [b for row in res_markup.get("inline_keyboard", []) for b in row]
            self.assertIn("Familia Rodriguez", res_text)
            self.assertFalse(any(b["callback_data"].startswith("pagos_ok_p:") for b in res_buttons))
            self.assertFalse(any(b["callback_data"].startswith("pagos_ok_g:") for b in res_buttons))
            self.assertTrue(any(b["callback_data"] == "pagos_unok_p:g2" for b in res_buttons))
            self.assertTrue(any(b["callback_data"].startswith("pagos_up:") for b in res_buttons))

            # 3. Unconfirm g2
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_s3", "data": "pagos_unok_p:g2", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[1]["pagado"], "")
            self.assertIn("desmarcado", mock_send.call_args[0][1])

    def test_comprobante_monto_confirmation_in_sheets(self):
        records = [
            {
                "id": "m1",
                "invitacion": "gaby_luna",
                "nombre": "Diana",
                "apellido": "Kessler",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "no",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/comp1.pdf\nhttps://test/comprobantes/comp2.jpg",
                "montocomprobante": "",
            },
            {
                "id": "m2",
                "invitacion": "gaby_luna",
                "nombre": "Gaby",
                "apellido": "Luna",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "no",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/comp1.pdf\nhttps://test/comprobantes/comp2.jpg",
                "montocomprobante": "",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        def fake_update(rec_id, fields):
            for r in records:
                if r["id"] == rec_id:
                    r.update(fields)
            return True

        mock_table.update_record.side_effect = fake_update

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Confirm monto for comp2 (index 1) first via quick-select button
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_cm1", "data": "pagos_comp_m:gaby_luna:1", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            prompt_markup = mock_send.call_args[1].get("reply_markup") or {}
            prompt_buttons = [b for row in prompt_markup.get("inline_keyboard", []) for b in row]
            self.assertTrue(any(b["callback_data"] == "pagos_comp_set:gaby_luna:1:105000" for b in prompt_buttons))
            self.assertTrue(any(b["callback_data"] == "pagos_comp_set:gaby_luna:1:210000" for b in prompt_buttons))

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_cm2", "data": "pagos_comp_set:gaby_luna:1:105000", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[0]["montocomprobante"], "comp2.jpg: 105000")
            self.assertEqual(records[1]["montocomprobante"], "comp2.jpg: 105000")

            # 2. Confirm monto for comp1 (index 0) via manual text input
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_cm3", "data": "pagos_comp_m:gaby_luna:0", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            telegram_bot._handle_update({
                "message": {"chat": {"id": 88888}, "from": {"first_name": "Admin"}, "text": "$ 50.000"}
            }, table=mock_table)
            self.assertEqual(records[0]["montocomprobante"], "comp1.pdf: 50000\ncomp2.jpg: 105000")

            # 3. Verify por_confirmar displays both amounts and total confirmed
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_cm4", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            text = mock_send.call_args[0][1]
            self.assertIn("💰 $50.000", text)
            self.assertIn("💰 $105.000", text)
            self.assertIn("$155.000", text)

    def test_partial_payments_distributed_from_comprobantes_in_order(self):
        records = [
            {
                "id": "d1",
                "invitacion": "gaby_luna",
                "nombre": "Diana",
                "apellido": "Kessler",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 150000",
            },
            {
                "id": "d2",
                "invitacion": "gaby_luna",
                "nombre": "Gaby",
                "apellido": "Luna",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 150000",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        def fake_update(rec_id, fields):
            for r in records:
                if r["id"] == rec_id:
                    r.update(fields)
            return True

        mock_table.update_record.side_effect = fake_update

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Confirm Diana first -> receives full 105000, leaving 45000 available & showing assign button for Gaby
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_pp1", "data": "pagos_ok_p:d1", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[0]["pagado"], "105000")
            msg1 = mock_send.call_args[0][1]
            btns1 = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertIn("Disponible: <b>$45.000</b>", msg1)
            self.assertTrue(any(
                b["callback_data"] == "pagos_ok_p:d2" and "Pago parcial:" in b["text"] and "+$45.000" in b["text"]
                for b in btns1
            ))

            # 2. Confirm Gaby second -> receives remaining 45000 (partial)
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_pp2", "data": "pagos_ok_p:d2", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[1]["pagado"], "45000")
            self.assertIn("Pago parcial", mock_send.call_args[0][1])

            # 3. Attempting to confirm Gaby again when available == 0 warns user
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_pp3", "data": "pagos_ok_p:d2", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[1]["pagado"], "45000")
            self.assertIn("Ya se asignó todo el saldo", mock_send.call_args[0][1])

            # 4. Add second receipt of 60000 -> Gaby shows "faltan $60.000", confirming completes 105000
            for r in records:
                r["comprobante"] = "https://test/comprobantes/c1.pdf\nhttps://test/comprobantes/c2.jpg"
                r["montocomprobante"] = "c1.pdf: 150000\nc2.jpg: 60000"

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_pp4", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            card_text = mock_send.call_args[0][1]
            card_buttons = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertIn("Parcial ($45.000 / faltan $60.000)", card_text)
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:d2" and "faltan $60.000" in b["text"] for b in card_buttons))

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_pp5", "data": "pagos_ok_p:d2", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[1]["pagado"], "105000")
            self.assertIn("Pago confirmado", mock_send.call_args[0][1])

    def test_auto_distribute_when_comprobantes_cover_total(self):
        records = [
            {
                "id": "a1",
                "invitacion": "gaby_luna",
                "nombre": "Diana",
                "apellido": "Kessler",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "",
            },
            {
                "id": "a2",
                "invitacion": "gaby_luna",
                "nombre": "Gaby",
                "apellido": "Luna",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        def fake_update(rec_id, fields):
            for r in records:
                if r["id"] == rec_id:
                    r.update(fields)
            return True

        mock_table.update_record.side_effect = fake_update

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Partial amount (150000 < 210000) -> does NOT auto-distribute, immediately shows assign buttons
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_ad1", "data": "pagos_comp_set:gaby_luna:0:150000", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[0]["pagado"], "")
            self.assertEqual(records[1]["pagado"], "")
            partial_msg = mock_send.call_args[0][1]
            partial_btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertNotIn("automáticamente", partial_msg)
            self.assertIn("Disponible: <b>$150.000</b>", partial_msg)
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:a1" for b in partial_btns))
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:a2" for b in partial_btns))

            # 2. Full amount (210000 == 210000) -> auto-distributes 105000 to each and clears por_confirmar
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_ad2", "data": "pagos_comp_set:gaby_luna:0:210000", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertEqual(records[0]["pagado"], "105000")
            self.assertEqual(records[1]["pagado"], "105000")
            self.assertIn("Diana Kessler, Gaby Luna", mock_send.call_args[0][1])

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_ad3", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertIn("No hay comprobantes pendientes", mock_send.call_args[0][1])

    def test_por_confirmar_excludes_fully_allocated_comprobantes(self):
        records = [
            {
                "id": "f1",
                "invitacion": "gaby_luna",
                "nombre": "Diana",
                "apellido": "Kessler",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 105000",
            },
            {
                "id": "f2",
                "invitacion": "gaby_luna",
                "nombre": "Gaby",
                "apellido": "Luna",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "105000",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 105000",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_fa1", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            self.assertIn("No hay comprobantes pendientes", mock_send.call_args[0][1])

    def test_confirm_buttons_hide_confirmar_todos_and_indicate_partial(self):
        records = [
            {
                "id": "b1",
                "invitacion": "gaby_luna",
                "nombre": "Diana",
                "apellido": "Kessler",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 105000",
            },
            {
                "id": "b2",
                "invitacion": "gaby_luna",
                "nombre": "Gaby",
                "apellido": "Luna",
                "confirmacion": "si",
                "nivel": "reserva",
                "pagado": "",
                "montotarjeta": "105000",
                "comprobante": "https://test/comprobantes/c1.pdf",
                "montocomprobante": "c1.pdf: 105000",
            },
        ]
        mock_table = MagicMock()
        mock_table.get_all.return_value = records

        with patch("telegram_bot.is_subscribed", return_value=True), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Available 105000 < total unpaid 210000 -> Confirmar todos NOT shown, individual shows full 105000
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_b1", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            btns1 = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertFalse(any(b["callback_data"].startswith("pagos_ok_g:") for b in btns1))
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:b1" and "Confirmar pago:" in b["text"] for b in btns1))

            # 2. Available 45000 < individual 105000 -> button indicates "Pago parcial" (+$45.000)
            for r in records:
                r["montocomprobante"] = "c1.pdf: 45000"
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_b2", "data": "pagos:por_confirmar", "message": {"chat": {"id": 88888}}}
            }, table=mock_table)
            btns2 = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertFalse(any(b["callback_data"].startswith("pagos_ok_g:") for b in btns2))
            self.assertTrue(any(
                b["callback_data"] == "pagos_ok_p:b1" and "Pago parcial:" in b["text"] and "+$45.000" in b["text"]
                for b in btns2
            ))

    def test_edit_comprobante_monto_falta_resets_and_sobra_keeps_assignments(self):
        # Case 1 (Falta): $210.000 already assigned -> edited down to $150.000 -> reset & re-prompt
        records_falta = [
            {
                "id": "f1", "invitacion": "inv_falta", "nombre": "Ana", "apellido": "Perez",
                "asistencia": "Sí", "montotarjeta": "105000", "pagado": "105000",
                "comprobante": "https://cdn/comp1.jpg", "montocomprobante": "comp1.jpg=210000",
            },
            {
                "id": "f2", "invitacion": "inv_falta", "nombre": "Luis", "apellido": "Perez",
                "asistencia": "Sí", "montotarjeta": "105000", "pagado": "105000",
                "comprobante": "https://cdn/comp1.jpg", "montocomprobante": "comp1.jpg=210000",
            },
        ]
        tbl_falta = MagicMock()
        tbl_falta.get_all.return_value = records_falta

        def fake_update_falta(rec_id, fields):
            for r in records_falta:
                if r["id"] == rec_id:
                    r.update(fields)

        tbl_falta.update_record.side_effect = fake_update_falta

        with patch("telegram_bot.send_message") as mock_send:
            telegram_bot._apply_comprobante_monto(12345, "inv_falta", "0", "150000", tbl_falta)
            self.assertEqual(records_falta[0]["pagado"], "")
            self.assertEqual(records_falta[1]["pagado"], "")
            msg = mock_send.call_args[0][1]
            self.assertIn("Se reiniciaron las asignaciones previas", msg)
            self.assertIn("Disponible: <b>$150.000</b>", msg)
            btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:f1" for b in btns))
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:f2" for b in btns))

        # Case 2 (Sobra): $105.000 already assigned to f1 -> edited up to $150.000 -> keep f1, prompt for $45.000
        records_sobra = [
            {
                "id": "s1", "invitacion": "inv_sobra", "nombre": "Gaby", "apellido": "Luna",
                "asistencia": "Sí", "montotarjeta": "105000", "pagado": "105000",
                "comprobante": "https://cdn/comp2.jpg", "montocomprobante": "comp2.jpg=105000",
            },
            {
                "id": "s2", "invitacion": "inv_sobra", "nombre": "Diana", "apellido": "Kessler",
                "asistencia": "Sí", "montotarjeta": "105000", "pagado": "",
                "comprobante": "https://cdn/comp2.jpg", "montocomprobante": "comp2.jpg=105000",
            },
        ]
        tbl_sobra = MagicMock()
        tbl_sobra.get_all.return_value = records_sobra

        def fake_update_sobra(rec_id, fields):
            for r in records_sobra:
                if r["id"] == rec_id:
                    r.update(fields)

        tbl_sobra.update_record.side_effect = fake_update_sobra

        with patch("telegram_bot.send_message") as mock_send:
            telegram_bot._apply_comprobante_monto(12345, "inv_sobra", "0", "150000", tbl_sobra)
            self.assertEqual(records_sobra[0]["pagado"], "105000")
            self.assertEqual(records_sobra[1]["pagado"], "")
            msg = mock_send.call_args[0][1]
            self.assertNotIn("Se reiniciaron", msg)
            self.assertIn("Disponible: <b>$45.000</b>", msg)
            btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertTrue(any(
                b["callback_data"] == "pagos_ok_p:s2" and "Pago parcial:" in b["text"] and "+$45.000" in b["text"]
                for b in btns
            ))

    def test_pagos_menu_shows_total_pagado(self):
        records = [
            {"id": "1", "invitacion": "inv_a", "tipo": "Cena", "montotarjeta": "105000", "pagado": "105000", "comprobante": ""},
            {"id": "2", "invitacion": "inv_b", "tipo": "Baile", "montotarjeta": "105000", "pagado": "45000", "comprobante": ""},
            {"id": "3", "invitacion": "inv_c", "tipo": "Cena", "montotarjeta": "105000", "pagado": "", "comprobante": "https://cdn/c1.jpg"},
        ]
        tbl = MagicMock()
        tbl.get_all.return_value = records

        with patch("telegram_bot.send_message") as mock_send:
            telegram_bot._handle_pagos_menu(12345, tbl)
            msg = mock_send.call_args[0][1]
            self.assertIn("Comprobantes por confirmar: <b>1</b> tarjetas", msg)
            self.assertIn("Total pagado: <b>$150.000</b> (2 tarjetas · 1 invitados)", msg)
            self.assertIn("🍽️ Cena: <b>$105.000</b> (1 tarjetas · 1 invitados)", msg)
            self.assertIn("🎉 Baile: <b>$45.000</b> (1 tarjetas · 0 invitados)", msg)

    def test_pagos_menu_conf_cross_filters(self):
        telegram_bot.add_subscriber(88888)
        records = [
            # Paid, not confirmed -> pago_sin_conf
            {"id": "1", "invitacion": "inv_psc", "nombre": "Ana", "apellido": "Perez", "confirmacion": "", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "105000", "comprobante": ""},
            # Confirmed, not paid -> conf_sin_pago
            {"id": "2", "invitacion": "inv_csp", "nombre": "Luis", "apellido": "Gomez", "confirmacion": "si", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "", "comprobante": ""},
            # Confirmed AND paid -> neither
            {"id": "3", "invitacion": "inv_ok", "nombre": "Sol", "apellido": "Diaz", "confirmacion": "si", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "105000", "comprobante": ""},
        ]
        tbl = MagicMock()
        tbl.get_all.return_value = records

        with patch("telegram_bot.call_telegram_api"), patch("telegram_bot.send_message") as mock_send:
            telegram_bot._handle_pagos_menu(88888, tbl)
            btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertTrue(any(b["callback_data"] == "pagos:pago_sin_conf" and "(1)" in b["text"] for b in btns))
            self.assertTrue(any(b["callback_data"] == "pagos:conf_sin_pago" and "(1)" in b["text"] for b in btns))

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_m1", "data": "pagos:pago_sin_conf", "message": {"chat": {"id": 88888}}}
            }, table=tbl)
            self.assertEqual(mock_send.call_count, 1)
            self.assertIn("Inv Psc", mock_send.call_args[0][1])
            self.assertIn("Ana Perez", mock_send.call_args[0][1])

            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_m2", "data": "pagos:conf_sin_pago", "message": {"chat": {"id": 88888}}}
            }, table=tbl)
            self.assertEqual(mock_send.call_count, 1)
            self.assertIn("Inv Csp", mock_send.call_args[0][1])
            self.assertIn("Luis Gomez", mock_send.call_args[0][1])

    @patch("telegram_bot.broadcast_message")
    def test_notify_invitation_opened_top1_celebrations(self, mock_broadcast):
        tbl = MagicMock()
        tbl.get_all.return_value = [
            {"invitacion": "marcos_y_mariangeles", "abierto": "17"},
            {"invitacion": "familia_gomez", "abierto": "16"},
        ]
        guests = [{"nombre": "Juan", "apellido": "Gomez", "confirmacion": "si", "nivel": "Reserva", "pa": "general"}]

        # 1. Not #1 (16 < 17)
        telegram_bot._last_opened.clear()
        telegram_bot.notify_invitation_opened("familia_gomez", guests, open_count=16, table=tbl)
        msg_not_top = mock_broadcast.call_args[0][0]
        self.assertNotIn("VISITAS", msg_not_top)
        self.assertNotIn("Sigue #1", msg_not_top)

        # 2. Tie for #1 (17 == 17)
        telegram_bot._last_opened.clear()
        telegram_bot.notify_invitation_opened("familia_gomez", guests, open_count=17, table=tbl)
        msg_tie = mock_broadcast.call_args[0][0]
        self.assertIn("EMPATE EN EL #1 DE VISITAS", msg_tie)
        self.assertIn("Alcanzó a <b>Marcos Y Mariangeles</b> (17 visitas)", msg_tie)

        # 3. Just passed to #1 (18 > 17, prev 17 <= 17)
        telegram_bot._last_opened.clear()
        telegram_bot.notify_invitation_opened("familia_gomez", guests, open_count=18, table=tbl)
        msg_new = mock_broadcast.call_args[0][0]
        self.assertIn("¡NUEVO #1 EN VISITAS!", msg_new)
        self.assertIn("Superó a <b>Marcos Y Mariangeles</b> (17 visitas)", msg_new)

        # 4. Still #1 (19 > 17, prev 18 > 17) + dequien + Top 10 rank
        telegram_bot._last_opened.clear()
        guests_dq = [{"nombre": "Juan", "apellido": "Gomez", "dequien": "Celia", "confirmacion": "si", "nivel": "Reserva", "pa": "general"}]
        telegram_bot.notify_invitation_opened("familia_gomez", guests_dq, open_count=19, table=tbl)
        msg_still = mock_broadcast.call_args[0][0]
        self.assertIn("¡Sigue #1 en visitas!", msg_still)
        self.assertIn("2.º: <b>Marcos Y Mariangeles</b> · 17", msg_still)
        self.assertIn("📁 <b>De quién:</b> Celia", msg_still)
        self.assertIn("🏆 <b>Puesto #1</b>", msg_still)

        # 5. Outside Top 10 (10 other invitations with higher counts -> rank #11 -> no 🏆 Puesto)
        tbl_many = MagicMock()
        tbl_many.get_all.return_value = [{"invitacion": f"inv_{i}", "abierto": str(20 - i)} for i in range(10)]
        telegram_bot._last_opened.clear()
        telegram_bot.notify_invitation_opened("familia_gomez", guests_dq, open_count=5, table=tbl_many)
        msg_rank11 = mock_broadcast.call_args[0][0]
        self.assertIn("📁 <b>De quién:</b> Celia", msg_rank11)
        self.assertNotIn("🏆 <b>Puesto", msg_rank11)

    def test_recordatorios_wizard_segments_slide_and_custom_msg(self):
        telegram_bot.add_subscriber(88888)
        records = [
            # no_abrio: enviado=si, abierto='', conf='' -> also sin_confirmar
            {"id": "r1", "invitacion": "inv_1", "nombre": "Ana", "apellido": "Perez", "telefono": "5491111111111", "dequien": "Celia", "enviado": "si", "abierto": "", "confirmacion": "", "url": "https://boda.test/inv_1_abc123", "recordatorios": ""},
            # already sent sin_confirmar -> excluded from sin_confirmar
            {"id": "r2", "invitacion": "inv_2", "nombre": "Luis", "apellido": "Gomez", "telefono": "5492222222222", "dequien": "Celia", "enviado": "si", "abierto": "2", "confirmacion": "", "url": "https://boda.test/inv_2_def456", "recordatorios": "sin_confirmar"},
            # fecha + pago
            {"id": "r3", "invitacion": "inv_3", "nombre": "Sol", "apellido": "Diaz", "telefono": "5493333333333", "dequien": "Alfredo", "enviado": "si", "abierto": "1", "confirmacion": "si", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "", "url": "https://boda.test/inv_3_ghi789", "recordatorios": ""},
        ]
        tbl = MagicMock()
        tbl.get_all.return_value = records
        rec_file = os.path.join(self.temp_dir.name, "recordatorios.json")

        with patch.dict(os.environ, {"RECORDATORIOS_FILE": rec_file}), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. /recordatorios menu
            telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/recordatorios"}}, table=tbl)
            btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertTrue(any(b["callback_data"] == "rec_seg:no_abrio" and "(1)" in b["text"] for b in btns))
            self.assertTrue(any(b["callback_data"] == "rec_seg:sin_confirmar" and "(1)" in b["text"] for b in btns))
            self.assertTrue(any(b["callback_data"] == "rec_seg:fecha" and "(1)" in b["text"] for b in btns))
            self.assertTrue(any(b["callback_data"] == "rec_seg:pago" and "(1)" in b["text"] for b in btns))

            # 2. Pick sin_confirmar -> dequien -> Celia -> slide rsvp -> edit custom message -> preview -> generate
            telegram_bot._handle_update({"callback_query": {"id": "c1", "data": "rec_seg:sin_confirmar", "message": {"chat": {"id": 88888}}}}, table=tbl)
            telegram_bot._handle_update({"callback_query": {"id": "c2", "data": "rec_dq:Celia", "message": {"chat": {"id": 88888}}}}, table=tbl)
            telegram_bot._handle_update({"callback_query": {"id": "c3", "data": "rec_sl:rsvp", "message": {"chat": {"id": 88888}}}}, table=tbl)
            telegram_bot._handle_update({"callback_query": {"id": "c4", "data": "rec_edit", "message": {"chat": {"id": 88888}}}}, table=tbl)
            self.assertEqual(telegram_bot._user_states.get("88888"), "awaiting_rec_msg")

            mock_send.reset_mock()
            telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "Hola {nombre}, confirmá en {link}"}}, table=tbl)
            preview_msg = mock_send.call_args[0][1]
            self.assertIn("Hola Ana, confirmá en https://boda.test/inv_1_abc123#rsvp", preview_msg)

            mock_send.reset_mock()
            telegram_bot._handle_update({"callback_query": {"id": "c5", "data": "rec_go_custom", "message": {"chat": {"id": 88888}}}}, table=tbl)
            links_msg = mock_send.call_args[0][1]
            self.assertIn("/r/sin_confirmar/r1", links_msg)
            self.assertIn("Ana Perez", links_msg)
            saved = telegram_bot._load_recordatorios()
            self.assertEqual(saved["sin_confirmar"]["slide"], "rsvp")
            self.assertEqual(saved["sin_confirmar"]["message"], "Hola {nombre}, confirmá en {link}")

    @patch("telegram_bot.send_message")
    def test_status_includes_stats2_url_with_valid_token(self, mock_send):
        import re
        from sheets import verify_stats2_token
        telegram_bot.add_subscriber(88888)
        tbl = MagicMock()
        tbl.get_all.return_value = [
            {"id": "1", "invitacion": "inv_1", "confirmacion": "si", "dequien": "Celia"}
        ]
        telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/status"}}, table=tbl)
        msg = mock_send.call_args[0][1]
        self.assertIn("/panel/stats2?token=", msg)
        m = re.search(r"/panel/stats2\?token=([0-9]+_[0-9a-f]+)", msg)
        self.assertIsNotNone(m)
        self.assertTrue(verify_stats2_token(m.group(1)))

    def test_spotify_link_tracker_and_6d_alert(self):
        tracker_file = os.path.join(self.temp_dir.name, "spotify_tracker.json")
        url1 = "https://open.spotify.com/playlist/0S28jG69MfcOOa4MkUryo0?si=abc&pt=token111&pi=xyz"
        url2 = "https://open.spotify.com/playlist/0S28jG69MfcOOa4MkUryo0?si=def&pt=token222&pi=uvw"

        with patch.dict(os.environ, {"SPOTIFY_TRACKER_FILE": tracker_file}), \
             patch("telegram_bot.broadcast_message") as mock_bcast:
            t0 = 1700000000.0
            # First save records timestamp
            self.assertTrue(telegram_bot.track_spotify_link(url1, saved_at=t0))
            # Re-saving same pt does NOT reset timestamp
            self.assertFalse(telegram_bot.track_spotify_link(url1, saved_at=t0 + 1000))
            self.assertEqual(telegram_bot._load_spotify_tracker()["saved_at"], t0)

            # At 5 days: no alert
            self.assertFalse(telegram_bot.check_spotify_link_expiry(now=t0 + 5 * 86400))
            mock_bcast.assert_not_called()

            # At 6 days: sends alert once
            self.assertTrue(telegram_bot.check_spotify_link_expiry(now=t0 + 6 * 86400))
            self.assertEqual(mock_bcast.call_count, 1)
            self.assertIn("vence mañana", mock_bcast.call_args[0][0])

            # Subsequent check does NOT re-send
            self.assertFalse(telegram_bot.check_spotify_link_expiry(now=t0 + 6.5 * 86400))
            self.assertEqual(mock_bcast.call_count, 1)

            # New pt= resets timer and notified_6d
            self.assertTrue(telegram_bot.track_spotify_link(url2, saved_at=t0 + 7 * 86400))
            data2 = telegram_bot._load_spotify_tracker()
            self.assertEqual(data2["pt"], "token222")
            self.assertFalse(data2["notified_6d"])

            # /status shows Spotify expiry date
            telegram_bot.add_subscriber(88888)
            tbl = MagicMock()
            tbl.get_all.return_value = [{"id": "1", "invitacion": "inv_1", "confirmacion": "si"}]
            with patch("telegram_bot.send_message") as mock_send, \
                 patch("time.time", return_value=t0 + 8 * 86400):
                telegram_bot._handle_update({"message": {"chat": {"id": 88888}, "text": "/status"}}, table=tbl)
                status_msg = mock_send.call_args[0][1]
                self.assertIn("Link Spotify:", status_msg)
                self.assertIn("en 6 días", status_msg)

    def test_delete_comprobante_consistently(self):
        telegram_bot.add_subscriber(88888)
        f1 = os.path.join(self.temp_dir.name, "comp_keep.jpg")
        f2 = os.path.join(self.temp_dir.name, "comp_extra.jpg")
        with open(f1, "wb") as fp:
            fp.write(b"img1")
        with open(f2, "wb") as fp:
            fp.write(b"img2")

        records = [
            {
                "id": "d1", "invitacion": "fam_del", "nombre": "Ana", "apellido": "Perez",
                "asistencia": "Sí", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "105000",
                "comprobante": "https://cdn/comp_keep.jpg\nhttps://cdn/comp_extra.jpg",
                "montocomprobante": "comp_keep.jpg: 105000\ncomp_extra.jpg: 105000",
            },
            {
                "id": "d2", "invitacion": "fam_del", "nombre": "Luis", "apellido": "Perez",
                "asistencia": "Sí", "nivel": "Reserva", "montotarjeta": "105000", "pagado": "105000",
                "comprobante": "https://cdn/comp_keep.jpg\nhttps://cdn/comp_extra.jpg",
                "montocomprobante": "comp_keep.jpg: 105000\ncomp_extra.jpg: 105000",
            },
        ]
        tbl = MagicMock()
        tbl.get_all.return_value = records

        def fake_update(gid, fields):
            for r in records:
                if r["id"] == gid:
                    r.update(fields)

        tbl.update_record.side_effect = fake_update

        with patch.dict(os.environ, {"COMPROBANTES_DIR": self.temp_dir.name}), \
             patch("telegram_bot.call_telegram_api"), \
             patch("telegram_bot.send_message") as mock_send:
            # 1. Tap 🗑️ on index 1 -> asks confirmation
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_d1", "data": "pagos_comp_del:fam_del:1", "message": {"chat": {"id": 88888}}}
            }, table=tbl)
            self.assertIn("¿Seguro que querés eliminar el <b>Comprobante 2/2</b>", mock_send.call_args[0][1])

            # 2. Confirm deletion -> removes file, updates Sheets fields, resets pagado, prompts re-assignment
            mock_send.reset_mock()
            telegram_bot._handle_update({
                "callback_query": {"id": "cq_d2", "data": "pagos_comp_del_ok:fam_del:1", "message": {"chat": {"id": 88888}}}
            }, table=tbl)
            self.assertTrue(os.path.isfile(f1))
            self.assertFalse(os.path.isfile(f2))
            self.assertEqual(records[0]["comprobante"], "https://cdn/comp_keep.jpg")
            self.assertEqual(records[0]["montocomprobante"], "comp_keep.jpg: 105000")
            self.assertEqual(records[0]["pagado"], "")
            self.assertEqual(records[1]["pagado"], "")
            msg = mock_send.call_args[0][1]
            self.assertIn("Comprobante eliminado", msg)
            self.assertIn("Disponible: <b>$105.000</b>", msg)
            btns = [b for row in mock_send.call_args[1]["reply_markup"]["inline_keyboard"] for b in row]
            self.assertTrue(any(b["callback_data"] == "pagos_ok_p:d1" for b in btns))


if __name__ == "__main__":
    unittest.main()
