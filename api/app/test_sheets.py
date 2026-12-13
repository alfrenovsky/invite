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
import time
import unittest
from unittest.mock import MagicMock, patch
from sheets import (
    GoogleSheetsTable,
    FIELDNAMES,
    BASE_URL,
    slugify,
    compute_check_code,
    generate_invitation_url,
    parse_and_validate_token,
    clean_phone_number,
    generate_whatsapp_url,
    parse_currency_amount,
    get_group_target_type,
    DEFAULT_RESERVA_MONTO,
)


def get_panel_auth_headers(user="ari", password="gato"):
    import base64
    creds = f"{user}:{password}".encode("utf-8")
    return {"Authorization": f"Basic {base64.b64encode(creds).decode('ascii')}"}


class TestGoogleSheetsTable(unittest.TestCase):
    def setUp(self):
        # Isolate Telegram completely: never send real messages in tests
        import telegram_bot
        self.orig_tg_subscribers = telegram_bot.SUBSCRIBERS_FILE
        self.temp_subs_path = "/tmp/test_empty_subscribers.json"
        telegram_bot.SUBSCRIBERS_FILE = self.temp_subs_path
        telegram_bot._subscribers_cache = []

        self.tg_api_patcher = patch("telegram_bot.call_telegram_api", return_value={"ok": True, "result": {}})
        self.mock_tg_api = self.tg_api_patcher.start()

        self.tg_bcast_patcher = patch("telegram_bot.broadcast_message", return_value=None)
        self.mock_tg_bcast = self.tg_bcast_patcher.start()

        self.cache_path = "/tmp/test_cache_unittest.json"
        if os.path.exists(self.cache_path):
            os.remove(self.cache_path)

        self.patcher = patch("sheets.gspread.service_account")
        self.mock_sa = self.patcher.start()

        self.mock_gc = MagicMock()
        self.mock_sh = MagicMock()
        self.mock_ws = MagicMock()

        self.mock_sa.return_value = self.mock_gc
        self.mock_gc.open_by_key.return_value = self.mock_sh
        self.mock_sh.worksheet.return_value = self.mock_ws
        self.mock_ws.row_values.return_value = FIELDNAMES
        self.mock_ws.append_rows.return_value = {"updates": {"updatedRange": "Respuestas!A2:L2"}}

        self.table = GoogleSheetsTable(
            credentials_path="/dummy/path",
            sheet_id="dummy_sheet_id",
            cache_file_path=self.cache_path,
            ttl_read=600,
            ttl_write=120,
        )
        self.table._ws = self.mock_ws
        try:
            from app import table as app_table
            app_table.cache_file_path = self.cache_path
        except Exception:
            pass

    def tearDown(self):
        self.patcher.stop()
        self.tg_bcast_patcher.stop()
        self.tg_api_patcher.stop()
        if hasattr(self, "orig_tg_subscribers"):
            import telegram_bot
            telegram_bot.SUBSCRIBERS_FILE = self.orig_tg_subscribers
            telegram_bot._subscribers_cache = None
        if os.path.exists(self.cache_path):
            os.remove(self.cache_path)
        if os.path.exists(self.temp_subs_path):
            os.remove(self.temp_subs_path)

    def test_get_all_and_cache(self):
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si", "pa_general": "si", "url": "http://test/i/perez_123", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        
        # 1st read: fetches from remote
        result = self.table.get_all()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["nombre"], "Juan")
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

        # 2nd read: serves from local JSON cache (0 remote calls!)
        result2 = self.table.get_all()
        self.assertEqual(len(result2), 1)
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

    def test_update_now_trigger_file(self):
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si", "pa_general": "si", "url": "http://test/i/perez_123", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        
        # 1. Initial read into cache
        self.table.get_all()
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

        # 2. Add a local write (only 1 second old, not expired)
        self.table.update_record("abc12345", {"confirmacion": "no"})
        cache = self.table._load_cache()
        self.assertEqual(cache["records"][0]["_sync_state"], "LOCAL")
        self.mock_ws.batch_update.reset_mock()

        # 3. Place update_now trigger file in cache directory
        trigger_path = os.path.join(os.path.dirname(self.cache_path), "update_now")
        with open(trigger_path, "w") as f:
            f.write("1")
        self.assertTrue(os.path.exists(trigger_path))

        # 4. Next get_all should flush local write to Google Sheets AND refresh from remote (bidirectional)
        self.table.get_all()
        self.assertFalse(os.path.exists(trigger_path))
        self.assertGreaterEqual(self.mock_ws.batch_update.call_count, 1)
        self.assertEqual(self.mock_ws.get_all_records.call_count, 2)



    def test_get_by_id(self):
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si", "url": "http://test/i/1", "whatsapp": ""},
            {"id": "def67890", "apellido": "Gomez", "nombre": "Maria", "confirmacion": "no", "url": "http://test/i/2", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data

        found = self.table.get_by_id("def67890")
        self.assertIsNotNone(found)
        self.assertEqual(found["row_index"], 3)
        self.assertEqual(found["data"]["nombre"], "Maria")

    def test_cache_miss_forces_remote_sync(self):
        # Initial cache only has one group
        self.mock_ws.get_all_records.return_value = [
            {"id": "abc12345", "invitacion_id": "familia_perez", "nombre": "Juan", "apellido": "Perez"}
        ]
        self.table.get_all()
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

        # A new guest group is added directly to Google Sheets
        self.mock_ws.get_all_records.return_value = [
            {"id": "abc12345", "invitacion_id": "familia_perez", "nombre": "Juan", "apellido": "Perez"},
            {"id": "cel12345", "invitacion_id": "celia_y_alfredo", "nombre": "Celia", "apellido": "G"}
        ]

        # Simulate cache being older than cache_miss_min_age (10s)
        cache = self.table._load_cache()
        cache["last_remote_read"] = time.time() - 15
        self.table._save_cache(cache)

        # Querying the new group causes a cache miss, which triggers a remote sync from Google Sheets
        found = self.table.get_by_invitacion("celia_y_alfredo")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["nombre"], "Celia")
        self.assertEqual(self.mock_ws.get_all_records.call_count, 2)

    def test_cache_miss_fresh_cache_skips_remote_sync(self):
        # Initial cache only has one group
        self.mock_ws.get_all_records.return_value = [
            {"id": "abc12345", "invitacion_id": "familia_perez", "nombre": "Juan", "apellido": "Perez"}
        ]
        self.table.get_all()
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

        # Cache is fresh (< 10 seconds old). Querying missing group should NOT call remote.
        found = self.table.get_by_invitacion("celia_y_alfredo")
        self.assertEqual(found, [])
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)

        # Querying missing id should NOT call remote either.
        found_id = self.table.get_by_id("non_existent_id")
        self.assertIsNone(found_id)
        self.assertEqual(self.mock_ws.get_all_records.call_count, 1)


    def test_add_records(self):
        self.mock_ws.get_all_records.return_value = []
        new_record = {"apellido": "Lopez", "nombre": "Carlos", "telefono": "+54 9 11 1234-5678", "asistencia": "si", "alimentacion": ["celiaco"], "invitacion_id": "amigos"}
        res = self.table.add_records([new_record])
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["apellido"], "Lopez")
        self.assertEqual(res[0]["pa_celiaco"], "si")
        self.assertEqual(len(res[0]["id"]), 8)
        self.assertTrue(res[0]["url"].startswith(f"{BASE_URL}/amigos_"))
        self.assertTrue(res[0]["whatsapp"].startswith("https://wa.me/5491112345678?text="))

    def test_dietary_preferences_preserved_when_pending_or_no(self):
        sample_data = [
            {"id": "rec_pend", "apellido": "Gomez", "nombre": "Ana", "confirmacion": "", "url": "http://test/i/1", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        self.table.get_all()

        # Update dietary preferences while confirmacion is still pending ("")
        updated = self.table.update_record("rec_pend", {"pa": "vegano", "celiaco": "si"})
        self.assertIsNotNone(updated)
        self.assertEqual(updated["pa"], "vegano")
        self.assertEqual(updated["celiaco"], "si")
        self.assertEqual(updated["pa_vegano"], "si")

        # Update confirmacion to "no" - dietary preferences must be retained!
        updated_no = self.table.update_record("rec_pend", {"confirmacion": "no"})
        self.assertIsNotNone(updated_no)
        self.assertEqual(updated_no["confirmacion"], "no")
        self.assertEqual(updated_no["pa"], "vegano")
        self.assertEqual(updated_no["celiaco"], "si")

    def test_update_record_and_batch_flush(self):
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si", "url": "http://test/i/1", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data

        # 1. Initial read
        self.table.get_all()
        self.mock_ws.batch_update.reset_mock()

        # 2. Local update (< 2 min old) -> does NOT call batch_update immediately
        updated = self.table.update_record("abc12345", {"confirmacion": "no"})
        self.assertIsNotNone(updated)
        self.assertEqual(updated["confirmacion"], "no")
        self.assertEqual(updated["_sync_state"], "LOCAL")
        self.assertEqual(self.mock_ws.batch_update.call_count, 0)

        # 3. Simulate TTL_WRITE expired (>= 2 min)
        cache = self.table._load_cache()
        cache["records"][0]["_cached_at"] = time.time() - 150
        self.table._save_cache(cache)

        # 4. Trigger flush on next operation
        self.table.get_all()
        self.assertEqual(self.mock_ws.batch_update.call_count, 1)

        # 5. Verify marked as REMOTE
        cache_after = self.table._load_cache()
        self.assertEqual(cache_after["records"][0]["_sync_state"], "REMOTE")

    def test_flush_handles_reordered_rows_by_id(self):
        # 1. Initially guest was on row 2
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si"}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        self.table.get_all()

        # 2. Guest updates RSVP locally
        self.table.update_record("abc12345", {"confirmacion": "no"})

        # 3. Meanwhile, the sheet was sorted/reordered in Google Sheets so 'abc12345' is now on row 5!
        self.mock_ws.col_values.return_value = ["id", "other_1", "other_2", "other_3", "abc12345"]
        self.mock_ws.batch_update.reset_mock()

        # 4. Flush runs
        self.table.flush_local_to_remote()

        # 5. Assert batch_update was sent to Row 5 (range A5:O5), NOT the old row 2!
        self.assertEqual(self.mock_ws.batch_update.call_count, 1)
        update_call_args = self.mock_ws.batch_update.call_args[0][0]
        self.assertTrue(update_call_args[0]["range"].startswith("A5:"))
        self.assertEqual(self.mock_ws.batch_update.call_args[1].get("value_input_option"), "USER_ENTERED")

    def test_phone_number_mapped_as_integer_without_quote(self):
        from sheets import FIELDNAMES
        phone_idx = FIELDNAMES.index("telefono")

        # 1. Phone with digits should map to integer
        rec_num = {"nombre": "Juan", "apellido": "Perez", "telefono": "2615603946"}
        _, row_num = self.table._map_record_to_row(rec_num, "2026-11-08 12:00:00")
        self.assertIsInstance(row_num[phone_idx], int)
        self.assertEqual(row_num[phone_idx], 2615603946)

        # 2. Phone with dashes/spaces/plus should clean to integer
        rec_formatted = {"nombre": "Juan", "apellido": "Perez", "telefono": "+54 9 261 560-3946"}
        _, row_formatted = self.table._map_record_to_row(rec_formatted, "2026-11-08 12:00:00")
        self.assertIsInstance(row_formatted[phone_idx], int)
        self.assertEqual(row_formatted[phone_idx], 5492615603946)

        # 3. Empty phone should map to empty string
        rec_empty = {"nombre": "Juan", "apellido": "Perez", "telefono": ""}
        _, row_empty = self.table._map_record_to_row(rec_empty, "2026-11-08 12:00:00")
        self.assertEqual(row_empty[phone_idx], "")


    def test_delete_record(self):
        sample_data = [
            {"id": "abc12345", "apellido": "Perez", "nombre": "Juan", "confirmacion": "si", "url": "http://test/i/1", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data

        deleted = self.table.delete_record("abc12345")
        self.assertTrue(deleted)
        self.mock_ws.delete_rows.assert_called_with(2)

    def test_ensure_ids_and_urls_and_whatsapp(self):
        sample_data = [
            {"id": "", "url": "", "whatsapp": "", "updated_at": "2026-08-12 12:00:00", "apellido": "Perez", "nombre": "Juan", "telefono": "+54 9 11 9876-5432", "invitacion_id": "familia_perez"},
            {"id": "abc12345", "url": "http://nos.vamos.acas.ar/i/test_123456", "whatsapp": "https://wa.me/5491111111111?text=test", "apellido": "Gomez", "nombre": "Maria", "confirmacion": "si"}
        ]
        self.mock_ws.get_all_records.return_value = sample_data

        records, _ = self.table.ensure_ids()
        self.assertEqual(len(records[0]["id"]), 8)
        self.assertTrue(records[0]["url"].startswith(f"{BASE_URL}/familia_perez_"))
        self.assertTrue(records[0]["whatsapp"].startswith("https://wa.me/5491198765432?text="))

    def test_slugify(self):
        self.assertEqual(slugify("Juan Pérez"), "juan_perez")
        self.assertEqual(slugify("  María José  "), "maria_jose")
        self.assertEqual(slugify("Ángel O'Connor!"), "angel_oconnor")
        self.assertEqual(slugify(""), "")

    def test_empty_invitacion_id_autofills_firstname_lastname(self):
        sample_data = [
            {"id": "abc12345", "invitacion_id": "", "url": "", "whatsapp": "", "apellido": "Pérez", "nombre": "Juan", "telefono": "+54 9 11 9876-5432"},
            {"id": "def67890", "invitacion_id": "ya_tiene_id", "url": "", "whatsapp": "", "apellido": "Gómez", "nombre": "María"},
            {"id": "ghi11111", "invitacion_id": "", "url": "", "whatsapp": "", "apellido": "", "nombre": "SingleName"},
            {"id": "jkl22222", "invitacion_id": "", "url": "", "whatsapp": "", "apellido": "", "nombre": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data

        records = self.table.get_all()
        # Row 1: autofilled with "juan_perez"
        self.assertEqual(records[0]["invitacion_id"], "juan_perez")
        self.assertEqual(records[0]["invitacion"], "juan_perez")
        self.assertTrue(records[0]["url"].startswith(f"{BASE_URL}/juan_perez_"))
        self.assertTrue(records[0]["whatsapp"].startswith("https://wa.me/5491198765432?text="))

        # Row 2: already had invitacion_id, preserved
        self.assertEqual(records[1]["invitacion_id"], "ya_tiene_id")

        # Row 3: name only, autofilled with "singlename"
        self.assertEqual(records[2]["invitacion_id"], "singlename")
        self.assertTrue(records[2]["url"].startswith(f"{BASE_URL}/singlename_"))

        # Row 4: empty name and surname, remains empty
        self.assertEqual(records[3]["invitacion_id"], "")

        # Verify Google Sheets remote repair update triggered for modified rows
        self.assertEqual(self.mock_ws.batch_update.call_count, 1)
        update_calls = self.mock_ws.batch_update.call_args[0][0]
        ranges = [c["range"] for c in update_calls]
        self.assertTrue(any(r.startswith("A2:") for r in ranges))
        self.assertTrue(any(r.startswith("A4:") for r in ranges))

    def test_deterministic_row_time_id(self):
        self.mock_ws.get_all_records.return_value = []
        res = self.table.add_records([{"nombre": "Test", "updated_at": "2026-08-12 12:00:00"}])
        expected_id = self.table._generate_row_id(2, "2026-08-12 12:00:00")
        self.assertEqual(res[0]["id"], expected_id)

    def test_get_by_invitacion(self):
        sample_data = [
            {"id": "id1", "apellido": "Perez", "nombre": "Juan", "invitacion": "Familia Perez", "url": "http://test/1", "whatsapp": ""},
            {"id": "id2", "apellido": "Perez", "nombre": "Maria", "invitacion": "Familia Perez", "url": "http://test/2", "whatsapp": ""},
            {"id": "id3", "apellido": "Gomez", "nombre": "Carlos", "invitacion": "amigos_facu", "url": "http://test/3", "whatsapp": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        
        group1 = self.table.get_by_invitacion("familia_perez")
        self.assertEqual(len(group1), 2)
        self.assertEqual(group1[0]["nombre"], "Juan")

        group2 = self.table.get_by_invitacion("Familia Perez")
        self.assertEqual(len(group2), 2)

        group3 = self.table.get_by_invitacion("familia-perez")
        self.assertEqual(len(group3), 2)

    def test_check_code_and_token_validation(self):
        inv_id = "familia_rodriguez"
        code = compute_check_code(inv_id)
        self.assertEqual(len(code), 6)

        base_url = os.environ.get("BASE_URL", "http://nos.vamos.acas.ar")
        url = generate_invitation_url(inv_id)
        self.assertEqual(url, f"{base_url}/familia_rodriguez_{code}")

        valid_slug = parse_and_validate_token(f"familia_rodriguez_{code}")
        self.assertEqual(valid_slug, "familia_rodriguez")

        invalid_slug = parse_and_validate_token("familia_rodriguez_ffffff")
        self.assertIsNone(invalid_slug)

        no_code_slug = parse_and_validate_token("familia_rodriguez")
        self.assertIsNone(no_code_slug)

    def test_whatsapp_url_generation(self):
        phone = "+54 9 (11) 2345-6789"
        url = "http://nos.vamos.acas.ar/i/test_123456"
        clean = clean_phone_number(phone)
        self.assertEqual(clean, "5491123456789")

        wa_url = generate_whatsapp_url(phone, url)
        self.assertEqual(wa_url, "https://wa.me/5491123456789?text=http%3A%2F%2Fnos.vamos.acas.ar%2Fi%2Ftest_123456")

        self.assertEqual(generate_whatsapp_url("", url), "")

    def test_index_page_rendering(self):
        from app import app
        with patch("app.table.get_by_invitacion") as mock_get_by_inv:
            mock_get_by_inv.return_value = [
                {"id": "abc1", "nombre": "Juan", "apellido": "Perez", "confirmacion": "si", "url": "http://nos.vamos.acas.ar/i/familia_perez_123456"}
            ]
            with app.test_client() as client:
                code = compute_check_code("familia_perez")
                res = client.get(f"/i/familia_perez_{code}")
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"Celia", res.data)

    def test_whatsapp_crawler_preview_bypass(self):
        from app import app
        with patch("app.table.get_by_invitacion") as mock_get_by_inv:
            with app.test_client() as client:
                code = compute_check_code("familia_perez")
                headers = {"User-Agent": "WhatsApp/2.21.12.21 A"}
                res = client.get(f"/i/familia_perez_{code}", headers=headers)
                self.assertEqual(res.status_code, 200)
                mock_get_by_inv.assert_not_called()
                self.assertIn(b"og:image", res.data)
                self.assertIn(b"whatsapp.thumb.jpeg", res.data)

    def test_api_key_protection_and_methods(self):
        from app import app
        with patch("app.table.get_all") as mock_get_all, patch("app.table.update_record") as mock_update:
            mock_get_all.return_value = [{"id": "1", "nombre": "Test"}]
            mock_update.return_value = {"id": "1", "nombre": "Test", "confirmacion": "si"}

            with app.test_client() as client:
                res = client.get("/invitados")
                self.assertEqual(res.status_code, 401)

                res = client.get("/invitados", headers={"X-API-Key": "boda_secret_api_key_2027"})
                self.assertEqual(res.status_code, 200)

                res = client.get("/invitados", headers={"Authorization": "Bearer boda_secret_api_key_2027"})
                self.assertEqual(res.status_code, 200)

                res = client.get("/invitados?api_key=boda_secret_api_key_2027")
                self.assertEqual(res.status_code, 200)

    def test_dynamic_slides_manifest_and_single_slide(self):
        from app import app
        dummy_slides = [
            {"id": "portada", "title": "Portada", "template": "slides/custom.html", "enabled": True, "elements": [{"type": "text", "content": "Celia & Alfredo"}]},
            {"id": "fecha", "title": "Fecha", "template": "slides/custom.html", "enabled": True, "elements": []},
            {"id": "lugar", "title": "Lugar", "template": "slides/custom.html", "enabled": True, "elements": []},
            {"id": "video", "title": "Video", "template": "slides/custom.html", "enabled": True, "elements": []},
            {"id": "itinerario", "title": "Itinerario", "template": "slides/custom.html", "enabled": True, "elements": []},
            {"id": "rsvp", "title": "Confirmación", "template": "slides/custom.html", "enabled": True, "elements": [{"type": "form", "x": 0, "y": 0, "w": 90, "h": 70}]},
        ]
        with patch("app.table.get_by_invitacion") as mock_get_by_inv, patch("app.load_slides", return_value=dummy_slides):
            mock_get_by_inv.return_value = [
                {"id": "abc1", "nombre": "Juan", "apellido": "Perez", "confirmacion": "si", "url": "http://nos.vamos.acas.ar/i/familia_perez_123456"}
            ]
            with app.test_client() as client:
                code = compute_check_code("familia_perez")
                
                res = client.get(f"/i/familia_perez_{code}/slides")
                self.assertEqual(res.status_code, 200)
                data = res.get_json()
                self.assertTrue(data["ok"])
                self.assertGreaterEqual(len(data["slides"]), 6)
                self.assertEqual(data["slides"][0]["id"], "portada")

                res_slide = client.get(f"/i/familia_perez_{code}/slide/portada")
                self.assertEqual(res_slide.status_code, 200)
                self.assertIn(b"Celia", res_slide.data)

                res_rsvp = client.get(f"/i/familia_perez_{code}/slide/rsvp")
                self.assertEqual(res_rsvp.status_code, 200)
                self.assertIn(b"storyRsvpForm", res_rsvp.data)

                # Custom slide with form element
                dummy_slides.append({
                    "id": "custom_rsvp",
                    "title": "RSVP Custom",
                    "template": "slides/custom.html",
                    "enabled": True,
                    "elements": [{"type": "form", "x": 5, "y": -10, "w": 85, "h": 65}]
                })
                res_custom_rsvp = client.get(f"/i/familia_perez_{code}/slide/custom_rsvp")
                self.assertEqual(res_custom_rsvp.status_code, 200)
                self.assertIn(b"slide-el-form", res_custom_rsvp.data)
                self.assertIn(b"storyRsvpForm", res_custom_rsvp.data)
                self.assertIn(b"left: calc(50% + 5%);", res_custom_rsvp.data)
                self.assertIn(b"top: calc(50% + -10%);", res_custom_rsvp.data)
                self.assertIn(b"width: 85%;", res_custom_rsvp.data)
                self.assertIn(b"max-height: 65%;", res_custom_rsvp.data)

                res_invalid = client.get("/i/familia_perez_invalid/slides")
                self.assertEqual(res_invalid.status_code, 403)

    def test_panel_route_authentication(self):
        from app import app
        with app.test_client() as client:
            test_slides = [{"id": "portada", "title": "Portada", "background": "sample.jpeg", "enabled": True}]
            auth_headers = get_panel_auth_headers("ari", "gato")

            # 1. Unauthenticated request to /panel returns 401 with WWW-Authenticate header
            res_unauth = client.get("/panel")
            self.assertEqual(res_unauth.status_code, 401)
            self.assertIn("Basic", res_unauth.headers.get("WWW-Authenticate", ""))

            # 2. Invalid credentials return 401
            res_wrong = client.get("/panel", headers=get_panel_auth_headers("ari", "wrongpass"))
            self.assertEqual(res_wrong.status_code, 401)

            res_wrong_user = client.get("/panel", headers=get_panel_auth_headers("wronguser", "gato"))
            self.assertEqual(res_wrong_user.status_code, 401)

            # 3. Valid credentials return 200
            with patch("app.save_slides"), \
                 patch("app.load_slides", return_value=test_slides):
                res = client.get("/panel", headers=auth_headers)
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"Panel de Control", res.data)

                # Slide update with duration and background transforms
                res_slide = client.post("/panel/slide/portada", data={
                    "background": "photo01.jpeg",
                    "duration": 8500,
                    "bg_zoom": 150,
                    "bg_x": 10.5,
                    "bg_y": -15.2
                }, headers=auth_headers)
                self.assertEqual(res_slide.status_code, 200)
                self.assertTrue(res_slide.get_json()["ok"])
                slide_data = res_slide.get_json()["slide"]
                self.assertEqual(slide_data["duration"], 8500)
                self.assertEqual(slide_data["bg_zoom"], 150.0)
                self.assertEqual(slide_data["bg_x"], 10.5)
                self.assertEqual(slide_data["bg_y"], -15.2)

                # Rename background validation
                res_rename = client.post("/panel/rename-background", json={"old_name": "inexistente.jpeg", "new_name": "nuevo.jpeg"}, headers=auth_headers)
                self.assertEqual(res_rename.status_code, 404)

                # Delete background validation
                res_del = client.post("/panel/delete-background", json={"filename": "inexistente.jpeg"}, headers=auth_headers)
                self.assertEqual(res_del.status_code, 404)

                # Desktop background endpoint validation
                res_desktop_404 = client.post("/panel/desktop-background", json={"background": "inexistente.jpeg"}, headers=auth_headers)
                self.assertEqual(res_desktop_404.status_code, 404)

                with patch("os.path.isfile", return_value=True), patch("app.save_styles") as mock_save_styles:
                    res_desktop_ok = client.post("/panel/desktop-background", json={"background": "sample.jpeg"}, headers=auth_headers)
                    self.assertEqual(res_desktop_ok.status_code, 200)
                    self.assertTrue(res_desktop_ok.get_json()["ok"])
                    mock_save_styles.assert_called_once()
                    self.assertEqual(mock_save_styles.call_args[0][0]["desktop_background"], "sample.jpeg")

                # Video as desktop background validation
                with patch("os.path.isfile", return_value=True), patch("app.save_styles") as mock_save_styles_vid:
                    res_desktop_vid_ok = client.post("/panel/desktop-background", json={"background": "clip.mp4"}, headers=auth_headers)
                    self.assertEqual(res_desktop_vid_ok.status_code, 200)
                    self.assertTrue(res_desktop_vid_ok.get_json()["ok"])
                    mock_save_styles_vid.assert_called_once()
                    self.assertEqual(mock_save_styles_vid.call_args[0][0]["desktop_background"], "clip.mp4")

                # Delete background rejection when in use by a slide
                with patch("app.load_slides", return_value=[{"id": "intro", "title": "Intro", "background": "sample.jpeg"}]):
                    res_in_use_bg = client.post("/panel/delete-background", json={"filename": "sample.jpeg"}, headers=auth_headers)
                    self.assertEqual(res_in_use_bg.status_code, 400)
                    self.assertIn("en uso", res_in_use_bg.get_json()["error"].lower())

                # Delete background rejection when in use as desktop background
                with patch("app.load_slides", return_value=[]), patch("app.load_styles", return_value={"desktop_background": "sample.jpeg"}):
                    res_in_use_desktop = client.post("/panel/delete-background", json={"filename": "sample.jpeg"}, headers=auth_headers)
                    self.assertEqual(res_in_use_desktop.status_code, 400)
                    self.assertIn("en uso", res_in_use_desktop.get_json()["error"].lower())

                # Delete background rejection when video is in use as desktop background
                with patch("app.load_slides", return_value=[]), patch("app.load_styles", return_value={"desktop_background": "clip.mp4"}):
                    res_in_use_desktop_vid = client.post("/panel/delete-background", json={"filename": "clip.mp4"}, headers=auth_headers)
                    self.assertEqual(res_in_use_desktop_vid.status_code, 400)
                    self.assertIn("en uso", res_in_use_desktop_vid.get_json()["error"].lower())

                # Upload background (empty, single, multiple)
                res_up_empty = client.post("/panel/upload-background", headers=auth_headers)
                self.assertEqual(res_up_empty.status_code, 400)

                import io
                import tempfile
                with tempfile.TemporaryDirectory() as tmp_bg_dir:
                    with patch("app.get_backgrounds_dir", return_value=tmp_bg_dir):
                        f1 = (io.BytesIO(b"fake image 1"), "foto1.jpg")
                        res_up_single = client.post("/panel/upload-background", data={"background_files": [f1]}, headers=auth_headers)
                        self.assertEqual(res_up_single.status_code, 200)
                        self.assertTrue(res_up_single.get_json()["ok"])
                        self.assertEqual(res_up_single.get_json()["count"], 1)

                        f2 = (io.BytesIO(b"fake image 2"), "foto2.png")
                        f3 = (io.BytesIO(b"fake image 3"), "foto3.webp")
                        res_up_multi = client.post("/panel/upload-background", data={"background_files": [f2, f3]}, headers=auth_headers)
                        self.assertEqual(res_up_multi.status_code, 200)
                        self.assertTrue(res_up_multi.get_json()["ok"])
                        self.assertEqual(res_up_multi.get_json()["count"], 2)
                        self.assertIn("foto2.png", res_up_multi.get_json()["filenames"])
                        self.assertIn("foto3.webp", res_up_multi.get_json()["filenames"])

            # 4. Unauthenticated POST endpoints return 401
            res_post_unauth = client.post("/panel/slide/portada", data={"background": "photo01.jpeg"})
            self.assertEqual(res_post_unauth.status_code, 401)

            res_upload_unauth = client.post("/panel/upload-background")
            self.assertEqual(res_upload_unauth.status_code, 401)

            # 5. Dynamic environment variable configuration for custom credentials
            with patch.dict(os.environ, {"PANEL_USER": "custom_admin", "PANEL_PASSWORD": "super_secret"}):
                res_custom_ok = client.get("/panel", headers=get_panel_auth_headers("custom_admin", "super_secret"))
                self.assertEqual(res_custom_ok.status_code, 200)

                res_old_fail = client.get("/panel", headers=get_panel_auth_headers("ari", "gato"))
                self.assertEqual(res_old_fail.status_code, 401)

    def test_slides_freedom_and_modular_custom_templates(self):
        from app import app, load_slides
        with app.test_client() as client:
            # 1. Slides can be deleted normally without special rsvp restrictions
            with patch("app.load_slides", return_value=[{"id": "rsvp", "title": "RSVP"}, {"id": "portada", "title": "Portada"}]), patch("app.save_slides") as mock_save:
                res_del = client.post("/panel/slide/rsvp/delete", headers=get_panel_auth_headers())
                self.assertEqual(res_del.status_code, 200)
                data = res_del.get_json()
                self.assertTrue(data["ok"])
                mock_save.assert_called_once()
                saved_slides = mock_save.call_args[0][0]
                self.assertEqual(len(saved_slides), 1)
                self.assertEqual(saved_slides[0]["id"], "portada")

            # 2. load_slides assigns slides/custom.html to all slides
            custom_list = [{"id": "s1", "title": "S1"}]
            with patch("app.SLIDES_CONFIG_DEFAULT", custom_list), patch("os.path.exists", return_value=False):
                loaded = load_slides()
                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0]["template"], "slides/custom.html")

    def test_resolve_invitation_slide_and_temp_behavior(self):
        from app import app, resolve_invitation_slide
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            bg_dir = os.path.join(tmpdir, "backgrounds")
            temp_dir = os.path.join(bg_dir, "temp")
            os.makedirs(temp_dir, exist_ok=True)

            # Per-slide WebP file (named after slide id 'fecha')
            temp_file = os.path.join(temp_dir, "fecha.webp")
            with open(temp_file, "w") as f:
                f.write("dummy-webp")

            with patch("app.get_backgrounds_dir", return_value=bg_dir):
                # 1. Slide with existing temp webp -> background resolves to temp/{slide_id}.webp and coords reset
                slide_with_temp = {
                    "id": "fecha",
                    "background": "ConGlobo.jpg",
                    "bg_x": -0.9,
                    "bg_y": -3.5,
                    "bg_zoom": 160.0
                }
                resolved = resolve_invitation_slide(slide_with_temp)
                self.assertEqual(resolved["background"], "temp/fecha.webp")
                self.assertEqual(resolved["bg_x"], 0)
                self.assertEqual(resolved["bg_y"], 0)
                self.assertEqual(resolved["bg_zoom"], 100)

                # Original dictionary was not modified
                self.assertEqual(slide_with_temp["background"], "ConGlobo.jpg")
                self.assertEqual(slide_with_temp["bg_zoom"], 160.0)

                # 2. Slide without temp file -> leaves original background and transforms intact
                slide_without_temp = {
                    "id": "portada",
                    "background": "Other.jpg",
                    "bg_x": 5.0,
                    "bg_y": 10.0,
                    "bg_zoom": 120.0
                }
                resolved_no_temp = resolve_invitation_slide(slide_without_temp)
                self.assertEqual(resolved_no_temp["background"], "Other.jpg")
                self.assertEqual(resolved_no_temp["bg_x"], 5.0)
                self.assertEqual(resolved_no_temp["bg_y"], 10.0)
                self.assertEqual(resolved_no_temp["bg_zoom"], 120.0)

                # 3. Video slides are never modified
                for vid in ("clip.mp4", "intro.webm", "sample.mov"):
                    slide_video = {
                        "id": "video",
                        "background": vid,
                        "bg_x": 0,
                        "bg_y": 0,
                        "bg_zoom": 100
                    }
                    resolved_video = resolve_invitation_slide(slide_video)
                    self.assertEqual(resolved_video["background"], vid)

                # 4. Invalidation on slide update in panel removes temp/{slide_id}.webp
                with app.test_client() as client:
                    auth_headers = get_panel_auth_headers("ari", "gato")
                    with patch("app.load_slides", return_value=[dict(slide_with_temp)]), \
                         patch("app.save_slides"):
                        self.assertTrue(os.path.isfile(temp_file))
                        client.post("/panel/slide/fecha", json={"bg_zoom": 150.0}, headers=auth_headers)
                        self.assertFalse(os.path.isfile(temp_file))

                        # Recreate and verify deletion invalidates
                        with open(temp_file, "w") as f:
                            f.write("dummy-webp")
                        self.assertTrue(os.path.isfile(temp_file))
                        client.post("/panel/slide/fecha/delete", headers=auth_headers)
                        self.assertFalse(os.path.isfile(temp_file))

    def test_panel_styles_and_slides_download_upload(self):
        import io
        import json
        import tempfile
        from app import app

        with tempfile.TemporaryDirectory() as tmpdir:
            test_styles_path = os.path.join(tmpdir, "styles.json")
            test_slides_path = os.path.join(tmpdir, "slides.json")

            with patch("app.STYLES_JSON_PATH", test_styles_path), \
                 patch("app.SLIDES_JSON_PATH", test_slides_path):

                with app.test_client() as client:
                    auth_headers = get_panel_auth_headers("ari", "gato")
                    # 1. Unauthenticated protection (401)
                    self.assertEqual(client.get("/panel/styles/download").status_code, 401)
                    self.assertEqual(client.post("/panel/styles/upload").status_code, 401)
                    self.assertEqual(client.get("/panel/slides/download").status_code, 401)
                    self.assertEqual(client.post("/panel/slides/upload").status_code, 401)

                    # 2. Authenticated access
                    # --- STYLES DOWNLOAD ---
                    res_dl_styles = client.get("/panel/styles/download", headers=auth_headers)
                    self.assertEqual(res_dl_styles.status_code, 200)
                    self.assertIn("application/json", res_dl_styles.content_type)
                    self.assertIn("styles.json", res_dl_styles.headers.get("Content-Disposition", ""))
                    res_dl_styles.close()

                    # --- STYLES UPLOAD (JSON payload) ---
                    res_up_styles_json = client.post("/panel/styles/upload", json={
                        "title": {"fontFamily": "Cinzel", "fontSize": 42}
                    }, headers=auth_headers)
                    self.assertEqual(res_up_styles_json.status_code, 200)
                    data_styles = res_up_styles_json.get_json()
                    self.assertTrue(data_styles["ok"])
                    self.assertEqual(data_styles["styles"]["title"]["fontFamily"], "Cinzel")
                    self.assertEqual(data_styles["styles"]["title"]["fontSize"], 42)

                    # --- STYLES UPLOAD (File payload) ---
                    file_styles_data = io.BytesIO(b'{"tag": {"fontFamily": "Pacifico", "fontSize": 18}}')
                    res_up_styles_file = client.post("/panel/styles/upload", data={
                        "file": (file_styles_data, "styles.json")
                    }, headers=auth_headers)
                    self.assertEqual(res_up_styles_file.status_code, 200)
                    data_file_styles = res_up_styles_file.get_json()
                    self.assertTrue(data_file_styles["ok"])
                    self.assertEqual(data_file_styles["styles"]["tag"]["fontFamily"], "Pacifico")

                    # --- STYLES UPLOAD (Invalid data) ---
                    bad_file = io.BytesIO(b'{"invalid_json": ')
                    self.assertEqual(client.post("/panel/styles/upload", data={"file": (bad_file, "styles.json")}, headers=auth_headers).status_code, 400)
                    self.assertEqual(client.post("/panel/styles/upload", json=["not a dict"], headers=auth_headers).status_code, 400)

                    # --- SLIDES DOWNLOAD ---
                    res_dl_slides = client.get("/panel/slides/download", headers=auth_headers)
                    self.assertEqual(res_dl_slides.status_code, 200)
                    self.assertIn("application/json", res_dl_slides.content_type)
                    self.assertIn("slides.json", res_dl_slides.headers.get("Content-Disposition", ""))
                    res_dl_slides.close()

                    # --- SLIDES UPLOAD (JSON payload) ---
                    new_slides = [
                        {"id": "intro", "title": "Intro", "duration": 5000, "elements": []}
                    ]
                    res_up_slides = client.post("/panel/slides/upload", json=new_slides, headers=auth_headers)
                    self.assertEqual(res_up_slides.status_code, 200)
                    data_slides = res_up_slides.get_json()
                    # Check that uploaded slides are saved correctly without forced injection
                    self.assertTrue(any(s["id"] == "intro" for s in data_slides["slides"]))
                    self.assertEqual(len(data_slides["slides"]), 1)

                    # --- SLIDES UPLOAD (File payload) ---
                    file_slides_data = io.BytesIO(json.dumps([{"id": "portada", "title": "Portada", "elements": []}]).encode("utf-8"))
                    res_up_slides_file = client.post("/panel/slides/upload", data={
                        "file": (file_slides_data, "slides.json")
                    }, headers=auth_headers)
                    self.assertEqual(res_up_slides_file.status_code, 200)
                    self.assertTrue(res_up_slides_file.get_json()["ok"])

                    # --- SLIDES UPLOAD (Invalid data) ---
                    self.assertEqual(client.post("/panel/slides/upload", json={"not": "a list"}, headers=auth_headers).status_code, 400)
                    bad_slides_file = io.BytesIO(b'["string instead of object"]')
                    self.assertEqual(client.post("/panel/slides/upload", data={"file": (bad_slides_file, "slides.json")}, headers=auth_headers).status_code, 400)

    def test_panel_fonts_upload_and_delete(self):
        import io
        import tempfile
        from app import app

        with tempfile.TemporaryDirectory() as tmp_fonts_dir:
            with patch("app.get_fonts_dir", return_value=tmp_fonts_dir):
                with app.test_client() as client:
                    auth_headers = get_panel_auth_headers("ari", "gato")
                    # 1. Unauthenticated protection (401)
                    self.assertEqual(client.post("/panel/upload-font").status_code, 401)
                    self.assertEqual(client.post("/panel/delete-font").status_code, 401)

                    # 2. Authenticated access
                    # Missing file
                    res_empty = client.post("/panel/upload-font", headers=auth_headers)
                    self.assertEqual(res_empty.status_code, 400)

                    # Bad extension
                    bad_file = (io.BytesIO(b"fake binary"), "bad.exe")
                    res_bad_ext = client.post("/panel/upload-font", data={"font_file": bad_file}, headers=auth_headers)
                    self.assertEqual(res_bad_ext.status_code, 400)

                    # Successful TTF upload
                    ttf_file = (io.BytesIO(b"dummy ttf content"), "SampleFont.ttf")
                    res_up = client.post("/panel/upload-font", data={"font_file": ttf_file, "font_name": "SampleFont"}, headers=auth_headers)
                    self.assertEqual(res_up.status_code, 200)
                    data_up = res_up.get_json()
                    self.assertTrue(data_up["ok"])
                    self.assertEqual(data_up["filename"], "SampleFont.ttf")
                    self.assertTrue(os.path.exists(os.path.join(tmp_fonts_dir, "SampleFont.ttf")))

                    # Check fonts.css auto-generation
                    css_file = os.path.join(tmp_fonts_dir, "fonts.css")
                    self.assertTrue(os.path.exists(css_file))
                    with open(css_file, "r") as f:
                        css_content = f.read()
                    self.assertIn("font-family: 'SampleFont'", css_content)

                    # Delete: Path traversal protection
                    res_trav = client.post("/panel/delete-font", json={"filename": "../evil.ttf"}, headers=auth_headers)
                    self.assertEqual(res_trav.status_code, 400)

                    # Delete: Not found
                    res_nf = client.post("/panel/delete-font", json={"filename": "NonExistent.ttf"}, headers=auth_headers)
                    self.assertEqual(res_nf.status_code, 404)

                    # Delete: In-use protection
                    with patch("app.is_font_in_use", return_value=True):
                        res_in_use = client.post("/panel/delete-font", json={"filename": "SampleFont.ttf"}, headers=auth_headers)
                        self.assertEqual(res_in_use.status_code, 400)
                        self.assertIn("en uso", res_in_use.get_json()["error"].lower())

                    # Delete: Aveny-T system required sticker font protection
                    aveny_file = os.path.join(tmp_fonts_dir, "aveny-t-medium.ttf")
                    with open(aveny_file, "wb") as f:
                        f.write(b"font-data")
                    res_aveny = client.post("/panel/delete-font", json={"filename": "aveny-t-medium.ttf"}, headers=auth_headers)
                    self.assertEqual(res_aveny.status_code, 400)
                    self.assertIn("en uso", res_aveny.get_json()["error"].lower())
                    self.assertTrue(os.path.exists(aveny_file))

                    # Successful delete
                    res_del = client.post("/panel/delete-font", json={"filename": "SampleFont.ttf"}, headers=auth_headers)
                    self.assertEqual(res_del.status_code, 200)
                    self.assertTrue(res_del.get_json()["ok"])
                    self.assertFalse(os.path.exists(os.path.join(tmp_fonts_dir, "SampleFont.ttf")))

    def test_guest_names_formatting_and_escape_variable(self):
        from app import app, format_group_names, replace_guest_names, format_currency_ar

        # 1. Grammar joining in Spanish
        self.assertEqual(format_group_names(["Alfredo"]), "Alfredo")
        self.assertEqual(format_group_names(["Alfredo", "Celia"]), "Alfredo y Celia")
        self.assertEqual(format_group_names(["Alfredo", "Celia", "Juan"]), "Alfredo, Celia y Juan")
        self.assertEqual(format_group_names(["Alfredo", "Celia", "Juan", "Pedro"]), "Alfredo, Celia, Juan y Pedro")
        self.assertEqual(format_group_names([], fallback="Familia / Pareja"), "Familia / Pareja")
        self.assertEqual(format_group_names(["", "   "], fallback="Invitados"), "Invitados")

        # 2. Escape sequence replacement ({name}, {nombre}, {nombres}, {NAME})
        self.assertEqual(replace_guest_names("¡Hola {name}!", "Juan"), "¡Hola Juan!")
        self.assertEqual(replace_guest_names("Bienvenidos {nombre}", "Juan y María"), "Bienvenidos Juan y María")
        self.assertEqual(replace_guest_names("Para {NOMBRES}", "Juan, María y Pedro"), "Para Juan, María y Pedro")
        self.assertEqual(replace_guest_names("Mesa de {NAME}", "Celia"), "Mesa de Celia")

        # 2b. Price / Value variable replacement ({value}, {valor}, {monto}, {precio})
        self.assertEqual(format_currency_ar("90000"), "$90.000")
        self.assertEqual(format_currency_ar("45.000"), "$45.000")
        self.assertEqual(format_currency_ar(""), "")
        self.assertEqual(replace_guest_names("Tarjeta: {value}", card_value="$105.000"), "Tarjeta: $105.000")
        self.assertEqual(replace_guest_names("Tarjeta: ${value}", card_value="$105.000"), "Tarjeta: $105.000")
        self.assertEqual(replace_guest_names("Tarjeta: {value}", card_value="$90.000"), "Tarjeta: $90.000")
        self.assertEqual(replace_guest_names("Tarjeta: ${value}", card_value="$90.000"), "Tarjeta: $90.000")
        self.assertEqual(replace_guest_names("Valor: {valor}", card_value="$45.000"), "Valor: $45.000")
        self.assertEqual(replace_guest_names("Costo: {PRECIO}", card_value="$45.000"), "Costo: $45.000")
        self.assertEqual(replace_guest_names("Monto: {monto}", card_value="$45.000"), "Monto: $45.000")
        self.assertEqual(replace_guest_names("Hola {name}, tarjeta {value}", "Juan", card_value="$105.000"), "Hola Juan, tarjeta $105.000")

        # 3. Singular vs Plural conditional pattern (a|b)
        self.assertEqual(replace_guest_names("(Te|Los) esperamos {name}", "Juan", count=1), "Te esperamos Juan")
        self.assertEqual(replace_guest_names("(Te|Los) esperamos {name}", "Juan y María", count=2), "Los esperamos Juan y María")
        self.assertEqual(replace_guest_names("¡Bienvenido(|s)!", "Juan", count=1), "¡Bienvenido!")
        self.assertEqual(replace_guest_names("¡Bienvenido(|s)!", "Juan y María", count=2), "¡Bienvenidos!")
        self.assertEqual(replace_guest_names("(Te|Los) esperamos (Estacionamiento)", "Juan", count=1), "Te esperamos (Estacionamiento)")
        self.assertEqual(replace_guest_names("(Te|Los) esperamos (Estacionamiento)", "Juan y María", count=2), "Los esperamos (Estacionamiento)")
        # Inferred from group_names when count is None
        self.assertEqual(replace_guest_names("(Te|Los) queremos", "Pedro"), "Te queremos")
        self.assertEqual(replace_guest_names("(Te|Los) queremos", "Pedro y Ana"), "Los queremos")
        # Also supports {singular|plural} format
        self.assertEqual(replace_guest_names("{Te|Los} esperamos", "Pedro", count=1), "Te esperamos")
        self.assertEqual(replace_guest_names("{Te|Los} esperamos", "Pedro y Ana", count=2), "Los esperamos")

        # 4. SSR Slide rendering replacing {name} and (a|b)
        with app.test_client() as client:
            code = parse_and_validate_token._cache_token = compute_check_code("familia_gomez")
            dummy_guests = [
                {"id": "g1", "invitacion_id": "familia_gomez", "nombre": "Juan", "apellido": "Gómez"},
                {"id": "g2", "invitacion_id": "familia_gomez", "nombre": "María", "apellido": "López"},
            ]
            dummy_slides = [{
                "id": "slide_saludo",
                "title": "Saludo",
                "template": "slides/custom.html",
                "enabled": True,
                "elements": [
                    {"type": "text", "style": "title", "content": "(Te|Los) esperamos {name}!"},
                    {"type": "location", "content": "Mesa de {nombre}", "url": "https://maps.google.com"},
                    {"type": "copy", "icon": "bank", "content": "Alias: BODA.CELIA.ALFREDO", "copy_val": "BODA.CELIA.ALFREDO"}
                ]
            }]
            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.load_slides", return_value=dummy_slides):
                res = client.get(f"/i/familia_gomez_{code}/slide/slide_saludo")
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"data-raw-content=\"(Te|Los) esperamos {name}!\"", res.data)
                self.assertIn(b"Los esperamos Juan y Mar\xc3\xada!", res.data)
                self.assertIn(b"Mesa de Juan y Mar\xc3\xada", res.data)
                self.assertIn(b"instagram-copy-sticker", res.data)
                self.assertIn(b"data-copy-val=\"BODA.CELIA.ALFREDO\"", res.data)
                self.assertIn(b"bank-icon", res.data)

            # Singular guest check
            single_guest = [{"id": "g1", "invitacion_id": "familia_gomez", "nombre": "Juan", "apellido": "Gómez"}]
            with patch("app.table.get_by_invitacion", return_value=single_guest), \
                 patch("app.load_slides", return_value=dummy_slides):
                res = client.get(f"/i/familia_gomez_{code}/slide/slide_saludo")
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"Te esperamos Juan!", res.data)

            # Curly braces format {te|los} check and data-names-count attribute on index.html
            curly_slides = [{
                "id": "slide_curly",
                "title": "Curly",
                "template": "slides/custom.html",
                "enabled": True,
                "elements": [
                    {"type": "text", "style": "title", "content": "{Te|Los} invitamos {name}"}
                ]
            }]
            with patch("app.table.get_by_invitacion", return_value=single_guest), \
                 patch("app.load_slides", return_value=curly_slides):
                res_main = client.get(f"/i/familia_gomez_{code}")
                self.assertEqual(res_main.status_code, 200)
                self.assertIn(b"data-names-count=\"1\"", res_main.data)
                self.assertIn(b"Te invitamos Juan", res_main.data)

            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.load_slides", return_value=curly_slides):
                res_plural = client.get(f"/i/familia_gomez_{code}")
                self.assertEqual(res_plural.status_code, 200)
                self.assertIn(b"data-names-count=\"2\"", res_plural.data)
                self.assertIn(b"Los invitamos Juan y Mar\xc3\xada", res_plural.data)

            # 3b. Verify video desktop background rendering in index.html SSR
            from app import DEFAULT_STYLES
            mock_styles = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_STYLES.items()}
            mock_styles["desktop_background"] = "wedding_loop.mp4"
            with patch("app.table.get_by_invitacion", return_value=single_guest), \
                 patch("app.load_slides", return_value=curly_slides), \
                 patch("app.load_styles", return_value=mock_styles):
                res_video_bg = client.get(f"/i/familia_gomez_{code}")
                self.assertEqual(res_video_bg.status_code, 200)
                self.assertIn(b'<video class="desktop-bg-video"', res_video_bg.data)
                self.assertIn(b'wedding_loop.mp4', res_video_bg.data)
                self.assertIn(b'background-image: none !important;', res_video_bg.data)

        # 4. Backend safeguard: do not allow clearing the sole remaining name
        with app.test_client() as client:
            sole_guest = {"id": "g_sole", "invitacion_id": "inv_sole", "nombre": "Carlos"}
            with patch("app.table.get_by_id", return_value=sole_guest), \
                 patch("app.table.get_by_invitacion", return_value=[sole_guest]), \
                 patch("app.table.update_record", return_value=sole_guest) as mock_update:
                res = client.put("/invitados/g_sole", json={"nombre": "   "})
                self.assertEqual(res.status_code, 200)
                # The name should NOT have been cleared to empty, but preserved as 'Carlos'
                called_data = mock_update.call_args[0][1]
                self.assertEqual(called_data["nombre"], "Carlos")

    def test_guest_names_ordering_kids_and_no_lastname_last(self):
        from app import get_guest_context

        # Scenario 1: Group with a child having a lastname ('Alí Muzaber' with tipo='Cena niño')
        # and parents ('Natalia Muzaber' and 'Raul Nahim')
        family_guests = [
            {"id": "1", "nombre": "Alí", "apellido": "Muzaber", "tipo": "Cena niño", "pa": "general", "nivel": "Cena"},
            {"id": "2", "nombre": "Natalia", "apellido": "Muzaber", "tipo": "Cena", "pa": "general", "nivel": "Cena"},
            {"id": "3", "nombre": "Raul", "apellido": "Nahim", "tipo": "Cena", "pa": "general", "nivel": "Cena"},
        ]
        with patch("app.table.get_by_invitacion", return_value=family_guests), \
             patch("app.load_slides", return_value=[]):
            ctx = get_guest_context("nati_y_negro")
            self.assertIsNotNone(ctx)
            # Parents first, child last
            self.assertEqual(ctx["group_names"], "Natalia, Raul y Alí")

        # Scenario 2: Group with guests without lastname (e.g. child 'Amparo' with no lastname, and parents with lastnames)
        family_no_last = [
            {"id": "1", "nombre": "Amparo", "apellido": "", "tipo": "Cena niño", "pa": "general", "nivel": "Cena"},
            {"id": "2", "nombre": "Ana Lucía", "apellido": "Muzaber", "tipo": "Cena", "pa": "general", "nivel": "Cena"},
            {"id": "3", "nombre": "Matías", "apellido": "Manresa", "tipo": "Cena", "pa": "general", "nivel": "Cena"},
        ]
        with patch("app.table.get_by_invitacion", return_value=family_no_last), \
             patch("app.load_slides", return_value=[]):
            ctx = get_guest_context("ana_lucia_y_matias")
            self.assertEqual(ctx["group_names"], "Ana Lucía, Matías y Amparo")

        # Scenario 3: Mixed group (Invitado + Reserva) with kids
        # Invitados come first, then Reservas, and in each group, adults first, kids last
        # In mixed groups, {name} (group_names) should ONLY include invitados, while the RSVP guest list contains all
        mixed_guests = [
            {"id": "1", "nombre": "Cata", "apellido": "", "tipo": "Cena niño", "pa": "general", "nivel": "Invitado", "montotarjeta": ""},
            {"id": "2", "nombre": "Marcos", "apellido": "Perez", "tipo": "Cena", "pa": "general", "nivel": "Invitado", "montotarjeta": ""},
            {"id": "3", "nombre": "Santi", "apellido": "Perez", "tipo": "Cena niño", "pa": "general", "nivel": "Reserva", "montotarjeta": "50000"},
            {"id": "4", "nombre": "Laura", "apellido": "Gomez", "tipo": "Cena", "pa": "general", "nivel": "Reserva", "montotarjeta": "50000"},
        ]
        with patch("app.table.get_by_invitacion", return_value=mixed_guests), \
             patch("app.load_slides", return_value=[]):
            ctx_mix = get_guest_context("familia_mix")
            self.assertEqual(ctx_mix["inv_names"], "Marcos y Cata")
            self.assertEqual(ctx_mix["res_names"], "Laura y Santi")
            # In mixta groups, group_names must ONLY be the invitados, while names_count reflects total guests
            self.assertEqual(ctx_mix["group_names"], "Marcos y Cata")
            self.assertEqual(ctx_mix["names_count"], 4)
            self.assertEqual(ctx_mix["inv_count"], 2)
            self.assertEqual(ctx_mix["res_count"], 2)
            # But the RSVP guest list contains all 4, with invitados first
            self.assertEqual([g["nombre"] for g in ctx_mix["guests"]], ["Marcos", "Cata", "Laura", "Santi"])

        # 1 Invitado + 2 Reserva (total 3): general plural uses 3, {inv:...} uses 1
        mix_1_inv_2_res = [
            {"id": "1", "nombre": "Ana", "apellido": "Perez", "tipo": "Cena", "nivel": "Invitado", "montotarjeta": ""},
            {"id": "2", "nombre": "Luis", "apellido": "Perez", "tipo": "Cena", "nivel": "Reserva", "montotarjeta": "105000"},
            {"id": "3", "nombre": "Sol", "apellido": "Perez", "tipo": "Cena", "nivel": "Reserva", "montotarjeta": "105000"},
        ]
        with patch("app.table.get_by_invitacion", return_value=mix_1_inv_2_res), \
             patch("app.load_slides", return_value=[]):
            ctx_m3 = get_guest_context("fam_mix3")
            self.assertEqual(ctx_m3["names_count"], 3)
            self.assertEqual(ctx_m3["inv_count"], 1)
            self.assertEqual(ctx_m3["res_count"], 2)
            from app import replace_guest_names
            txt = replace_guest_names(
                "Si {llegaste|llegaron} acá ({inv:1 inv|varios inv})",
                ctx_m3["group_names"], ctx_m3["names_count"], ctx_m3["card_value"],
                ctx_m3["inv_names"], ctx_m3["res_names"], ctx_m3["inv_count"], ctx_m3["res_count"],
            )
            self.assertEqual(txt, "Si llegaron acá (1 inv)")

    def test_itinerary_two_column_formatting(self):
        from app import app, format_slide_text, replace_guest_names

        # 1. Base edge cases
        self.assertEqual(format_slide_text(""), "")
        self.assertEqual(format_slide_text(None), "")

        # 2. Plain text without pipes is preserved and HTML-escaped
        self.assertEqual(format_slide_text("Nos casamos"), "Nos casamos")
        self.assertEqual(format_slide_text("Línea 1\nLínea 2"), "Línea 1\nLínea 2")
        self.assertEqual(format_slide_text("Texto con <script>alert(1)</script>"), "Texto con &lt;script&gt;alert(1)&lt;/script&gt;")

        # 3. Simple 2-column itinerary with pipes
        itinerary_raw = "18:00 | Recepción\n18:30 | Ceremonia civil\n19:30 | Cena"
        res = format_slide_text(itinerary_raw)
        self.assertIn('<div class="slide-itinerary-grid">', res)
        self.assertIn('<span class="itinerary-col-time">18:00</span>', res)
        self.assertIn('<span class="itinerary-col-event">Recepción</span>', res)
        self.assertIn('<span class="itinerary-col-time">18:30</span>', res)
        self.assertIn('<span class="itinerary-col-event">Ceremonia civil</span>', res)
        self.assertIn('<span class="itinerary-col-time">19:30</span>', res)
        self.assertIn('<span class="itinerary-col-event">Cena</span>', res)

        # 4. Mixed headers and empty line spacers
        mixed_raw = "CRONOGRAMA\n18:00 | Recepción\n\n02:00 | Fin de fiesta"
        mixed_res = format_slide_text(mixed_raw)
        self.assertIn('<div class="itinerary-full-row">CRONOGRAMA</div>', mixed_res)
        self.assertIn('<div class="itinerary-spacer"></div>', mixed_res)
        self.assertIn('<span class="itinerary-col-time">02:00</span>', mixed_res)
        self.assertIn('<span class="itinerary-col-event">Fin de fiesta</span>', mixed_res)

        # 5. HTML escaping in both time and event columns (anti-XSS)
        xss_raw = "<b>18:00</b> | <img src=x onerror=alert(1)>"
        xss_res = format_slide_text(xss_raw)
        self.assertIn("&lt;b&gt;18:00&lt;/b&gt;", xss_res)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", xss_res)
        self.assertNotIn("<script>", xss_res)

        # 6. Combined with replace_guest_names and SSR slide view
        slide_text = "18:00 | Recepción de {name}\n18:30 | {Te|Los} esperamos"
        replaced = replace_guest_names(slide_text, "Juan y María", count=2)
        formatted = format_slide_text(replaced)
        self.assertIn("Recepción de Juan y María", formatted)
        self.assertIn("Los esperamos", formatted)
        self.assertIn('<div class="slide-itinerary-grid">', formatted)

        # 7. SSR rendering in /slide/<slide_id> endpoint
        code = compute_check_code("familia_gomez")
        dummy_guests = [{"id": "g1", "invitacion_id": "familia_gomez", "nombre": "Juan", "apellido": "Gómez"}]
        itinerary_slides = [{
            "id": "slide_itinerario",
            "title": "Itinerario",
            "template": "slides/custom.html",
            "enabled": True,
            "elements": [
                {
                    "type": "text",
                    "style": "body",
                    "content": "18:00 | Recepción\n18:30 | Ceremonia civil\n19:30 | Cena\n21:00 | Baile\n02:00 | Fin"
                }
            ]
        }]
        with app.test_client() as client:
            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.load_slides", return_value=itinerary_slides):
                res_slide = client.get(f"/i/familia_gomez_{code}/slide/slide_itinerario")
                self.assertEqual(res_slide.status_code, 200)
                self.assertIn(b"slide-itinerary-grid", res_slide.data)
                self.assertIn(b"itinerary-col-time", res_slide.data)
                self.assertIn(b"18:00", res_slide.data)
                self.assertIn(b"Recepci\xc3\xb3n", res_slide.data)
                self.assertIn(b"Ceremonia civil", res_slide.data)

    def test_slide_id_editing_and_hidden_parameter(self):
        from app import app
        with app.test_client() as client:
            with patch("app.is_dev_mode", return_value=True), patch("app.get_backgrounds_dir", return_value="/tmp/test_bg_dir"):
                existing_slides = [
                    {"id": "portada", "template": "slides/custom.html", "duration": 4000, "hidden": False},
                    {"id": "fecha", "template": "slides/custom.html", "duration": 5000, "hidden": False},
                    {"id": "triste", "template": "slides/custom.html", "duration": 0, "hidden": True}
                ]
                with patch("app.load_slides", return_value=existing_slides), patch("app.save_slides") as mock_save:
                    # 1. Update slide ID successfully
                    res_up = client.post("/panel/slide/portada", json={"id": "bienvenida", "hidden": True}, headers=get_panel_auth_headers())
                    self.assertEqual(res_up.status_code, 200)
                    saved_data = mock_save.call_args[0][0]
                    target = next(s for s in saved_data if s["id"] == "bienvenida")
                    self.assertTrue(target["hidden"])

                    # 2. Prevent collision with another existing slide ID
                    res_coll = client.post("/panel/slide/fecha", json={"id": "triste"}, headers=get_panel_auth_headers())
                    self.assertEqual(res_coll.status_code, 400)
                    self.assertIn("en uso", res_coll.get_json()["error"])

            # 3. Hidden slide SSR rendering: display: none when not all rejected, visible when all rejected
            code = parse_and_validate_token._cache_token = compute_check_code("familia_test")
            attending_guests = [{"id": "g1", "invitacion_id": "familia_test", "confirmacion": "si"}]
            rejected_guests = [{"id": "g1", "invitacion_id": "familia_test", "confirmacion": "no"}]
            slides_with_hidden = [{"id": "gato", "template": "slides/custom.html", "hidden": True, "elements": []}]

            with patch("app.table.get_by_invitacion", return_value=attending_guests), \
                 patch("app.load_slides", return_value=slides_with_hidden):
                res_attending = client.get(f"/i/familia_test_{code}/slide/gato")
                self.assertEqual(res_attending.status_code, 200)
                self.assertIn(b"data-hidden=\"true\"", res_attending.data)
                self.assertIn(b"display: none;", res_attending.data)

            with patch("app.table.get_by_invitacion", return_value=rejected_guests), \
                 patch("app.load_slides", return_value=slides_with_hidden):
                res_rejected = client.get(f"/i/familia_test_{code}/slide/gato")
                self.assertEqual(res_rejected.status_code, 200)
                self.assertIn(b"data-hidden=\"true\"", res_rejected.data)
                self.assertNotIn(b"display: none;", res_rejected.data)

    def test_parse_currency_amount(self):
        self.assertEqual(parse_currency_amount("50000"), 50000.0)
        self.assertEqual(parse_currency_amount("$ 50.000"), 50000.0)
        self.assertEqual(parse_currency_amount("$ 50.000,50"), 50000.5)
        self.assertEqual(parse_currency_amount("$45,50"), 45.5)
        self.assertEqual(parse_currency_amount(""), 0.0)
        self.assertEqual(parse_currency_amount(None), 0.0)

    def test_upload_comprobante_and_propagation(self):
        import io
        from app import app
        with app.test_client() as client:
            code = compute_check_code("familia_pago")
            token = f"familia_pago_{code}"
            dummy_guests = [
                {"id": "g1", "invitacion_id": "familia_pago", "nombre": "Juan"},
                {"id": "g2", "invitacion_id": "familia_pago", "nombre": "Maria"},
            ]
            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.table.update_record") as mock_update:
                data = {"file": (io.BytesIO(b"%PDF-1.4 mock content"), "comprobante.pdf")}
                res = client.post(f"/i/{token}/comprobante", data=data, content_type="multipart/form-data")
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                self.assertTrue(body["ok"])
                self.assertIn("/comprobantes/", body["url"])
                self.assertTrue(body["url"].endswith(".pdf"))
                # Verify update was called for BOTH guests of that invitation
                self.assertEqual(mock_update.call_count, 2)
                called_ids = [call[0][0] for call in mock_update.call_args_list]
                self.assertIn("g1", called_ids)
                self.assertIn("g2", called_ids)

    def test_upload_comprobante_disallowed_extension(self):
        import io
        from app import app
        with app.test_client() as client:
            code = compute_check_code("familia_pago")
            token = f"familia_pago_{code}"
            data = {"file": (io.BytesIO(b"malicious script"), "hack.exe")}
            res = client.post(f"/i/{token}/comprobante", data=data, content_type="multipart/form-data")
            self.assertEqual(res.status_code, 400)
            self.assertFalse(res.get_json()["ok"])
            self.assertIn("Formato no permitido", res.get_json()["error"])

    def test_delete_comprobante(self):
        from app import app
        with app.test_client() as client:
            code = compute_check_code("familia_pago")
            token = f"familia_pago_{code}"
            dummy_guests = [
                {"id": "g1", "invitacion_id": "familia_pago", "comprobante": "http://test/file.pdf"},
            ]
            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.table.update_record") as mock_update:
                res = client.delete(f"/i/{token}/comprobante")
                self.assertEqual(res.status_code, 200)
                self.assertTrue(res.get_json()["ok"])
                mock_update.assert_called_once_with("g1", {"comprobante": "", "montocomprobante": ""})

    def test_flush_invitacion_cache_endpoint(self):
        from app import app
        with app.test_client() as client:
            code = compute_check_code("familia_flush")
            token = f"familia_flush_{code}"
            with patch("app.table.flush_local_to_remote", return_value=3) as mock_flush:
                # 1. Valid invitation token
                res = client.post(f"/i/{token}/flush")
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                self.assertTrue(body["ok"])
                self.assertEqual(body["flushed"], 3)
                mock_flush.assert_called_once()

                # 2. Invalid token
                res_invalid = client.post("/i/familia_flush_wrongcode/flush")
                self.assertEqual(res_invalid.status_code, 403)
                self.assertFalse(res_invalid.get_json()["ok"])

    def test_payment_alias_cbu_rendering(self):
        from app import app
        with app.test_client() as client:
            code = compute_check_code("familia_alias")
            token = f"familia_alias_{code}"
            dummy_guests = [
                {"id": "g1", "invitacion_id": "familia_alias", "nombre": "Juan", "apellido": "Perez", "montotarjeta": "50000"}
            ]
            dummy_slides = [{
                "id": "slide_rsvp",
                "template": "slides/custom.html",
                "enabled": True,
                "elements": [
                    {"type": "form", "alias_cbu": "ALIAS.TEST.BODA"}
                ]
            }]
            with patch("app.table.get_by_invitacion", return_value=dummy_guests), \
                 patch("app.load_slides", return_value=dummy_slides):
                res = client.get(f"/i/{token}")
                self.assertEqual(res.status_code, 200)
                self.assertIn(b"payment-alias-badge", res.data)
                self.assertIn(b"data-copy-val=\"ALIAS.TEST.BODA\"", res.data)
                self.assertIn(b"ALIAS.TEST.BODA", res.data)
                self.assertNotIn(b"rsvp-payment-icon", res.data)

    def test_telegram_wedding_stats_tarjetas(self):
        import telegram_bot

        mock_tbl = MagicMock()
        mock_tbl.get_all.return_value = [
            # Tarjeta 1: Complete YES (2 guests)
            {"id": "g1", "invitacion_id": "fam_si", "dequien": "Celia Amigos", "confirmacion": "si", "pagado": "si"},
            {"id": "g2", "invitacion_id": "fam_si", "dequien": "Celia Amigos", "confirmacion": "si", "pagado": ""},
            # Tarjeta 2: Complete NO (2 guests)
            {"id": "g3", "invitacion_id": "fam_no", "dequien": "Alfredo Familia", "confirmacion": "no", "pagado": ""},
            {"id": "g4", "invitacion_id": "fam_no", "dequien": "Alfredo Familia", "confirmacion": "rechazado", "pagado": ""},
            # Tarjeta 3: Partial mixed yes/no (2 guests)
            {"id": "g5", "invitacion_id": "fam_mix", "dequien": "Celia Familia", "confirmacion": "si", "pagado": "si"},
            {"id": "g6", "invitacion_id": "fam_mix", "dequien": "Celia Familia", "confirmacion": "no", "pagado": ""},
            # Tarjeta 4: Partial mixed yes/pending (2 guests)
            {"id": "g7", "invitacion_id": "fam_pend_mix", "dequien": "Alfredo Amigos", "confirmacion": "si", "pagado": ""},
            {"id": "g8", "invitacion_id": "fam_pend_mix", "dequien": "Alfredo Amigos", "confirmacion": "", "pagado": ""},
            # Tarjeta 5: Full pending (2 guests)
            {"id": "g9", "invitacion_id": "fam_pend", "dequien": "Celia Oficina", "confirmacion": "", "pagado": ""},
            {"id": "g10", "invitacion_id": "fam_pend", "dequien": "Celia Oficina", "confirmacion": "", "pagado": ""},
            # Tarjeta 6: Single guest Complete NO (fallback to id)
            {"id": "g11", "confirmacion": "no", "pagado": ""},
        ]

        stats = telegram_bot._get_wedding_stats(mock_tbl)

        # Check Individual counts
        self.assertIn("Total: <b>11</b>", stats)
        self.assertIn("Confirmados: <b>4</b>", stats)
        self.assertIn("No asisten: <b>4</b>", stats)
        self.assertIn("Pendientes: <b>3</b>", stats)

        # Check Por origen (de quien) counts
        self.assertIn("👥 <b>Por origen (de quién):</b>", stats)
        self.assertIn("• <b>Celia:</b> <b>6</b> (✅ 3 · ❌ 1 · ⏳ 2 · 💳 2)", stats)
        self.assertIn("• <b>Alfredo:</b> <b>4</b> (✅ 1 · ❌ 2 · ⏳ 1 · 💳 0)", stats)
        self.assertIn("• <b>Sin definir:</b> <b>1</b> (✅ 0 · ❌ 1 · ⏳ 0 · 💳 0)", stats)

        # Check Tarjeta counts
        self.assertIn("Total tarjetas: <b>6</b>", stats)
        self.assertIn("• 📖 Abiertas: <b>0</b>", stats)
        self.assertIn("Completas confirmadas: <b>1</b>", stats)
        self.assertIn("Tarjetas completas que no asisten: <b>2</b>", stats)
        self.assertIn("Tarjetas con confirmación parcial: <b>2</b>", stats)
        self.assertIn("Sin responder: <b>1</b>", stats)

        # Check payment section
        self.assertIn("💳 <b>Pagos:</b>", stats)
        self.assertIn("• ✅ Grupos completos pagados: <b>1</b>", stats)
        self.assertIn("• ⚠️ Invitaciones con pago parcial: <b>1</b>", stats)
        self.assertIn("• 🎫 Invitaciones individuales pagadas: <b>2</b>", stats)

    def test_invitacion_id_change_auto_updates_url_and_whatsapp(self):
        # 1. Sheet has a record where invitacion_id was changed to 'familia_nueva',
        # but the url and whatsapp cells still hold the old URL/WA for 'familia_vieja'
        old_code = compute_check_code("familia_vieja")
        old_url = f"{BASE_URL}/i/familia_vieja_{old_code}"
        old_wa = f"https://wa.me/5491112345678?text={old_url}"

        sample_data = [
            {
                "id": "rec001",
                "invitacion_id": "familia_nueva",
                "telefono": "+54 9 11 1234-5678",
                "url": old_url,
                "whatsapp": old_wa,
                "nombre": "Carlos",
                "apellido": "Perez",
            }
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        self.mock_ws.batch_update.reset_mock()

        records = self.table.get_all(force_remote=True)
        new_code = compute_check_code("familia_nueva")
        expected_url = f"{BASE_URL}/familia_nueva_{new_code}"

        # URL and WhatsApp must be automatically updated to match familia_nueva
        self.assertEqual(records[0]["url"], expected_url)
        self.assertIn("familia_nueva", records[0]["whatsapp"])
        self.assertIn(new_code, records[0]["whatsapp"])

        # And batch_update must have been dispatched to Google Sheets to repair the row
        self.assertEqual(self.mock_ws.batch_update.call_count, 1)

        # 2. Local update_record changing invitacion_id also regenerates url and whatsapp
        updated = self.table.update_record("rec001", {"invitacion_id": "amigos_futbol"})
        futbol_code = compute_check_code("amigos_futbol")
        expected_futbol_url = f"{BASE_URL}/amigos_futbol_{futbol_code}"

        self.assertEqual(updated["url"], expected_futbol_url)
        self.assertIn("amigos_futbol", updated["whatsapp"])
        self.assertIn(futbol_code, updated["whatsapp"])

    def test_mark_opened_human_and_crawler(self):
        sample_data = [
            {"id": "op1", "invitacion_id": "familia_abierta", "nombre": "Juan", "apellido": "Perez", "abierto": ""},
            {"id": "op2", "invitacion_id": "familia_abierta", "nombre": "Maria", "apellido": "Perez", "abierto": ""}
        ]
        self.mock_ws.get_all_records.return_value = sample_data
        self.table.get_all(force_remote=True)

        # 1. Mark opened for the first time -> count is 1
        count1 = self.table.mark_opened("familia_abierta")
        self.assertEqual(count1, 1)

        cache = self.table._load_cache()
        matched = [r for r in cache["records"] if r.get("invitacion_id") == "familia_abierta"]
        self.assertEqual(len(matched), 2)
        for r in matched:
            self.assertEqual(r.get("abierto"), 1)
            self.assertEqual(r.get("_sync_state"), "LOCAL")

        # 2. Immediate subsequent call within 30s cooldown returns existing count (1) without incrementing
        count_cooldown = self.table.mark_opened("familia_abierta")
        self.assertEqual(count_cooldown, 1)

        # 3. Subsequent call with cooldown_seconds=0 increments counter to 2
        count2 = self.table.mark_opened("familia_abierta", cooldown_seconds=0)
        self.assertEqual(count2, 2)
        cache2 = self.table._load_cache()
        matched2 = [r for r in cache2["records"] if r.get("invitacion_id") == "familia_abierta"]
        for r in matched2:
            self.assertEqual(r.get("abierto"), 2)

        # 4. Verify row mapping for Google Sheets is a native integer
        from sheets import FIELDNAMES
        abierto_idx = FIELDNAMES.index("abierto")
        _, row = self.table._map_record_to_row(matched2[0], "2026-11-08 12:00:00")
        self.assertIsInstance(row[abierto_idx], int)
        self.assertEqual(row[abierto_idx], 2)

    def test_index_page_marks_opened_for_human_not_crawler(self):
        from app import app
        with patch("app.table.get_by_invitacion") as mock_get_by_inv, \
             patch("app.table.mark_opened") as mock_mark_opened:
            mock_get_by_inv.return_value = [
                {"id": "abc1", "nombre": "Juan", "apellido": "Perez", "confirmacion": "si", "url": "http://nos.vamos.acas.ar/i/familia_perez_123456"}
            ]
            code = compute_check_code("familia_perez")

            with app.test_client() as client:
                # Crawler request (WhatsApp) -> must NOT mark opened
                res_crawler = client.get(f"/i/familia_perez_{code}", headers={"User-Agent": "WhatsApp/2.21.12.21 A"})
                self.assertEqual(res_crawler.status_code, 200)
                mock_mark_opened.assert_not_called()

                # Crawler request (Googlebot) -> must NOT mark opened
                res_bot = client.get(f"/i/familia_perez_{code}", headers={"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"})
                self.assertEqual(res_bot.status_code, 200)
                mock_mark_opened.assert_not_called()

                # Human browser request -> MUST mark opened
                res_human = client.get(f"/i/familia_perez_{code}", headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"})
                self.assertEqual(res_human.status_code, 200)
                mock_mark_opened.assert_called_once_with("familia_perez")

    def test_default_reserva_monto_assignment(self):
        # 1. Reserva without monto -> defaults to DEFAULT_RESERVA_MONTO (integer)
        item1, row1 = self.table._map_record_to_row({"nombre": "Lucas", "nivel": "Reserva", "montotarjeta": ""}, "2026-10-18")
        self.assertEqual(item1["montotarjeta"], int(DEFAULT_RESERVA_MONTO))
        self.assertIsInstance(item1["montotarjeta"], int)

        # 2. Reserva with monto "0" -> defaults to DEFAULT_RESERVA_MONTO (integer)
        item2, row2 = self.table._map_record_to_row({"nombre": "Martin", "nivel": "reserva", "montotarjeta": "0"}, "2026-10-18")
        self.assertEqual(item2["montotarjeta"], int(DEFAULT_RESERVA_MONTO))
        self.assertIsInstance(item2["montotarjeta"], int)

        # 3. Reserva with existing custom monto -> keeps existing custom monto (integer)
        item3, row3 = self.table._map_record_to_row({"nombre": "Sofia", "nivel": "Reserva", "montotarjeta": "50000"}, "2026-10-18")
        self.assertEqual(item3["montotarjeta"], 50000)
        self.assertIsInstance(item3["montotarjeta"], int)

        # 4. Invitado without monto -> keeps empty monto (empty string)
        item4, row4 = self.table._map_record_to_row({"nombre": "Clara", "nivel": "Invitado", "montotarjeta": ""}, "2026-10-18")
        self.assertEqual(item4["montotarjeta"], "")

        # 5. Invitado with existing monto -> removes monto (clears to empty string)
        item5, row5 = self.table._map_record_to_row({"nombre": "Pedro", "nivel": "Invitado", "montotarjeta": "105000"}, "2026-10-18")
        self.assertEqual(item5["montotarjeta"], "")

        # Verify row mapping for Google Sheets
        from sheets import FIELDNAMES
        monto_idx = FIELDNAMES.index("montotarjeta")
        self.assertEqual(row1[monto_idx], int(DEFAULT_RESERVA_MONTO))
        self.assertEqual(row2[monto_idx], int(DEFAULT_RESERVA_MONTO))
        self.assertEqual(row3[monto_idx], 50000)
        self.assertEqual(row4[monto_idx], "")
        self.assertEqual(row5[monto_idx], "")

    def test_get_group_target_type(self):
        # 1. Pure Reserva: all guests are Reserva -> "reserva"
        g_pure_res = [
            {"id": "1", "nivel": "Reserva", "montotarjeta": "100000"},
            {"id": "2", "nivel": "Reserva", "montotarjeta": "100000"},
        ]
        self.assertEqual(get_group_target_type(g_pure_res), "reserva")

        # 2. Mixed: at least one Invitado and at least one Reserva -> "mixta"
        g_mix = [
            {"id": "1", "nivel": "Invitado", "montotarjeta": ""},
            {"id": "2", "nivel": "Reserva", "montotarjeta": "100000"},
        ]
        self.assertEqual(get_group_target_type(g_mix), "mixta")

        # 3. Mixed with montotarjeta > 0 and no monto -> "mixta"
        g_mix_monto = [
            {"id": "1", "nivel": "", "montotarjeta": "50000"},
            {"id": "2", "nivel": "", "montotarjeta": ""},
        ]
        self.assertEqual(get_group_target_type(g_mix_monto), "mixta")

        # 4. All guests are Invitado with 0 or empty monto -> "invitacion"
        g_inv = [
            {"id": "1", "nivel": "Invitado", "montotarjeta": ""},
            {"id": "2", "nivel": "Invitado", "montotarjeta": "0"},
        ]
        self.assertEqual(get_group_target_type(g_inv), "invitacion")

    def test_subgroup_names_and_text_variables(self):
        from app import format_subgroup_names, replace_guest_names
        # 1. Singular unnamed companion
        self.assertEqual(format_subgroup_names([{"nombre": ""}]), "Acompañante")
        self.assertEqual(format_subgroup_names([{"nombre": "invitado"}]), "Acompañante")

        # 2. Plural unnamed companions
        self.assertEqual(format_subgroup_names([{"nombre": ""}, {"nombre": ""}]), "Acompañantes")

        # 3. Named + unnamed companion
        self.assertEqual(format_subgroup_names([{"nombre": "Lucas"}, {"nombre": ""}]), "Lucas y Acompañante")

        # 4. Named + multiple unnamed companions
        self.assertEqual(format_subgroup_names([{"nombre": "Lucas"}, {"nombre": ""}, {"nombre": ""}]), "Lucas y Acompañantes")

        # 5. Multiple named companions
        self.assertEqual(format_subgroup_names([{"nombre": "Lucas"}, {"nombre": "Pedro"}]), "Lucas y Pedro")

        # 6. {inv} and {res} variable replacements
        tmpl = "Hola {name}! {inv} tienen pase libre y {res} pagan {value}"
        replaced = replace_guest_names(tmpl, group_names="Lucas y María", card_value="$105.000", inv_names="Lucas", res_names="María")
        self.assertEqual(replaced, "Hola Lucas y María! Lucas tienen pase libre y María pagan $105.000")

        # 7. Targeted {id:sin|plu} and {id:sin|plu|cero}
        # Mixed: 1 invitado, 2 reservas -> inv is singular, res is plural, total is 3 (plural)
        tmpl_target = "{a:Bienvenido|Bienvenidos}! {i:Tenés pase libre|Tienen pase libre}. {r:Tu tarjeta es de {value}|Sus tarjetas son de {value}}."
        replaced_target = replace_guest_names(tmpl_target, group_names="Lucas, María y Pedro", count=3, card_value="$105.000", inv_names="Lucas", res_names="María y Pedro", inv_count=1, res_count=2)
        self.assertEqual(replaced_target, "Bienvenidos! Tenés pase libre. Sus tarjetas son de $105.000.")

        # Zero invitados, 2 reservas -> {i:...} evaluates to empty string "" (or optional cero)
        tmpl_zero = "{i:Pase libre: tu entrada. |Pases libres: tus entradas. }{r:Tu tarjeta|Sus tarjetas} {r:es|son} de {value}."
        replaced_zero = replace_guest_names(tmpl_zero, group_names="María y Pedro", count=2, card_value="$105.000", inv_names="", res_names="María y Pedro", inv_count=0, res_count=2)
        self.assertEqual(replaced_zero, "Sus tarjetas son de $105.000.")

        # With 3-way zero parameter: {id:sin|plu|cero}
        tmpl_cero = "{i:Tenés pase|Tienen pase|Sin invitados}"
        self.assertEqual(replace_guest_names(tmpl_cero, inv_count=0), "Sin invitados")
        self.assertEqual(replace_guest_names(tmpl_cero, inv_count=1), "Tenés pase")
        self.assertEqual(replace_guest_names(tmpl_cero, inv_count=2), "Tienen pase")

        # Aliases test: inv, res, all
        tmpl_alias = "{all:Te|Los} queremos. {inv:Pase|Pases}. {res:Reserva|Reservas}."
        self.assertEqual(replace_guest_names(tmpl_alias, count=1, inv_count=2, res_count=1), "Te queremos. Pases. Reserva.")

    def test_active_slides_audience_filtering(self):
        from app import get_guest_context
        test_slides = [
            {"id": "intro", "target": "all", "enabled": True},
            {"id": "reservas", "target": "reserva", "enabled": True},
            {"id": "invitacion", "target": "invitacion", "enabled": True},
            {"id": "mixta", "target": "mixta", "enabled": True},
        ]

        with patch("app.load_slides", return_value=test_slides):
            # Test group with Reserva: must have intro and reservas, NOT invitacion or mixta
            with patch("app.table.get_by_invitacion", return_value=[{"id": "1", "nivel": "Reserva", "montotarjeta": "100000"}]):
                ctx_reserva = get_guest_context("slug_reserva")
                self.assertEqual(ctx_reserva["group_type"], "reserva")
                slide_ids = [s["id"] for s in ctx_reserva["active_slides"]]
                self.assertIn("intro", slide_ids)
                self.assertIn("reservas", slide_ids)
                self.assertNotIn("invitacion", slide_ids)
                self.assertNotIn("mixta", slide_ids)

            # Test group with Invitacion: must have intro and invitacion, NOT reservas or mixta
            with patch("app.table.get_by_invitacion", return_value=[{"id": "2", "nivel": "Invitado", "montotarjeta": ""}]):
                ctx_invitacion = get_guest_context("slug_invitacion")
                self.assertEqual(ctx_invitacion["group_type"], "invitacion")
                slide_ids = [s["id"] for s in ctx_invitacion["active_slides"]]
                self.assertIn("intro", slide_ids)
                self.assertIn("invitacion", slide_ids)
                self.assertNotIn("reservas", slide_ids)
                self.assertNotIn("mixta", slide_ids)

            # Test group with Mixta: must have intro and mixta, NOT reservas or invitacion
            mixed_guests = [
                {"id": "g_res", "nombre": "María", "nivel": "Reserva", "montotarjeta": "100000"},
                {"id": "g_inv", "nombre": "Lucas", "nivel": "Invitado", "montotarjeta": ""},
            ]
            with patch("app.table.get_by_invitacion", return_value=mixed_guests):
                ctx_mixta = get_guest_context("slug_mixta")
                self.assertEqual(ctx_mixta["group_type"], "mixta")
                slide_ids = [s["id"] for s in ctx_mixta["active_slides"]]
                self.assertIn("intro", slide_ids)
                self.assertIn("mixta", slide_ids)
                self.assertNotIn("reservas", slide_ids)
                self.assertNotIn("invitacion", slide_ids)

                # Verify ordering in mixed invitations: invitado (Lucas) must be first!
                self.assertEqual(ctx_mixta["guests"][0]["nombre"], "Lucas")
                self.assertEqual(ctx_mixta["guests"][1]["nombre"], "María")
                self.assertEqual(ctx_mixta["inv_names"], "Lucas")
                self.assertEqual(ctx_mixta["res_names"], "María")
                self.assertEqual(ctx_mixta["card_value"], "$100.000")

            # Test multiple targets in a single slide: ["reserva", "mixta"] and synonym ["invitados", "mixta"]
            test_multi_slides = [
                {"id": "slide_both", "target": ["reserva", "mixta"], "enabled": True},
                {"id": "slide_inv_syn", "target": ["invitados"], "enabled": True},
            ]
            with patch("app.load_slides", return_value=test_multi_slides):
                with patch("app.table.get_by_invitacion", return_value=mixed_guests):
                    ctx = get_guest_context("slug_mix")
                    slide_ids = [s["id"] for s in ctx["active_slides"]]
                    self.assertIn("slide_both", slide_ids)
                    self.assertNotIn("slide_inv_syn", slide_ids)

                with patch("app.table.get_by_invitacion", return_value=[{"id": "1", "nivel": "Invitado", "montotarjeta": ""}]):
                    ctx_inv = get_guest_context("slug_inv")
                    slide_ids = [s["id"] for s in ctx_inv["active_slides"]]
                    self.assertIn("slide_inv_syn", slide_ids)
                    self.assertNotIn("slide_both", slide_ids)


    def test_clean_token_route_without_i(self):
        code = compute_check_code("familia_clean")
        token = f"familia_clean_{code}"
        sample_data = [
            {"id": "c1", "nombre": "Ana", "apellido": "Lopez", "confirmacion": "si", "invitacion_id": "familia_clean"}
        ]
        from app import app
        with patch.object(self.table, "get_all", return_value=sample_data):
            with patch("app.table", self.table):
                with app.test_client() as client:
                    # 1. Clean route /<token> (200 OK)
                    res_clean = client.get(f"/{token}")
                    self.assertEqual(res_clean.status_code, 200)

                    # 2. Legacy route /i/<token> (200 OK backward compatibility)
                    res_legacy = client.get(f"/i/{token}")
                    self.assertEqual(res_legacy.status_code, 200)

                    # 3. Clean subroute /<token>/slides (200 OK)
                    res_slides = client.get(f"/{token}/slides")
                    self.assertEqual(res_slides.status_code, 200)
                    self.assertTrue(res_slides.json["ok"])

                    # 4. Reserved root path /panel is not captured as token
                    res_panel = client.get("/panel")
                    self.assertNotEqual(res_panel.status_code, 403)

    def test_panel_stats_auth_and_calculations(self):
        from app import app
        sample_records = [
            {
                "id": "r1",
                "invitacion_id": "fam_perez",
                "nombre": "Juan",
                "apellido": "Perez",
                "dequien": "Alfredo Amigos",
                "nivel": "Invitado",
                "montotarjeta": "",
                "confirmacion": "si",
                "pagado": "",
                "comprobante": "",
                "abierto": "si",
            },
            {
                "id": "r2",
                "invitacion_id": "fam_perez",
                "nombre": "",
                "apellido": "",
                "dequien": "Alfredo Amigos",
                "nivel": "Invitado",
                "montotarjeta": "",
                "confirmacion": "",
                "pagado": "",
                "comprobante": "",
                "abierto": "si",
            },
            {
                "id": "r3",
                "invitacion_id": "pareja_gomez",
                "nombre": "Maria",
                "apellido": "Gomez",
                "dequien": "Celia Familia",
                "nivel": "Reserva",
                "montotarjeta": "105000",
                "confirmacion": "si",
                "pagado": "si",
                "comprobante": "https://nos.vamos.acas.ar/comprobantes/c1.jpg",
                "abierto": "si",
            },
            {
                "id": "r4",
                "invitacion_id": "pareja_gomez",
                "nombre": "Carlos",
                "apellido": "Gomez",
                "dequien": "Celia Familia",
                "nivel": "Reserva",
                "montotarjeta": "105000",
                "confirmacion": "no",
                "pagado": "",
                "comprobante": "https://nos.vamos.acas.ar/comprobantes/c1.jpg",
                "abierto": "si",
            },
        ]

        with patch("app.table.get_all", return_value=sample_records), \
             patch("app.table.flush_local_to_remote", return_value=0):
            with app.test_client() as client:
                # 1. Unauthenticated requests must be rejected with 401
                self.assertEqual(client.get("/panel/stats").status_code, 401)
                self.assertEqual(client.post("/panel/stats/refresh").status_code, 401)

                auth_headers = get_panel_auth_headers("ari", "gato")

                # 2. Panel HTML includes the Stats icon link
                res_panel = client.get("/panel", headers=auth_headers)
                self.assertEqual(res_panel.status_code, 200)
                self.assertIn(b'/panel/stats', res_panel.data)

                # 3. Authenticated GET /panel/stats HTML
                res_html = client.get("/panel/stats", headers=auth_headers)
                self.assertEqual(res_html.status_code, 200)
                self.assertIn(b'Estad\xc3\xadsticas de Invitados y Tarjetas', res_html.data)

                # 4. Authenticated GET /panel/stats?format=json
                res_json = client.get("/panel/stats?format=json", headers=auth_headers)
                self.assertEqual(res_json.status_code, 200)
                payload = res_json.get_json()
                self.assertTrue(payload["ok"])
                stats = payload["stats"]

                # People totals & with/without name
                self.assertEqual(stats["people"]["all"]["total"], 4)
                self.assertEqual(stats["people"]["all"]["with_name"], 3)
                self.assertEqual(stats["people"]["all"]["without_name"], 1)
                self.assertEqual(stats["people"]["all"]["confirmados"], 2)
                self.assertEqual(stats["people"]["all"]["rechazados"], 1)
                self.assertEqual(stats["people"]["all"]["pendientes"], 1)
                self.assertEqual(stats["people"]["all"]["pagados"], 1)

                # Invitados subtotal
                self.assertEqual(stats["people"]["invitados"]["total"], 2)
                self.assertEqual(stats["people"]["invitados"]["with_name"], 1)
                self.assertEqual(stats["people"]["invitados"]["without_name"], 1)
                self.assertEqual(stats["people"]["invitados"]["confirmados"], 1)

                # Reserva subtotal
                self.assertEqual(stats["people"]["reserva"]["total"], 2)
                self.assertEqual(stats["people"]["reserva"]["with_name"], 2)
                self.assertEqual(stats["people"]["reserva"]["without_name"], 0)
                self.assertEqual(stats["people"]["reserva"]["confirmados"], 1)
                self.assertEqual(stats["people"]["reserva"]["pagados"], 1)

                # Tarjetas summary
                self.assertEqual(stats["tarjetas"]["all"]["total"], 2)
                self.assertEqual(stats["tarjetas"]["all"]["leidas"], 2)
                self.assertEqual(stats["tarjetas"]["all"]["with_all_names"], 1)
                self.assertEqual(stats["tarjetas"]["all"]["with_unnamed"], 1)
                self.assertEqual(stats["tarjetas"]["invitados"]["total"], 1)
                self.assertEqual(stats["tarjetas"]["reserva"]["total"], 1)
                self.assertEqual(stats["tarjetas"]["reserva"]["pagadas_completas"], 1)
                self.assertEqual(stats["tarjetas"]["reserva"]["con_comprobante"], 1)

                # Top opened cards
                self.assertIn("top_opened_cards", stats)
                self.assertIsInstance(stats["top_opened_cards"], list)
                self.assertEqual(len(stats["top_opened_cards"]), 2)
                self.assertTrue(stats["top_opened_cards"][0]["open_count"] >= stats["top_opened_cards"][1]["open_count"])

                # 5. Authenticated POST /panel/stats/refresh
                res_refresh = client.post("/panel/stats/refresh", headers=auth_headers)
                self.assertEqual(res_refresh.status_code, 200)
                self.assertTrue(res_refresh.get_json()["ok"])

    def test_panel_stats2_auth_and_calculations(self):
        from app import app
        from test_sheets import get_panel_auth_headers
        from unittest.mock import patch

        fake_raw = [
            {
                "id": "rec1",
                "invitacion_id": "familia_perez",
                "nombre": "Juan",
                "apellido": "Perez",
                "dequien": "Alfredo Familia",
                "tipo": "Cena",
                "nivel": "Reserva",
                "montotarjeta": "105000",
                "confirmacion": "si",
                "pa": "general",
                "celiaco": "",
                "pagado": "si",
                "comprobante": "http://example.com/comp1.pdf",
                "enviado": "si",
                "abierto": 5,
                "updated_at": "2026-11-09 14:00:00",
            },
            {
                "id": "rec2",
                "invitacion_id": "familia_perez",
                "nombre": "Maria",
                "apellido": "Gomez",
                "dequien": "Alfredo Familia",
                "tipo": "Baile",
                "nivel": "Reserva",
                "montotarjeta": "105000",
                "confirmacion": "si",
                "pa": "vegetariano",
                "celiaco": "si",
                "pagado": "si",
                "comprobante": "http://example.com/comp1.pdf",
                "enviado": "si",
                "abierto": 5,
                "updated_at": "2026-11-09 14:05:00",
            },
            {
                "id": "rec3",
                "invitacion_id": "amigos_celia",
                "nombre": "Lucia",
                "apellido": "Vazquez",
                "dequien": "Celia Amigos",
                "tipo": "Cena",
                "nivel": "Invitado",
                "montotarjeta": "",
                "confirmacion": "no",
                "pa": "",
                "celiaco": "",
                "pagado": "",
                "comprobante": "",
                "enviado": "si",
                "abierto": 12,
                "updated_at": "2026-11-09 15:30:00",
            },
            {
                "id": "rec4",
                "invitacion_id": "sin_abrir",
                "nombre": "Carlos",
                "apellido": "Sosa",
                "dequien": "Alfredo Amigos",
                "tipo": "Cena",
                "nivel": "Invitado",
                "montotarjeta": "",
                "confirmacion": "",
                "pa": "",
                "celiaco": "",
                "pagado": "",
                "comprobante": "",
                "enviado": "",
                "abierto": 0,
                "updated_at": "",
            },
        ]

        with patch("app.table.get_all", return_value=fake_raw), \
             patch("app.table.flush_local_to_remote", return_value=0):
            with app.test_client() as client:
                # 1. Reject unauthenticated access
                self.assertEqual(client.get("/panel/stats2").status_code, 401)
                self.assertEqual(client.post("/panel/stats2/refresh").status_code, 401)

                auth_headers = get_panel_auth_headers("ari", "gato")

                # 2. Panel includes link to Stats 2
                res_panel = client.get("/panel", headers=auth_headers)
                self.assertEqual(res_panel.status_code, 200)
                self.assertIn(b'/panel/stats2', res_panel.data)

                # 3. Authenticated GET /panel/stats2 HTML
                res_html = client.get("/panel/stats2", headers=auth_headers)
                self.assertEqual(res_html.status_code, 200)
                self.assertIn(b'Stats 2: Flujo & Actividad', res_html.data)

                # 4. Authenticated GET /panel/stats2?format=json
                res_json = client.get("/panel/stats2?format=json", headers=auth_headers)
                self.assertEqual(res_json.status_code, 200)
                payload = res_json.get_json()
                self.assertTrue(payload["ok"])
                stats2 = payload["stats2"]

                # Top 10 opened: amigos_celia (12) > familia_perez (5)
                top = stats2["top_10_opened"]
                self.assertEqual(len(top), 2)
                self.assertEqual(top[0]["invitacion_id"], "amigos_celia")
                self.assertEqual(top[0]["open_count"], 12)
                self.assertEqual(top[0]["group_nivel"], "Invitado")
                self.assertEqual(top[0]["group_tipo"], "Cena")
                self.assertEqual(top[1]["invitacion_id"], "familia_perez")
                self.assertEqual(top[1]["open_count"], 5)
                self.assertEqual(top[1]["group_nivel"], "Reserva")
                self.assertEqual(top[1]["group_tipo"], "Mixto")  # One Cena, one Baile

                # Last 10 opened: amigos_celia (15:30) > familia_perez (14:05)
                last_open = stats2["last_10_opened"]
                self.assertEqual(len(last_open), 2)
                self.assertEqual(last_open[0]["invitacion_id"], "amigos_celia")
                self.assertEqual(last_open[1]["invitacion_id"], "familia_perez")

                # Last 10 confirmed: Maria Gomez (14:05) > Juan Perez (14:00)
                last_conf = stats2["last_10_confirmed"]
                self.assertEqual(len(last_conf), 2)
                self.assertEqual(last_conf[0]["name"], "Maria Gomez")
                self.assertEqual(last_conf[0]["pa"], "vegetariano")
                self.assertTrue(last_conf[0]["celiaco"])
                self.assertEqual(last_conf[1]["name"], "Juan Perez")

                # Sankey edges exist
                sankey = stats2["sankey"]
                self.assertIn("people_origin", sankey)
                self.assertIn("people_detailed", sankey)
                self.assertIn("cards_origin", sankey)
                self.assertIn("cards_detailed", sankey)
                self.assertTrue(len(sankey["people_origin"]) > 0)

                # Metrics summary
                m = stats2["metrics"]
                self.assertEqual(m["total_people"], 4)
                self.assertEqual(m["sent_people"], 3)
                self.assertEqual(m["opened_people"], 3)
                self.assertEqual(m["confirmed_people"], 2)

                # 5. POST /panel/stats2/refresh
                res_refresh = client.post("/panel/stats2/refresh", headers=auth_headers)
                self.assertEqual(res_refresh.status_code, 200)
                self.assertTrue(res_refresh.get_json()["ok"])

    def test_panel_designs_save_load_delete_and_asset_protection(self):
        from app import app, is_font_in_use, get_designs_dir
        import shutil

        test_designs_dir = "/tmp/test_designs_unittest"
        if os.path.exists(test_designs_dir):
            shutil.rmtree(test_designs_dir)
        os.makedirs(test_designs_dir, exist_ok=True)

        auth_headers = get_panel_auth_headers("ari", "gato")

        with patch("app.get_designs_dir", return_value=test_designs_dir), \
             patch("app.rebuild_slides_crops", return_value=None):
            with app.test_client() as client:
                # 1. Unauthenticated requests must return 401
                self.assertEqual(client.get("/panel/designs").status_code, 401)
                self.assertEqual(client.post("/panel/designs/save", json={"name": "A"}).status_code, 401)
                self.assertEqual(client.post("/panel/designs/load", json={"slug": "a"}).status_code, 401)
                self.assertEqual(client.post("/panel/designs/delete", json={"slug": "a"}).status_code, 401)

                # 2. Initially empty designs list
                res_list = client.get("/panel/designs", headers=auth_headers)
                self.assertEqual(res_list.status_code, 200)
                self.assertEqual(res_list.get_json()["designs"], [])

                # 3. Save a new design
                sample_slides = [
                    {
                        "id": "portada_test",
                        "title": "Portada",
                        "background": "test_bg_saved.jpeg",
                        "elements": [
                            {"id": "el1", "type": "text", "content": "Hola", "fontFamily": "SavedFontSpecial"}
                        ]
                    }
                ]
                sample_styles = {
                    "desktop_background": "desktop_test_saved.jpeg",
                    "title": {"fontFamily": "TitleFontSpecial", "fontSize": 40}
                }

                res_save = client.post(
                    "/panel/designs/save",
                    headers=auth_headers,
                    json={
                        "name": "Diseño Vintage Floral",
                        "slides": sample_slides,
                        "styles": sample_styles,
                    }
                )
                self.assertEqual(res_save.status_code, 200)
                save_data = res_save.get_json()
                self.assertTrue(save_data["ok"])
                self.assertEqual(save_data["design"]["slug"], "diseno_vintage_floral")
                self.assertEqual(save_data["active_design"]["slug"], "diseno_vintage_floral")

                # Verify file was written
                saved_file = os.path.join(test_designs_dir, "diseno_vintage_floral.json")
                self.assertTrue(os.path.isfile(saved_file))

                # 4. List designs contains the newly saved design
                res_list2 = client.get("/panel/designs", headers=auth_headers)
                self.assertEqual(res_list2.status_code, 200)
                designs = res_list2.get_json()["designs"]
                self.assertEqual(len(designs), 1)
                self.assertEqual(designs[0]["name"], "Diseño Vintage Floral")

                # 5. Asset protection: font in saved design is marked in use
                self.assertTrue(is_font_in_use("SavedFontSpecial", styles={}, slides=[]))
                self.assertTrue(is_font_in_use("TitleFontSpecial", styles={}, slides=[]))
                self.assertFalse(is_font_in_use("FontNotInAnyDesign", styles={}, slides=[]))

                # Background protection: deleting a background used in saved design is blocked
                with patch("app.load_slides", return_value=[]), \
                     patch("app.load_styles", return_value={}):
                    res_del_bg = client.post(
                        "/panel/delete-background",
                        headers=auth_headers,
                        json={"filename": "test_bg_saved.jpeg"}
                    )
                    self.assertEqual(res_del_bg.status_code, 400)
                    self.assertIn("en uso en el diseño guardado", res_del_bg.get_json()["error"])

                # 6. Select design (loads into editor without changing active design)
                res_sel = client.post(
                    "/panel/designs/select",
                    headers=auth_headers,
                    json={"slug": "diseno_vintage_floral"}
                )
                self.assertEqual(res_sel.status_code, 200)
                sel_data = res_sel.get_json()
                self.assertTrue(sel_data["ok"])
                self.assertEqual(sel_data["name"], "Diseño Vintage Floral")
                self.assertEqual(len(sel_data["slides"]), 1)

                # 7. Activate design (sets as active in public invitation)
                res_act = client.post(
                    "/panel/designs/activate",
                    headers=auth_headers,
                    json={"slug": "diseno_vintage_floral"}
                )
                self.assertEqual(res_act.status_code, 200)
                act_data = res_act.get_json()
                self.assertTrue(act_data["ok"])
                self.assertEqual(act_data["active_design"]["slug"], "diseno_vintage_floral")

                # 8. Delete design
                res_del = client.post(
                    "/panel/designs/delete",
                    headers=auth_headers,
                    json={"slug": "diseno_vintage_floral"}
                )
                self.assertEqual(res_del.status_code, 200)
                del_data = res_del.get_json()
                self.assertTrue(del_data["ok"])
                self.assertEqual(del_data["active_design"]["slug"], "")
                self.assertFalse(os.path.isfile(saved_file))

        if os.path.exists(test_designs_dir):
            shutil.rmtree(test_designs_dir)

    def test_enviado_column_and_internal_whatsapp(self):
        # 1. FIELDNAMES must include 'enviado' and NOT 'whatsapp', and respect requested layout
        self.assertIn("enviado", FIELDNAMES)
        self.assertNotIn("whatsapp", FIELDNAMES)
        self.assertEqual(FIELDNAMES.index("telefono"), 5)     # Col F (just after apellido)
        self.assertEqual(FIELDNAMES.index("enviado"), 14)     # Col O
        self.assertEqual(FIELDNAMES.index("abierto"), 15)     # Col P
        self.assertEqual(FIELDNAMES.index("pagado"), 16)      # Col Q
        self.assertEqual(FIELDNAMES.index("comprobante"), 17) # Col R

    def test_ensure_header_safely_reorders_existing_sheet_data(self):
        old_headers = [
            "id", "updated_at", "invitacion_id", "nombre", "apellido",
            "dequien", "tipo", "nivel", "confirmacion", "montotarjeta",
            "telefono", "pa", "celiaco", "url", "enviado",
            "comprobante", "pagado", "abierto"
        ]
        old_row_data = [
            "abc12345", "2026-11-02 12:00:00", "fam_perez", "Juan", "Perez",
            "Celia", "Cena", "Invitado", "si", "0",
            "+5491112345678", "general", "no", "http://test/url", "si",
            "comprobante.jpg", "si", "si"
        ]
        self.mock_ws.row_values.return_value = old_headers
        self.mock_ws.get_all_values.return_value = [old_headers, old_row_data]

        self.table.ensure_header()

        self.assertTrue(self.mock_ws.update.called)
        called_args = self.mock_ws.update.call_args[0]
        self.assertEqual(called_args[0], "A1")
        reordered_matrix = called_args[1]
        self.assertEqual(reordered_matrix[0], FIELDNAMES)

        new_data_row = reordered_matrix[1]
        # Verify columns moved safely to their new exact positions
        self.assertEqual(new_data_row[FIELDNAMES.index("telefono")], "+5491112345678")
        self.assertEqual(new_data_row[FIELDNAMES.index("dequien")], "Celia")
        self.assertEqual(new_data_row[FIELDNAMES.index("enviado")], "si")
        self.assertEqual(new_data_row[FIELDNAMES.index("abierto")], "si")
        self.assertEqual(new_data_row[FIELDNAMES.index("pagado")], "si")
        self.assertEqual(new_data_row[FIELDNAMES.index("comprobante")], "comprobante.jpg")

        # 2. _map_record_to_row generates internal item['whatsapp'], but row stores 'enviado'
        rec = {
            "nombre": "Test",
            "apellido": "User",
            "telefono": "+54 9 11 1234-5678",
            "invitacion_id": "test_inv",
            "enviado": "si"
        }
        item, row = self.table._map_record_to_row(rec, "2026-11-02 12:00:00")

        # Internal whatsapp link is kept
        self.assertTrue(item["whatsapp"].startswith("https://wa.me/5491112345678?text="))
        self.assertEqual(item["enviado"], "si")

        # Sheet row contains 'enviado' and NOT whatsapp link
        self.assertEqual(row[14], "si")
        for cell in row:
            self.assertFalse(str(cell).startswith("https://wa.me/"))

        # 3. If enviado is empty or an old leftover WA link, it normalizes to ""
        rec_empty = {
            "nombre": "Empty",
            "apellido": "User",
            "telefono": "+54 9 11 1234-5678",
            "invitacion_id": "test_inv",
            "enviado": "https://wa.me/old_leftover_url"
        }
        item_empty, row_empty = self.table._map_record_to_row(rec_empty, "2026-11-02 12:00:00")
        self.assertEqual(item_empty["enviado"], "")
        self.assertEqual(row_empty[14], "")

    def test_telegram_send_command_excludes_enviado(self):
        import telegram_bot
        mock_tbl = MagicMock()
        mock_tbl.get_all.return_value = [
            # 1. Matching, not sent, not opened -> should be listed WITHOUT 👀
            {"id": "g1", "nombre": "Pendiente", "apellido": "Uno", "dequien": "Celia Amigos", "invitacion_id": "inv_1", "telefono": "+54 9 11 1111-1111", "url": "http://test/1", "abierto": "", "enviado": ""},
            # 2. Matching, not sent, but card opened -> should be listed WITH 👀
            {"id": "g2", "nombre": "AbiertoPorOtro", "apellido": "Dos", "dequien": "Celia Amigos", "invitacion_id": "inv_2", "telefono": "+54 9 11 2222-2222", "url": "http://test/2", "abierto": "si", "enviado": ""},
            # 3. Already sent (enviado='si') -> must be excluded
            {"id": "g3", "nombre": "YaEnviado", "apellido": "Tres", "dequien": "Celia Amigos", "invitacion_id": "inv_3", "telefono": "+54 9 11 3333-3333", "url": "http://test/3", "abierto": "", "enviado": "si"},
            # 4. No phone -> must be excluded
            {"id": "g4", "nombre": "SinTel", "apellido": "Cuatro", "dequien": "Celia Amigos", "invitacion_id": "inv_4", "telefono": "", "url": "http://test/4", "abierto": "", "enviado": ""},
        ]

        # A. /send without argument -> asks for "de quien" with inline options
        with patch("telegram_bot.send_message") as mock_send:
            telegram_bot._handle_send_command(12345, "", mock_tbl)
            self.assertTrue(mock_send.called)
            called_kwargs = mock_send.call_args[1]
            markup = called_kwargs.get("reply_markup") or {}
            self.assertIn("inline_keyboard", markup)
            buttons = markup["inline_keyboard"]
            self.assertTrue(any("Celia Amigos (2)" in btn["text"] for row in buttons for btn in row))

        # B. /send with argument -> lists only non-sent with /send/<phone> URL
        with patch("telegram_bot._send_chunked_messages") as mock_chunked:
            telegram_bot._handle_send_command(12345, "Celia Amigos", mock_tbl)
            self.assertTrue(mock_chunked.called)
            items = mock_chunked.call_args[0][2]
            # 2 pending guests (sorted alphabetically: AbiertoPorOtro Dos, then Pendiente Uno) + 1 legend item
            self.assertGreaterEqual(len(items), 2)
            self.assertIn("/send/5491122222222?id=g2", items[0])
            self.assertIn("AbiertoPorOtro Dos", items[0])
            self.assertIn("👀", items[0])

            self.assertIn("/send/5491111111111?id=g1", items[1])
            self.assertIn("Pendiente Uno", items[1])
            self.assertNotIn("👀", items[1])
            self.assertIn("👀 = tarjeta ya abierta", items[-1])

        # C. callback_query update -> executes send command
        with patch("telegram_bot._handle_send_command") as mock_handle_send, \
             patch("telegram_bot.call_telegram_api") as mock_api:
            update = {
                "callback_query": {
                    "id": "cq_test_1",
                    "data": "send:Celia Amigos",
                    "message": {"chat": {"id": 12345}}
                }
            }
            with patch("telegram_bot.is_subscribed", return_value=True):
                telegram_bot._handle_update(update, mock_tbl)
                mock_api.assert_called_with("answerCallbackQuery", {"callback_query_id": "cq_test_1"})
                mock_handle_send.assert_called_once_with(12345, "Celia Amigos", mock_tbl)

    def test_endpoint_send_redirect_and_mark_recipient(self):
        from app import app
        guests = [
            {
                "id": "rec_juan",
                "invitacion_id": "fam_perez",
                "nombre": "Juan",
                "apellido": "Perez",
                "telefono": "+54 9 11 1234-5678",
                "url": "http://nos.vamos.acas.ar/i/fam_perez_123",
                "whatsapp": "https://wa.me/5491112345678?text=http%3A%2F%2Fnos.vamos.acas.ar%2Fi%2Ffam_perez_123",
                "enviado": ""
            },
            {
                "id": "rec_pedro",
                "invitacion_id": "fam_perez",
                "nombre": "Pedro",
                "apellido": "Perez",
                "telefono": "+54 9 11 9876-5432",
                "url": "http://nos.vamos.acas.ar/i/fam_perez_123",
                "whatsapp": "https://wa.me/5491198765432?text=http%3A%2F%2Fnos.vamos.acas.ar%2Fi%2Ffam_perez_123",
                "enviado": ""
            }
        ]

        with patch("app.table.get_all", return_value=guests), \
             patch("app.table.update_record") as mock_update:
            with app.test_client() as client:
                # 1. Human browser requests /send/<phone> -> marks Juan as enviado and redirects to WA
                res = client.get(
                    "/send/5491112345678",
                    headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}
                )
                self.assertEqual(res.status_code, 302)
                self.assertTrue(res.headers.get("Location").startswith("https://wa.me/5491112345678?text="))
                # Only Juan is updated, NOT Pedro or the whole invitation
                mock_update.assert_called_once_with("rec_juan", {"enviado": "si"})

                # 2. Crawler request -> must NOT mark recipient as enviado
                mock_update.reset_mock()
                res_crawler = client.get(
                    "/send/5491198765432",
                    headers={"User-Agent": "WhatsApp/2.21.12.21 A"}
                )
                self.assertEqual(res_crawler.status_code, 302)
                self.assertTrue(res_crawler.headers.get("Location").startswith("https://wa.me/5491198765432?text="))
                mock_update.assert_not_called()

    def test_panel_duplicate_slide(self):
        from app import app
        auth_headers = get_panel_auth_headers("ari", "gato")

        sample_slides = [
            {"id": "slide1", "title": "Intro", "template": "slides/custom.html", "elements": [{"id": "el1", "type": "text", "content": "Hola"}]},
            {"id": "slide2", "title": "Cronograma", "template": "slides/custom.html", "elements": [{"id": "el2", "type": "text", "content": "18:00"}]},
        ]

        with patch("app.load_slides", return_value=sample_slides), \
             patch("app.save_slides") as mock_save:
            with app.test_client() as client:
                # 1. Unauthenticated request
                self.assertEqual(client.post("/panel/slide/slide2/duplicate").status_code, 401)

                # 2. Duplicate slide2
                res = client.post("/panel/slide/slide2/duplicate", headers=auth_headers)
                self.assertEqual(res.status_code, 200)
                data = res.get_json()
                self.assertTrue(data["ok"])
                copied = data["slide"]
                self.assertEqual(copied["id"], "slide2_copia")
                self.assertEqual(copied["title"], "Cronograma (copia)")
                # Element IDs must be regenerated
                self.assertNotEqual(copied["elements"][0]["id"], "el2")
                # save_slides must be called with the new slide inserted after slide2
                mock_save.assert_called_once()
                saved_slides = mock_save.call_args[0][0]
                self.assertEqual(len(saved_slides), 3)
                self.assertEqual([s["id"] for s in saved_slides], ["slide1", "slide2", "slide2_copia"])

    def test_baile_audience_slide_filtering_and_rsvp_context(self):
        from app import app, get_guest_context

        slides_config = [
            {"id": "s_all", "title": "Portada", "template": "slides/custom.html", "target": "all", "elements": []},
            {"id": "s_cena", "title": "Cronograma Cena", "template": "slides/custom.html", "target": "cena", "elements": []},
            {"id": "s_baile", "title": "Cronograma Baile", "template": "slides/custom.html", "target": "baile", "elements": []},
            {"id": "s_res_baile", "title": "Reserva Baile", "template": "slides/custom.html", "target": ["reserva", "baile"], "elements": []},
            {"id": "s_res_cena", "title": "Reserva Cena", "template": "slides/custom.html", "target": ["reserva", "cena"], "elements": []},
        ]

        # Case 1: Guest with tipo="Baile" and nivel="Reserva"
        baile_guests = [
            {"id": "b1", "invitacion_id": "amigos_baile", "nombre": "Lucas", "apellido": "Gomez", "tipo": "Baile", "nivel": "Reserva", "montotarjeta": "45000"}
        ]
        with patch("app.table.get_by_invitacion", return_value=baile_guests), \
             patch("app.load_slides", return_value=slides_config):
            ctx_baile = get_guest_context("amigos_baile")
            self.assertIsNotNone(ctx_baile)
            self.assertTrue(ctx_baile["is_baile"])
            self.assertEqual(ctx_baile["event_type"], "baile")
            active_ids = [s["id"] for s in ctx_baile["active_slides"]]
            self.assertIn("s_all", active_ids)
            self.assertIn("s_baile", active_ids)
            self.assertIn("s_res_baile", active_ids)
            self.assertNotIn("s_cena", active_ids)
            self.assertNotIn("s_res_cena", active_ids)

        # Case 2: Guest with tipo="Cena" and nivel="Reserva"
        cena_guests = [
            {"id": "c1", "invitacion_id": "familia_cena", "nombre": "Maria", "apellido": "Perez", "tipo": "Cena", "nivel": "Reserva", "montotarjeta": "105000"}
        ]
        with patch("app.table.get_by_invitacion", return_value=cena_guests), \
             patch("app.load_slides", return_value=slides_config):
            ctx_cena = get_guest_context("familia_cena")
            self.assertIsNotNone(ctx_cena)
            self.assertFalse(ctx_cena["is_baile"])
            self.assertEqual(ctx_cena["event_type"], "cena")
            active_ids = [s["id"] for s in ctx_cena["active_slides"]]
            self.assertIn("s_all", active_ids)
            self.assertIn("s_cena", active_ids)
            self.assertIn("s_res_cena", active_ids)
            self.assertNotIn("s_baile", active_ids)
            self.assertNotIn("s_res_baile", active_ids)

        # Case 3: Mixed group with Cena and Baile guests -> should be considered "cena"
        mixed_guests = [
            {"id": "m1", "invitacion_id": "pareja_mixta_tipo", "nombre": "Juan", "apellido": "Perez", "tipo": "Cena", "nivel": "Reserva", "montotarjeta": "105000"},
            {"id": "m2", "invitacion_id": "pareja_mixta_tipo", "nombre": "Clara", "apellido": "Gomez", "tipo": "Baile", "nivel": "Reserva", "montotarjeta": "45000"}
        ]
        with patch("app.table.get_by_invitacion", return_value=mixed_guests), \
             patch("app.load_slides", return_value=slides_config):
            ctx_mixed = get_guest_context("pareja_mixta_tipo")
            self.assertIsNotNone(ctx_mixed)
            self.assertFalse(ctx_mixed["is_baile"])
            self.assertEqual(ctx_mixed["event_type"], "cena")
            active_ids = [s["id"] for s in ctx_mixed["active_slides"]]
            self.assertIn("s_all", active_ids)
            self.assertIn("s_cena", active_ids)
            self.assertIn("s_res_cena", active_ids)
            self.assertNotIn("s_baile", active_ids)
            self.assertNotIn("s_res_baile", active_ids)

    def test_multiple_comprobantes_upload_and_limit(self):
        import io
        import tempfile
        import app as app_module
        from sheets import compute_check_code

        guests = [
            {"id": "g1", "invitacion_id": "pareja_comp", "nombre": "Juan", "apellido": "Perez", "montotarjeta": "50000", "comprobante": ""},
            {"id": "g2", "invitacion_id": "pareja_comp", "nombre": "Ana", "apellido": "Gomez", "montotarjeta": "50000", "comprobante": ""},
        ]
        token = f"pareja_comp_{compute_check_code('pareja_comp')}"
        client = app_module.app.test_client()

        def fake_update(gid, payload):
            for g in guests:
                if g["id"] == gid and "comprobante" in payload:
                    g["comprobante"] = payload["comprobante"]

        with tempfile.TemporaryDirectory() as tmp_comp_dir, \
             patch.object(app_module, "COMPROBANTES_DIR", tmp_comp_dir), \
             patch("app.table.get_by_invitacion", side_effect=lambda slug: guests if slug == "pareja_comp" else []), \
             patch("app.table.update_record", side_effect=fake_update), \
             patch("telegram_bot.notify_comprobante_uploaded"):

            # 1st upload -> 200 OK
            res1 = client.post(
                f"/{token}/comprobante",
                data={"file": (io.BytesIO(b"pdf1"), "pago1.pdf")},
                content_type="multipart/form-data",
            )
            self.assertEqual(res1.status_code, 200)
            d1 = res1.get_json()
            self.assertTrue(d1["ok"])
            self.assertEqual(len(d1["urls"]), 1)
            self.assertEqual(d1["max_comprobantes"], 2)

            # 2nd upload -> 200 OK, both URLs preserved with newline
            res2 = client.post(
                f"/{token}/comprobante",
                data={"file": (io.BytesIO(b"img2"), "pago2.jpg")},
                content_type="multipart/form-data",
            )
            self.assertEqual(res2.status_code, 200)
            d2 = res2.get_json()
            self.assertTrue(d2["ok"])
            self.assertEqual(len(d2["urls"]), 2)
            self.assertEqual(guests[0]["comprobante"], "\n".join(d2["urls"]))
            self.assertEqual(guests[1]["comprobante"], "\n".join(d2["urls"]))

            # 3rd upload -> 400 limit reached
            res3 = client.post(
                f"/{token}/comprobante",
                data={"file": (io.BytesIO(b"img3"), "pago3.png")},
                content_type="multipart/form-data",
            )
            self.assertEqual(res3.status_code, 400)
            d3 = res3.get_json()
            self.assertFalse(d3["ok"])
            self.assertIn("máximo", d3["error"].lower())

            # SSR context exposes existing_comprobantes list and max_comprobantes
            with patch("app.load_slides", return_value=[]):
                ctx = app_module.get_guest_context("pareja_comp")
                self.assertEqual(ctx["existing_comprobantes"], d2["urls"])
                self.assertEqual(ctx["max_comprobantes"], 2)

    def test_recordatorio_redirect_marks_column_and_ignores_crawler(self):
        import json
        import tempfile
        import app as app_module
        guest = {
            "id": "rec_g1",
            "invitacion_id": "fam_test",
            "nombre": "Ana",
            "apellido": "Perez",
            "telefono": "+54 9 11 1234-5678",
            "url": "https://boda.test/fam_test_123456",
            "recordatorios": "",
        }
        updated_calls = []

        def fake_update(gid, fields):
            updated_calls.append((gid, fields))
            guest.update(fields)

        with tempfile.TemporaryDirectory() as tmpdir:
            rec_file = os.path.join(tmpdir, "recordatorios.json")
            with open(rec_file, "w", encoding="utf-8") as f:
                json.dump({"sin_confirmar": {"message": "Hola {nombre}: {link}", "slide": "rsvp"}}, f)

            client = app_module.app.test_client()
            with patch.dict(os.environ, {"RECORDATORIOS_FILE": rec_file}), \
                 patch.object(app_module.table, "get_all", return_value=[guest]), \
                 patch.object(app_module.table, "update_record", side_effect=fake_update):
                # Crawler preview should NOT mark recordatorios
                res_bot = client.get("/r/sin_confirmar/rec_g1", headers={"User-Agent": "WhatsApp/2.23"})
                self.assertEqual(res_bot.status_code, 302)
                self.assertEqual(updated_calls, [])

                # Real user click marks recordatorios and redirects with rendered message + #rsvp
                res_user = client.get("/r/sin_confirmar/rec_g1", headers={"User-Agent": "Mozilla/5.0"})
                self.assertEqual(res_user.status_code, 302)
                self.assertEqual(guest["recordatorios"], "sin_confirmar")
                loc = res_user.headers.get("Location", "")
                self.assertTrue(loc.startswith("https://wa.me/5491112345678?text="))
                self.assertIn("Hola+Ana", loc)
                self.assertIn("%23rsvp", loc)

    def test_stats2_token_auth_and_cookie(self):
        import app as app_module
        from sheets import generate_stats2_token
        client = app_module.app.test_client()

        # Without auth -> 401
        res_unauth = client.get("/panel/stats2")
        self.assertEqual(res_unauth.status_code, 401)

        # Invalid token -> 401
        res_bad = client.get("/panel/stats2?token=9999999999_deadbeef")
        self.assertEqual(res_bad.status_code, 401)

        # Valid token -> 200 + sets panel_token cookie for subsequent refresh calls
        tok = generate_stats2_token()
        with patch.object(app_module.table, "get_all", return_value=[]):
            res_ok = client.get(f"/panel/stats2?token={tok}&format=json")
            self.assertEqual(res_ok.status_code, 200)
            self.assertIn("panel_token=", res_ok.headers.get("Set-Cookie", ""))

            res_refresh = client.post("/panel/stats2/refresh")
            self.assertEqual(res_refresh.status_code, 200)

    def test_slide_target_con_pendientes(self):
        import app as app_module
        from sheets import generate_invitation_url
        slides = [
            {"id": "s_all", "enabled": True, "target": "all", "template": "slides/custom.html", "elements": []},
            {"id": "s_pend", "enabled": True, "target": "con_pendientes", "template": "slides/custom.html", "elements": []},
        ]
        guests_with_pending = [
            {"id": "1", "invitacion_id": "fam_p", "nombre": "Ana", "confirmacion": "si", "nivel": "Invitado"},
            {"id": "2", "invitacion_id": "fam_p", "nombre": "Luis", "confirmacion": "", "nivel": "Invitado"},
        ]
        guests_all_answered = [
            {"id": "1", "invitacion_id": "fam_p", "nombre": "Ana", "confirmacion": "si", "nivel": "Invitado"},
            {"id": "2", "invitacion_id": "fam_p", "nombre": "Luis", "confirmacion": "no", "nivel": "Invitado"},
        ]
        token = generate_invitation_url("fam_p").rsplit("/", 1)[-1]
        client = app_module.app.test_client()
        with patch("app.load_slides", return_value=slides), \
             patch.object(app_module.table, "mark_opened", return_value=1), \
             patch("telegram_bot.notify_invitation_opened"):
            with patch.object(app_module.table, "get_by_invitacion", return_value=guests_with_pending):
                html1 = client.get(f"/{token}").get_data(as_text=True)
                self.assertIn('data-slide-id="s_pend"', html1)
                self.assertIn('data-require-pending="true"', html1)
                self.assertNotIn('data-slide-id="s_pend"  data-require-pending="true" data-duration="7000"\n     data-video-loop="false"\n     style="display: none;"', html1)

            with patch.object(app_module.table, "get_by_invitacion", return_value=guests_all_answered):
                html2 = client.get(f"/{token}").get_data(as_text=True)
                self.assertIn('data-slide-id="s_pend"', html2)
                self.assertIn('data-require-pending="true"', html2)
                # When pending_count == 0, SSR hides s_pend via display: none;
                self.assertRegex(html2, r'data-slide-id="s_pend"[^>]*style="display:\s*none;"')

    def test_update_invitado_requires_name_lastname_menu_for_si(self):
        import app as app_module
        client = app_module.app.test_client()
        existing = {"id": "g1", "invitacion_id": "fam_v", "nombre": "Ana", "apellido": "", "pa": ""}

        with patch.object(app_module.table, "get_by_id", return_value=existing), \
             patch.object(app_module.table, "get_by_invitacion", return_value=[existing]), \
             patch.object(app_module.table, "update_record") as mock_upd:
            # Missing apellido and menu -> 400
            r1 = client.put("/invitados/g1", json={"nombre": "Ana", "apellido": "", "confirmacion": "si", "pa": ""})
            self.assertEqual(r1.status_code, 400)
            mock_upd.assert_not_called()

            # Missing menu -> 400
            r2 = client.put("/invitados/g1", json={"nombre": "Ana", "apellido": "Perez", "confirmacion": "si", "pa": ""})
            self.assertEqual(r2.status_code, 400)
            mock_upd.assert_not_called()

            # Missing nombre -> 400 (e.g. unnamed companion trying to confirm)
            with patch.object(app_module.table, "get_by_id", return_value={"id": "g1", "invitacion_id": "fam_v", "nombre": "", "apellido": "", "pa": ""}):
                r3 = client.put("/invitados/g1", json={"nombre": "", "apellido": "Perez", "confirmacion": "si", "pa": "general"})
                self.assertEqual(r3.status_code, 400)
                mock_upd.assert_not_called()

            # Confirmacion="no" without menu -> 200 OK
            mock_upd.return_value = {"id": "g1", "invitacion_id": "fam_v", "confirmacion": "no"}
            r4 = client.put("/invitados/g1", json={"nombre": "Ana", "apellido": "", "confirmacion": "no", "pa": ""})
            self.assertEqual(r4.status_code, 200)

            # Complete nombre + apellido + menu with confirmacion="si" -> 200 OK
            mock_upd.return_value = {"id": "g1", "invitacion_id": "fam_v", "nombre": "Ana", "apellido": "Perez", "pa": "vegano", "confirmacion": "si"}
            r5 = client.put("/invitados/g1", json={"nombre": "Ana", "apellido": "Perez", "confirmacion": "si", "pa": "vegano"})
            self.assertEqual(r5.status_code, 200)

    def test_save_slides_tracks_spotify_link(self):
        import tempfile, json
        import app as app_module
        with tempfile.TemporaryDirectory() as tmpdir:
            slides_path = os.path.join(tmpdir, "slides.json")
            slides_data = [{
                "id": "musica",
                "elements": [{"type": "sticker", "url": "https://open.spotify.com/playlist/abc?pt=deadbeef1234"}]
            }]
            with patch.object(app_module, "SLIDES_JSON_PATH", slides_path), \
                 patch("telegram_bot.track_spotify_link") as mock_track:
                app_module.save_slides(slides_data)
                mock_track.assert_called_once_with("https://open.spotify.com/playlist/abc?pt=deadbeef1234")


if __name__ == "__main__":
    unittest.main()

