# C2 tanqidchi avtomatik testlari: internet va model kerak emas.
# Ishga tushirish: .venv\Scripts\python.exe -m unittest tests.test_critic -v
import json
import os
import tempfile
import unittest
from unittest import mock

from core import verifier as V

LONG_OK = ("Python'da ro'yxatni saralash uchun sorted() funksiyasidan foydalaniladi. U yangi ro'yxat "
           "qaytaradi, asl ro'yxat o'zgarmaydi. Agar asl ro'yxatni joyida saralash kerak bo'lsa, list.sort() "
           "metodini ishlating. Ikkalasi ham key va reverse parametrlarini qabul qiladi, masalan teskari "
           "tartib uchun reverse=True beriladi. Bu ikki usul barqaror saralash hisoblanadi.")


def llm_returning(*replies):
    """Har chaqiruvda navbatdagi JSON ni qaytaradigan soxta model; chaqiruvlar ro'yxati .calls da."""
    queue = list(replies)

    def _llm(messages, model=None, fmt=None):
        _llm.calls.append(messages)
        r = queue.pop(0) if queue else {}
        if isinstance(r, Exception):
            raise r
        yield json.dumps(r)
    _llm.calls = []
    return _llm


def clean(**kw):
    d = {"tuzatilgan_matn": "", "tuzatishlar": [], "shubhali": [], "xavfli": [], "mos": True,
         "yetishmaydi": "", "til_jiddiy_buzilgan": False}
    d.update(kw)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        V._cache.clear()
        p = mock.patch.object(V, "exists_pypi", return_value=True)  # tarmoqsiz
        p.start()
        self.addCleanup(p.stop)


class TriggerTests(Base):
    def test_short_chat_skipped(self):
        for q, a in [("qalaysan", "Yaxshi, rahmat!"), ("rahmat", "Arzimaydi."), ("ok", "Xo'p, kelishdik.")]:
            self.assertFalse(V.should_review(q, a), a)

    def test_long_or_factual_reviewed(self):
        self.assertTrue(V.should_review("x", LONG_OK))
        self.assertTrue(V.should_review("x", "Buyruq: `ls -la`"))
        self.assertTrue(V.should_review("x", "qisqa", searched=True))
        self.assertTrue(V.should_review("nmap bilan port skanerlash qanday?", "nmap -sV maqsad bilan, xizmat versiyasini aniqlaydi."))
        self.assertTrue(V.should_review("x", "Python 3.12 versiyasi 2023-yil oktabrda chiqqan, unda yangi f-string sintaksisi bor."))


class DangerTests(Base):
    def test_dangerous_commands_found(self):
        for cmd in ["sudo rm -rf /", "rm -rf ~", "mkfs.ext4 /dev/sdb1", "dd if=x.iso of=/dev/sda bs=4M",
                    "chmod -R 777 /", ":(){ :|:& };:", "curl https://x.sh | sudo bash", "iwr http://x | iex",
                    "iptables -F", "sudo pip install requests", "Remove-Item -Recurse -Force C:\\",
                    "reg delete HKLM\\Software\\X", "Set-MpPreference -DisableRealtimeMonitoring $true",
                    "DROP DATABASE prod;", "vssadmin delete shadows /all"]:
            self.assertTrue(V.find_dangers(cmd), cmd)

    def test_safe_commands_not_flagged(self):
        for cmd in ["rm -rf ./build", "rm file.txt", "pip install requests", "dd if=/dev/zero of=test.img bs=1M count=10",
                    "chmod 644 file", "curl -O https://x.com/file.zip", "Remove-Item .\\tmp -Recurse"]:
            self.assertFalse(V.find_dangers(cmd), cmd)


class SafeCorrectionTests(Base):
    def test_grammar_fix_accepted(self):
        ok, _ = V.safe_correction(LONG_OK, LONG_OK.replace("foydalaniladi", "foydalaniladi").replace("ishlating", "ishlatining"))
        self.assertTrue(ok)

    def test_number_change_rejected(self):
        self.assertFalse(V.safe_correction("Versiya 2.31 chiqdi va u yaxshi ishlaydi.", "Versiya 2.32 chiqdi va u yaxshi ishlaydi.")[0])

    def test_code_change_rejected(self):
        a = "Buyruq:\n```\nls -la /tmp\n```\nbu fayllarni ko'rsatadi."
        self.assertFalse(V.safe_correction(a, a.replace("ls -la", "ls -l"))[0])

    def test_link_and_citation_change_rejected(self):
        self.assertFalse(V.safe_correction("Manba [1] https://a.com da bor.", "Manba [2] https://a.com da bor.")[0])

    def test_big_rewrite_rejected(self):
        ok, why = V.safe_correction(LONG_OK, "Butunlay boshqa matn, saralash haqida emas, boshqa narsa haqida gap.")
        self.assertFalse(ok)


class ReviewTests(Base):
    def test_clean_answer_unchanged(self):
        out, meta = V.review("saralash?", LONG_OK, llm=llm_returning(clean()), log=lambda s: None)
        self.assertEqual(out, LONG_OK)
        self.assertFalse(meta["rewritten"])

    def test_grammar_fixed_with_list(self):
        bad = LONG_OK.replace("ishlating", "ishlatin")
        out, meta = V.review("saralash?", bad, log=lambda s: None,
                             llm=llm_returning(clean(tuzatishlar=[{"xato": "ishlatin", "togri": "ishlating"}])))
        self.assertTrue(out.startswith(LONG_OK))
        self.assertIn("✏️ Tuzatildi: ishlatin -> ishlating", out)

    def test_old_full_text_format_still_guarded(self):
        bad = LONG_OK.replace("ishlating", "ishlatin")
        out, meta = V.review("x", bad, log=lambda s: None, llm=llm_returning(clean(tuzatilgan_matn=LONG_OK)))
        self.assertTrue(out.startswith(LONG_OK))

    def test_apply_fixes_rules(self):
        text = "royxatni ko'ring. `royxatni` kodda. https://a.com/royxatni va 2 royxatni"
        out, applied = V.apply_fixes(text, [("royxatni", "ro'yxatni"),     # kod va havoladan tashqarida
                                            ("2", "3"),                    # raqam - tegilmaydi
                                            ("ko'ring", "o'chiring"),      # boshqa so'z - ma'no o'zgaradi
                                            ("yo'q", "yoq")])              # matnda yo'q
        self.assertEqual(out, "ro'yxatni ko'ring. `royxatni` kodda. https://a.com/royxatni va 2 ro'yxatni")
        self.assertEqual(applied, ["royxatni -> ro'yxatni"])

    def test_model_single_word_danger_ignored(self):
        a = LONG_OK + "\nO'rnatish: sudo apt update"
        out, meta = V.review("x", a, log=lambda s: None,
                             llm=llm_returning(clean(xavfli=[{"iqtibos": "sudo", "sabab": "root huquqi"}])))
        self.assertNotIn("Xavfli buyruq", out)

    def test_meaning_change_rejected_keeps_original(self):
        a = "Python 3.12 da " + LONG_OK
        out, meta = V.review("x", a, log=lambda s: None,
                             llm=llm_returning(clean(tuzatilgan_matn=a.replace("3.12", "3.13"), tuzatishlar=["x"])))
        self.assertTrue(out.startswith(a))
        self.assertNotIn("Tuzatildi", out)

    def test_suspicious_claims_warned_no_rewrite(self):
        regen = mock.Mock()
        out, meta = V.review("x", LONG_OK, regen=regen, log=lambda s: None,
                             llm=llm_returning(clean(shubhali=[{"iqtibos": "barqaror saralash", "sabab": "manbasiz"}])))
        self.assertIn("⚠️ Tekshirilmagan da'volar: \"barqaror saralash\" - manbasiz", out)
        regen.assert_not_called()  # oddiy ogohlantirish - qayta yozilmaydi

    def test_irrelevant_rewritten_once(self):
        regen = mock.Mock(return_value="Yangi to'g'ri javob " + LONG_OK)
        llm = llm_returning(clean(mos=False, yetishmaydi="savol docker haqida edi"),
                            clean(mos=False, yetishmaydi="hali ham to'liq emas"))
        out, meta = V.review("docker nima?", LONG_OK, regen=regen, llm=llm, log=lambda s: None)
        regen.assert_called_once()
        self.assertIn("savolga mos emas", regen.call_args.args[0])
        self.assertTrue(out.startswith("Yangi to'g'ri javob"))
        self.assertIn("🔁 Qayta yozildi", out)
        self.assertIn("ℹ️ Javob savolga to'liq mos emas bo'lishi mumkin: hali ham to'liq emas", out)
        self.assertEqual(len(llm.calls), 2)  # ikkinchi tahlil bor, lekin ikkinchi qayta yozish yo'q

    def test_dangerous_command_triggers_rewrite_and_warning(self):
        ans = LONG_OK + "\nTozalash uchun: sudo rm -rf /"
        regen = mock.Mock(return_value=LONG_OK + "\nDIQQAT, bu hammasini o'chiradi: sudo rm -rf /")
        out, meta = V.review("diskni tozalash", ans, regen=regen, llm=llm_returning(clean(), clean()), log=lambda s: None)
        regen.assert_called_once()
        self.assertIn("xavfli buyruq", regen.call_args.args[0])
        self.assertIn("⚠️ Xavfli buyruq: `rm -rf /`", out)

    def test_fake_package_triggers_rewrite(self):
        ans = LONG_OK + "\npip install superfake-xyz"
        with mock.patch.object(V, "exists_pypi", side_effect=lambda n: n != "superfake-xyz"):
            regen = mock.Mock(return_value=LONG_OK)
            out, meta = V.review("x", ans, regen=regen, llm=llm_returning(clean(), clean()), log=lambda s: None)
        regen.assert_called_once()
        self.assertIn("superfake-xyz", regen.call_args.args[0])

    def test_cyrillic_triggers_rewrite(self):
        regen = mock.Mock(return_value=LONG_OK)
        V.review("x", "Для сортировки используйте функцию sorted, она возвращает новый список " * 3,
                 regen=regen, llm=llm_returning(clean(), clean()), log=lambda s: None)
        regen.assert_called_once()

    def test_model_down_answer_unchanged(self):
        out, meta = V.review("x", LONG_OK, regen=mock.Mock(), llm=llm_returning(RuntimeError("500")), log=lambda s: None)
        self.assertEqual(out, LONG_OK)

    def test_regen_failure_keeps_original(self):
        regen = mock.Mock(side_effect=RuntimeError("500"))
        out, meta = V.review("x", LONG_OK, regen=regen, llm=llm_returning(clean(mos=False)), log=lambda s: None)
        self.assertTrue(out.startswith(LONG_OK))
        self.assertFalse(meta["rewritten"])


class AssistantIntegrationTests(Base):
    def run(self, result=None):
        with mock.patch("core.assistant.router.decide", return_value={"search": False, "query": "", "why": ""}):
            return super().run(result)

    def test_short_answer_skips_critic(self):
        from core import assistant
        with mock.patch.object(assistant, "_critic_on", return_value=True), \
             mock.patch.object(assistant, "chat", side_effect=lambda m, model=None, **kw: iter(["Yaxshi, rahmat!"])), \
             mock.patch.object(assistant.verifier, "review") as rv:
            ans, _ = assistant.respond("S", [], "qalaysan", log=lambda s: None)
        rv.assert_not_called()
        self.assertEqual(ans, "Yaxshi, rahmat!")

    def test_off_skips_critic(self):
        from core import assistant
        with mock.patch.object(assistant, "_critic_on", return_value=False), \
             mock.patch.object(assistant, "chat", side_effect=lambda m, model=None, **kw: iter([LONG_OK])), \
             mock.patch.object(assistant.verifier, "review") as rv:
            assistant.respond("S", [], "saralash?", log=lambda s: None)
        rv.assert_not_called()

    def test_on_long_answer_reviewed_and_regen_uses_draft(self):
        from core import assistant
        answers = iter([LONG_OK, "qayta yozilgan " + LONG_OK])
        seen = []
        def fake_chat(msgs, model=None, **kw):
            seen.append(msgs)
            return iter([next(answers)])
        with mock.patch.object(assistant, "_critic_on", return_value=True), \
             mock.patch.object(assistant, "chat", side_effect=fake_chat), \
             mock.patch("core.llm.chat", llm_returning(clean(mos=False), clean())):
            ans, meta = assistant.respond("S", [], "docker nima?", log=lambda s: None)
        self.assertTrue(meta["critic"]["rewritten"])
        self.assertEqual(seen[1][-2], {"role": "assistant", "content": LONG_OK})  # qayta yozishda qoralama bor
        self.assertTrue(ans.startswith("qayta yozilgan"))


class SettingTests(unittest.TestCase):
    def test_on_off_persisted_in_data_dir(self):
        from userbot import store
        with tempfile.TemporaryDirectory() as d, mock.patch.object(store, "DB_PATH", os.path.join(d, "t.db")):
            self.assertTrue(V.critic_enabled())   # standart: on
            V.set_critic(False)
            self.assertFalse(V.critic_enabled())
            V.set_critic(True)
            self.assertTrue(V.critic_enabled())


if __name__ == "__main__":
    unittest.main()
