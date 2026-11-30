# Sinov 1 tuzatishlari (A-H) avtomatik testlari: internet, Telegram va model kerak emas.
# Ishga tushirish: .venv\Scripts\python.exe -m unittest tests.test_fixes -v
import json
import os
import random
import tempfile
import time
import unittest
from unittest import mock

from core import router, owner_cmd, verifier as V, commitments
from userbot import style, guard, store


def fake_llm(reply):
    calls = []

    def _chat(messages, model=None, fmt=None):
        calls.append(messages)
        yield json.dumps(reply)
    _chat.calls = calls
    return _chat


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(store, "DB_PATH", os.path.join(self.tmp.name, "t.db"))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)


# ---------- A: qidiruv maxfiyligi ----------

class SearchPrivacyTests(unittest.TestCase):
    def decide(self, q, model_says):
        llm = fake_llm(model_says)
        with mock.patch("core.llm.chat", llm), mock.patch.object(router, "_known_names", return_value=["Anvar"]):
            return router.decide(q), llm.calls

    def test_personal_plan_not_searched(self):
        for q in ("yaxshi korishamiz bugun soat 20:00 da", "bugun soat 8 da boraman", "hozir kelaman"):
            d, calls = self.decide(q, {"qidiruv": True, "sorov": q})
            self.assertFalse(d["search"], q)
            self.assertEqual(calls, [], "model chaqirilmasligi kerak: " + q)

    def test_send_command_not_searched(self):
        d, calls = self.decide("unga habar yubor bugun soat 20 00 da korishamiz", {"qidiruv": True})
        self.assertFalse(d["search"])
        self.assertEqual(d["why"], "buyruq")

    def test_bugun_alone_does_not_force(self):
        d, _ = self.decide("bugun nima qilsam ekan?", {"qidiruv": False, "sorov": ""})
        self.assertFalse(d["search"])

    def test_real_info_question_forced(self):
        d, _ = self.decide("bugun dollar kursi qancha?", {"qidiruv": False, "sorov": "dollar kursi bugun"})
        self.assertTrue(d["search"])
        d, _ = self.decide("requests oxirgi versiyasi?", {"qidiruv": True, "sorov": "requests latest version"})
        self.assertTrue(d["search"])

    def test_query_scrubbed(self):
        d, _ = self.decide("Anvar +998 90 123 45 67 dollar kursi qancha?",
                           {"qidiruv": True, "sorov": "Anvar +998 90 123 45 67 dollar kursi"})
        self.assertTrue(d["search"])
        self.assertEqual(d["query"], "dollar kursi")

    def test_scrub_rules(self):
        self.assertEqual(router.scrub("@anvar a@b.uz 1000001 iphone 17 narxi 2026"), "iphone 17 narxi 2026")
        self.assertEqual(router.scrub("Anvar 5614", names=["Anvar Karimov"]), "")

    def test_model_personal_flag_blocks(self):
        d, _ = self.decide("Shahzodbek qachon keladi?", {"qidiruv": True, "sorov": "x", "shaxsiy": True})
        self.assertFalse(d["search"])


# ---------- B: buyruqlar ----------

class SendCommandTests(unittest.TestCase):
    def test_commands_parsed(self):
        cases = {
            "unga habar yubor bugun soat 20 00 da korishamiz": "bugun soat 20 00 da korishamiz",
            "ertaga boraman deb ayt": "ertaga boraman",
            "onasiga yoz: salom, yaxshimisiz": "salom, yaxshimisiz",
            "unga yoz hozir kelaman": "hozir kelaman",
            "yubor: 100$ ertaga beraman": "100$ ertaga beraman",
            "unga \"ok, kelishdik\" deb yoz": "ok, kelishdik",
            "javob ber unga mayli": "mayli",
        }
        for q, want in cases.items():
            self.assertEqual(owner_cmd.parse_send(q), want, q)

    def test_not_commands(self):
        for q in ("menga ayt dollar kursi qancha", "python kod yoz", "salom", "/qidir yubor",
                  "menga fayl yubor", "ertaga yozaman", "pul yuborildi"):
            self.assertIsNone(owner_cmd.parse_send(q), q)

    def test_question_detection(self):
        for q in ("dollar kursi qancha", "nima gap", "kelasanmi", "qachon?"):
            self.assertTrue(owner_cmd.is_question(q), q)
        for q in ("yaxshi korishamiz bugun soat 20:00 da", "mayli ertaga", "ok"):
            self.assertFalse(owner_cmd.is_question(q), q)


class LastNoticeTests(TempDB):
    def test_window(self):
        self.assertIsNone(store.last_notice(1800))
        store.set_last_notice(42, "Onasi", 7)
        d = store.last_notice(1800)
        self.assertEqual((d["contact_id"], d["name"]), (42, "Onasi"))
        self.assertIsNone(store.last_notice(1800, now=time.time() + 1801))


# ---------- C: tanqidchi ----------

class CriticTests(unittest.TestCase):
    def test_skips_chat_and_commands(self):
        long_ans = "Kechirasiz, adashganman. " * 20 + "Soat 20:00 da."
        for q in ("unga habar yubor bugun soat 20 00 da korishamiz", "yaxshi korishamiz bugun soat 20:00 da",
                  "qalaysan", "rahmat"):
            self.assertFalse(V.should_review(q, long_ans), q)

    def test_long_chat_not_reviewed_but_code_is(self):
        self.assertFalse(V.should_review("menga maslahat ber, kayfiyatim yo'q", "Yaxshi gap. " * 40))
        self.assertTrue(V.should_review("bash skript yoz", "```bash\necho hi\n```"))
        self.assertTrue(V.should_review("Python 3.13 qachon chiqdi?", "Python 3.13 2024-yil oktabrda chiqqan, bu rasmiy sana."))

    def test_broken_word_detected(self):
        self.assertEqual(V.broken_words("Bu so'rav yuborildi", "Bu so'rov yuborildi"), ["so'rov -> so'rav"])
        self.assertEqual(V.broken_words("uyga boraman", "uyda turaman"), [])  # qo'shimcha - normal

    def test_worse_rewrite_rejected(self):
        orig = "Sizning so'rovingiz bo'yicha javob: docker konteynerni ishga tushirish uchun docker run buyrug'i ishlatiladi."
        bad = "Sizning so'ravingiz bo'yicha javob: docker konteynerni ishga tushirish uchun docker run buyrug'i ishlatiladi."
        clean = {"tuzatishlar": [], "shubhali": [], "xavfli": [], "mos": False, "yetishmaydi": "", "til_jiddiy_buzilgan": False}
        llm = fake_llm(clean)
        with mock.patch.object(V, "exists_pypi", return_value=True):
            out, meta = V.review("docker nima?", orig, regen=lambda fb: bad, llm=llm, log=lambda s: None)
        self.assertTrue(out.startswith(orig))
        self.assertFalse(meta["rewritten"])
        self.assertIn("buzilgan so'z", meta["rewrite_rejected"])
        self.assertNotIn("🔁", out)


# ---------- D: uslub qatlami ----------

class AlwaysAbbr(random.Random):
    def random(self):
        return 0.0


class StyleTests(unittest.TestCase):
    def styled(self, text):
        cfg = {**style.DEFAULT, "qisqartmalar": {"hozir": "hoz", "soat": "s", "da": "d", "dollar": "$"}}
        with mock.patch.object(style, "load", return_value=cfg):
            return style.style_reply(text, rnd=AlwaysAbbr())

    def test_numbers_and_tokens_untouched(self):
        for t, must in [("bugun soat 20:00 da", "20:00"), ("bugun soat 20 00 da", "20 00"), ("narxi 100$", "100$"),
                        ("havola https://ex.com/a_b?x=1 ko'ring", "https://ex.com/a_b?x=1"), ("kod 5614", "5614"),
                        ("@anvar_99 ga yozing", "@anvar_99"), ("summa 1.500.000 so'm", "1.500.000")]:
            self.assertIn(must, " ".join(self.styled(t)), t)

    def test_acronym_not_lowercased(self):
        self.assertEqual(style.finish("USD kursi oshdi."), "USD kursi oshdi")
        self.assertEqual(style.finish("BTC 100$"), "BTC 100$")
        self.assertEqual(style.finish("Salom."), "salom")
        self.assertEqual(style.finish("https://Ex.com"), "https://Ex.com")
        self.assertEqual(style.finish("@Anvar keldi"), "@Anvar keldi")

    def test_apostrophes_kept_in_url(self):
        self.assertIn("https://ex.com/it's", " ".join(style.style_reply("qara https://ex.com/it's", rnd=random.Random(1))))


# ---------- E: va'dalar ----------

class CommitmentTests(TempDB):
    CAND = {"text": "20:00 da uchrashish", "due": "2026-11-26", "due_time": "20:00", "accuracy": "aniq", "phrase": "bugun soat 20:00"}

    def test_duplicate_by_slot_merged_into_contact(self):
        sent = []
        send = lambda text, buttons: sent.append(text) or 1  # noqa: E731
        c1 = commitments.propose(dict(self.CAND, text="Soat 20:00 da uchrashish"), None, None, "b62", "x", send)
        c2 = commitments.propose(self.CAND, 1000001, "Onasi", "tg:1:2", "y", send)
        self.assertIsNotNone(c1)
        self.assertIsNone(c2)
        self.assertEqual(len(sent), 1)
        row = store._run("SELECT contact_id, contact_name FROM commitment_candidates WHERE id = ?", (c1,), "one")
        self.assertEqual((row["contact_id"], row["contact_name"]), (1000001, "Onasi"))

    def test_other_contact_same_slot_not_merged(self):
        send = lambda text, buttons: 1  # noqa: E731
        self.assertIsNotNone(commitments.propose(self.CAND, 1, "A", "r1", "x", send))
        self.assertIsNotNone(commitments.propose(dict(self.CAND, text="Boshqa ish"), 2, "B", "r2", "y", send))

    def test_date_change_does_not_save(self):
        cid = commitments.propose(self.CAND, 1, "A", "r1", "x", lambda t, b: 1)
        ok, msg = commitments.set_candidate_date(cid, "ertaga soat 15")
        self.assertTrue(ok)
        self.assertIn("To'g'rimi?", msg)
        self.assertNotIn("Saqlandi", msg)
        self.assertEqual(store._run("SELECT COUNT(*) n FROM commitments", fetch="one")["n"], 0)
        self.assertIsNotNone(commitments.confirm(cid))  # faqat tugmadan keyin

    def test_existing_duplicates_merged(self):
        for cid, name in ((None, None), (5, "Onasi")):
            store._run("INSERT INTO commitments (contact_id, contact_name, text, due, due_time, accuracy, status, "
                       "created_at) VALUES (?, ?, 'u', '2026-11-26', '20:00', 'aniq', 'kutilmoqda', ?)",
                       (cid, name, time.time()))
        self.assertEqual(commitments.merge_duplicates(), 1)
        rows = store._run("SELECT contact_id FROM commitments WHERE status = 'kutilmoqda'", fetch="all")
        self.assertEqual([r["contact_id"] for r in rows], [5])


# ---------- F, G, H, 9: userbot javoblari ----------

class GuardTests(unittest.TestCase):
    def test_smalltalk(self):
        for t, kind in [("Aloo", "greet"), ("salom", "greet"), ("Assalomu alaykum, yaxshimisiz?", "greet"),
                        ("nma qlyabsz", "doing"), ("nima qilyapsiz?", "doing"), ("Qayerdasiz?", "where"),
                        ("qayerdasan", "where")]:
            self.assertEqual(guard.smalltalk_kind(t), kind, t)
        for t in ("100$ berib tur", "ertaga soat 5 da uchrashamizmi?", "loyiha bo'yicha gaplashmoqchi edim"):
            self.assertIsNone(guard.smalltalk_kind(t), t)

    def test_decision_kind(self):
        self.assertEqual(guard.decision_kind("100$ berib turolasanmi"), "pul")
        self.assertEqual(guard.decision_kind("500 ming so'm kerak edi"), "pul")
        self.assertEqual(guard.decision_kind("ertaga soat 20:00 da ko'rishamizmi?"), "uchrashuv")
        self.assertEqual(guard.decision_kind("rozimisiz?"), "ha-yoq")
        self.assertIsNone(guard.decision_kind("Aloo"))
        self.assertIsNone(guard.decision_kind("yaxshimisiz"))

    def test_claims_found(self):
        for r in ("hozir yo'qman, ko'rib aytaman", "ishlarim bor", "uydaman", "yo'ldaman hozir", "bandman",
                  "keyn yozaman", "ishxonadaman", "kitob o'qiyapman"):
            self.assertTrue(guard.claims(r), r)
        for r in ("tinchlik, o'zingda nma gap?", "yaxshi, rahmat", "tushunyapman", "salom!"):
            self.assertEqual(guard.claims(r), [], r)

    def test_sanitize_replaces_claim(self):
        out, why = guard.sanitize("Hozir yo'qman, ko'rib aytaman", "where", "siz", [], rnd=random.Random(0))
        self.assertIn(out, guard.NEUTRAL["where"]["siz"])
        self.assertIn("da'vo", why)

    def test_sanitize_avoids_repeat(self):
        recent = ["o'zingiz qayerdasiz?"]
        out, why = guard.sanitize("o'zingiz qayerdasiz?", "where", "siz", recent, rnd=random.Random(0))
        self.assertEqual(why, "takror")
        self.assertNotEqual(out, "o'zingiz qayerdasiz?")

    def test_holds_have_no_promises(self):
        with mock.patch.object(style, "load", return_value={**style.DEFAULT, "kutish": [
                "hoz bandman, keyn yozaman", "bir kor-chi", "oylab koray keyn yozaman", "hoz aniq emas keyn aytaman"]}):
            hs = style.holds()
        self.assertIn("bir kor-chi", hs)
        self.assertIn("keyn aniqlashtraman", hs)
        for h in hs:
            self.assertFalse(style.is_promise_hold(h), h)

    def test_hold_limit_and_no_repeat(self):
        opts = ["bir ko'ray-chi", "hozir aniq ayta olmayman", "keyn aniqlashtraman"]
        h1 = guard.pick_hold(opts, None, 0, [], rnd=random.Random(1))
        h2 = guard.pick_hold(opts, h1, 1, [h1], rnd=random.Random(1))
        self.assertNotEqual(h1, h2)
        self.assertIsNone(guard.pick_hold(opts, h2, 2, [h1, h2]))

    def test_clarify_question(self):
        q = guard.clarify_question("pul", "sen", "hozir yo'qman, keyin aytaman", [], has_amount=True, rnd=random.Random(0))
        self.assertIn(q, guard.CLARIFY["pul"]["sen"])
        self.assertFalse(q.startswith("qancha"))  # summa aytilgan - qayta so'ralmaydi
        self.assertEqual(guard.clarify_question("uchrashuv", "siz", "Qanday masalada edi?", []), "Qanday masalada edi?")


class UserbotFlowTests(TempDB):
    """userbot.main.process: Telegram va model soxta, ketma-ket suhbat."""
    CID = 555

    def setUp(self):
        super().setUp()
        import asyncio
        from userbot import main as M
        self.M, self.asyncio = M, asyncio
        self.sent, self.notices = [], []
        client = mock.Mock()

        async def send_message(chat_id, text):
            self.sent.append(text)
        client.send_message = send_message

        async def web_context(text):
            return "", [], ""

        async def no_commit(*a, **k):
            return None

        def notify(text, buttons=None):
            self.notices.append(text)
            return 100 + len(self.notices)
        for target, value in [("client", client), ("USERBOT_DELAY", (0, 0)), ("PART_DELAY", (0, 0)),
                              ("USERBOT_MODE", "hammaga"), ("web_context", web_context),
                              ("check_commitment", no_commit), ("notify_owner", notify)]:
            p = mock.patch.object(M, target, value)
            p.start()
            self.addCleanup(p.stop)
        for p in (mock.patch.object(M.control, "is_paused", return_value=False),
                  mock.patch.object(M.control, "find_keyword", return_value=None),
                  mock.patch.object(M.logfile, "write"),
                  mock.patch.object(M.style, "load", return_value=dict(style.DEFAULT, qisqartma_ehtimoli=0))):
            p.start()
            self.addCleanup(p.stop)
        store.ensure_contact(self.CID, "Anvar", None)
        store.update_contact(self.CID, relation="do'st", relation_asked=1)

    def say(self, text, **model):
        a = {"_model": "fake", "_secs": 0.0, "reply": "", "needs_owner": False, "topic": "", "amount": "",
             "clear": False, "purpose": "noaniq", "urgency": "o'rta", "important": False, "opinion": "",
             "variants": [], "tips": [], "rating": "0"}
        a.update(model)
        self.sent.clear()
        self.notices.clear()
        self.M._pending[self.CID] = [text]
        sender = mock.Mock(first_name="Anvar", last_name=None, username=None)
        with mock.patch.object(self.M, "converse", return_value=a):
            self.asyncio.run(self.M.process(self.CID, sender))
        return " | ".join(self.sent)

    def test_aloo_natural_no_hold(self):
        out = self.say("Aloo", reply="hoz bandman, keyn yozaman", needs_owner=True)
        self.assertTrue(out)
        self.assertFalse(guard.claims(out), out)
        self.assertNotIn("kor-chi", out)
        self.assertEqual(self.notices, [])  # oddiy gap - hisobot yo'q

    def test_where_deflected(self):
        out = self.say("Qayerdasan?", reply="uydaman")
        self.assertIn(out, [style.strip_apos(x) for x in guard.NEUTRAL["where"]["sen"]])

    def test_money_clarify_then_hold_then_limit(self):
        out1 = self.say("100$ berib tur", reply="mayli, beraman", amount="100$")
        self.assertIn(out1, [style.strip_apos(x) for x in guard.CLARIFY["pul"]["sen"]])
        self.assertEqual(self.notices, [])  # hali hisobot yo'q - maqsad aniqlanmoqda

        out2 = self.say("telefon olishga", reply="tushundim", clear=True, purpose="telefon uchun 100$ qarz")
        self.assertIn(out2, [style.strip_apos(h) for h in style.holds()])
        self.assertEqual(len(self.notices), 1)
        self.assertIn("Aniq javobingiz kerak", self.notices[0])

        out3 = self.say("berasanmi?", reply="ha beraman")
        self.assertIn(out3, [style.strip_apos(h) for h in style.holds()])
        self.assertNotEqual(out2, out3)  # bir xil kutish ketma-ket yo'q

        out4 = self.say("pul kerak edi", reply="xo'p")
        self.assertEqual(out4, "")  # 2 ta kutishdan keyin odamga yozilmaydi
        self.assertTrue(any("Kutish javoblari tugadi" in n for n in self.notices))
        self.assertEqual(store.last_notice(1800)["contact_id"], self.CID)

    # --- 2-bosqich: ikki qadamli suhbat, qayta yozish, nozik mavzular ---
    def test_claim_rewritten_by_model_not_template(self):
        seen = []
        def regen(fb):
            seen.append(fb)
            return "tinch, o'zing qayerdasan?"
        out = self.say("Qayerdasan?", reply="uydaman", _regen=regen)
        self.assertEqual(out, "tinch, ozing qayerdasan?")
        self.assertTrue(seen and "bilmaysan" in seen[0])

    def test_model_sensitive_goes_to_owner_only(self):
        out = self.say("ahvolim yomon, gaplashishim kerak", sensitive=True, sensitive_why="kasallik")
        self.assertEqual(out, "")
        self.assertTrue(any("muhim shaxsiy" in n for n in self.notices))

    def test_sensitive_word_goes_to_owner_only(self):
        adv = {"_model": "fake", "_secs": 0.0, "purpose": "onasi kasal", "urgency": "yuqori",
               "opinion": "o'zingiz qo'ng'iroq qiling", "variants": ["hozir telefon qilaman"], "tips": []}
        with mock.patch.object(self.M, "red_advice", return_value=adv):
            out = self.say("onam kasal bo'lib qoldi")
        self.assertEqual(out, "")
        self.assertTrue(any("muhim shaxsiy: kasal" in n for n in self.notices))

    def test_new_message_during_generation_drops_stale_reply(self):
        a = {"_model": "fake", "_secs": 0.0, "reply": "salom, nma gap?", "needs_owner": False, "topic": "",
             "amount": "", "clear": False, "purpose": "noaniq", "urgency": "o'rta", "important": False,
             "opinion": "", "variants": [], "tips": [], "rating": "0"}
        def slow_converse(c, extra=""):
            self.M._pending[self.CID] = ["qayerdasan"]  # model ishlayotganda odam yana yozdi
            return a
        self.M._pending[self.CID] = ["salom"]
        sender = mock.Mock(first_name="Anvar", last_name=None, username=None)
        with mock.patch.object(self.M, "converse", side_effect=slow_converse):
            self.asyncio.run(self.M.process(self.CID, sender))
        self.assertEqual(self.sent, [])          # eski javob ketmadi
        self.assertEqual(self.M._pending.pop(self.CID), ["qayerdasan"])  # navbatda turibdi


class TwoStepHelpersTests(unittest.TestCase):
    def test_clean_reply(self):
        from userbot.main import clean_reply
        self.assertEqual(clean_reply('Shahzodbek: "salom, nma gap?"'), "salom, nma gap?")
        self.assertEqual(clean_reply("salom\nqalaysan\nuchinchi qator"), "salom qalaysan")

    def test_sensitive_word(self):
        self.assertEqual(guard.sensitive_word("dadam vafot etdi"), "vafot")
        for t in ("Aloo", "100$ berib tur", "sudak baliq", "olib qoldim"):
            self.assertIsNone(guard.sensitive_word(t), t)


if __name__ == "__main__":
    unittest.main()
