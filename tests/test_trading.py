# C4 trading moduli avtomatik testlari: internet va model kerak emas.
# Ishga tushirish: .venv\Scripts\python.exe -m unittest tests.test_trading -v
import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

from modules.trading import risk, chart, robot, knowledge
from userbot import store


class RiskTests(unittest.TestCase):
    def test_eurusd(self):
        out = risk.command("1000 1 20 EURUSD")
        self.assertIn("✅ Lot: 0.05", out)
        self.assertIn("Haqiqiy risk: 10.00$ (1.00%)", out)
        self.assertIn("risk puli = 1000 × 1% = 10.00$", out)
        self.assertIn("100000 × 0.0001 = 10$", out)
        self.assertIn("spread, komissiya va svop hisobga olinmagan", out)

    def test_gold_rounds_down_never_exceeds_risk(self):
        out = risk.command("5000 0.5 150 xauusd")  # 25$ / (150 * 10$) = 0.0166 -> 0.01
        self.assertIn("✅ Lot: 0.01", out)
        self.assertIn("Haqiqiy risk: 15.00$ (0.30%)", out)

    def test_usd_base_needs_price(self):
        self.assertIn("narx=", risk.command("2000 1 30 USDJPY"))
        out = risk.command("2000 1 30 USDJPY narx=150")  # pip = 100000*0.01/150 = 6.667$
        self.assertIn("✅ Lot: 0.10", out)
        self.assertIn("/ 150 = 6.6667$", out)

    def test_unknown_or_missing_instrument_asks(self):
        out = risk.command("1000 1 20 SOMECOIN")
        self.assertIn("SOMECOIN jadvalda yo'q - taxmin qilmayman", out)
        self.assertNotIn("Lot:", out)
        self.assertIn("Qaysi instrument?", risk.command("1000 1 20"))

    def test_below_min_lot(self):
        out = risk.command("100 1 50 EURUSD")  # 1$ / 500$ = 0.002 lot
        self.assertIn("minimal lotdan (0.01) kichik", out)
        self.assertIn("5.00$ (5.00%)", out)

    def test_bad_input_and_high_risk_warning(self):
        self.assertIn("Format:", risk.command("abc"))
        self.assertIn("musbat", risk.command("1000 0 20 EURUSD"))
        self.assertIn("odatiy 1-2% dan yuqori", risk.command("1000 5 20 EURUSD"))

    def test_table_file_valid(self):
        t = risk.load_instruments()
        for k in ("EURUSD", "XAUUSD", "BTCUSD"):
            self.assertTrue({"contract", "pip", "base", "quote"} <= set(t[k]))


def chart_json(**over):
    d = {"grafikmi": True, "instrument": {"qiymat": "XAUUSD", "korinadi": True},
         "taymfreym": {"qiymat": "", "korinadi": False},
         "narx_oraligi": {"min": 2300, "max": 2400, "korinadi": True},
         "trend": {"yonalish": "yuqori", "izoh": "HH/HL"},
         "struktura": [{"tur": "BOS", "yonalish": "yuqori", "narx": 2380, "izoh": ""}],
         "zonalar": [{"tur": "OB", "yonalish": "bullish", "dan": 2340, "gacha": 2345, "izoh": "impuls oldidan"},
                     {"tur": "FVG", "yonalish": "bullish", "dan": 1900, "gacha": 1910, "izoh": ""}],
         "premium_discount": {"holat": "discount", "izoh": ""},
         "ssenariy": {"bor": True, "yonalish": "long", "kirish": 2345, "sl": 2335, "tp": [2365, 2390],
                      "tasdiq": "M15 da CHoCH", "bekor": "2335 ostida yopilish"},
         "korinmaydi": ["taymfreym"]}
    d.update(over)
    return d


class ChartTests(unittest.TestCase):
    RNG = (2300, 2400)

    def test_long_rr_computed_by_code(self):
        sc, why = chart.validate_scenario(chart_json()["ssenariy"], self.RNG)
        self.assertEqual(sc["rr"], [2.0, 4.5])

    def test_wrong_side_rejected(self):
        s = dict(chart_json()["ssenariy"], sl=2355)
        self.assertIn("mantiq xato", chart.validate_scenario(s, self.RNG)[1])
        s = dict(chart_json()["ssenariy"], yonalish="short")
        self.assertIn("short uchun", chart.validate_scenario(s, self.RNG)[1])

    def test_out_of_range_and_unreadable_axis_rejected(self):
        s = dict(chart_json()["ssenariy"], tp=[2900])
        self.assertIn("oralig'idan tashqarida", chart.validate_scenario(s, self.RNG)[1])
        self.assertIn("aniq ko'rinmayapti", chart.validate_scenario(chart_json()["ssenariy"], None)[1])
        self.assertIn("aniq ko'rinmayapti", chart.validate_scenario(dict(chart_json()["ssenariy"], kirish=None), self.RNG)[1])

    def test_format_full(self):
        out = chart.format_analysis(chart_json())
        self.assertIn("Instrument: XAUUSD", out)
        self.assertIn("Taymfreym: aniq ko'rinmayapti", out)
        self.assertIn("OB (bullish): 2340 - 2345", out)
        self.assertIn("FVG (bullish): narxi aniq ko'rinmayapti", out)  # 1900 oraliqdan tashqarida
        self.assertIn("TP1: 2365 (R:R 1:2)", out)
        self.assertIn("Bekor bo'ladi: 2335 ostida yopilish", out)
        self.assertTrue(out.endswith(knowledge.DISCLAIMER))

    def test_arabic_letters_removed(self):
        d = chart_json(trend={"yonalish": "yuqori", "izoh": "siگنallar kuchli"})
        out = chart.format_analysis(d)
        self.assertIn("siallar kuchli", out)
        self.assertNotRegex(out, "[؀-ۿ]")

    def test_no_axis_no_numbers(self):
        out = chart.format_analysis(chart_json(narx_oraligi={"min": None, "max": None, "korinadi": False}))
        self.assertIn("Narx o'qi: aniq ko'rinmayapti", out)
        self.assertIn("Ssenariy: yo'q", out)
        self.assertNotIn("2345", out)

    def test_low_rr_warning(self):
        d = chart_json(ssenariy=dict(chart_json()["ssenariy"], tp=[2350]))
        self.assertIn("1:1 dan past", chart.format_analysis(d))

    def test_model_says_not_chart_returns_none(self):
        fake = lambda m, model=None, fmt=None: iter([json.dumps({"grafikmi": False})])  # noqa: E731
        with mock.patch("core.llm.chat", fake):
            self.assertIsNone(chart.analyze("b64"))

    def test_is_chart_and_failure_is_false(self):
        with mock.patch("core.llm.chat", lambda m, model=None, fmt=None: iter(['{"grafik": true}'])):
            self.assertTrue(chart.is_chart("b64"))
        with mock.patch("core.llm.chat", side_effect=RuntimeError("500")):
            self.assertFalse(chart.is_chart("b64"))

    def test_vision_model_and_image_sent(self):
        calls = []
        def fake(m, model=None, fmt=None):
            calls.append((model, m[-1].get("images")))
            return iter([json.dumps(chart_json())])
        with mock.patch("core.llm.chat", fake):
            chart.analyze("QUJD", "kirish bormi?")
        self.assertEqual(calls[0], ("gemma3:12b", ["QUJD"]))


MQL4_BAD = """input double Lots = 0.1;
int start() {
   if (Close[0] > iMA(NULL,0,50,0,MODE_SMA,PRICE_CLOSE,0)) {
      OrderSend(Symbol(), OP_BUY, Lots, Ask, 3, 0, 0, "buy", 0, 0, clrGreen);
   }
   if (lastLoss) Lots *= 2;
   return 0;
}
"""
MQL5_BAD = "#include <Trade/Trade.mqh>\nCTrade trade;\nvoid OnTick(){\n  trade.Buy(0.1, _Symbol, ask, 0, 0);\n}\n"
MQL5_GOOD = """#include <Trade/Trade.mqh>
input long Magic = 123; input double MaxDailyLoss = 3;
CTrade trade;
void OnTick(){
  if (SymbolInfoInteger(_Symbol, SYMBOL_SPREAD) > 30) return;
  if (PositionsTotal() > 0) return;
  double bal = AccountInfoDouble(ACCOUNT_BALANCE);
  double lot = CalcLot(bal, 1.0, slPts);
  trade.Buy(lot, _Symbol, ask, ask - slPts*_Point, ask + 2*slPts*_Point);
}
"""
PY_BAD = """import pandas as pd
from sklearn.model_selection import GridSearchCV
df['target'] = df['close'].shift(-1) > df['close']
model.fit(df[features], df['target'])
gs = GridSearchCV(model, params)
equity = (df['signal'] * df['returns']).cumsum()
"""


class RobotStaticTests(unittest.TestCase):
    def msgs(self, code, lang):
        return [(l, m) for l, m in robot.static_checks(code, lang)]

    def test_mql4_bad(self):
        f = self.msgs(MQL4_BAD, "mql4")
        text = "\n".join(f"{l}:{m}" for l, m in f)
        self.assertIn("4:OrderSend SL yoki TP = 0", text)
        self.assertIn("6:Martingale belgisi", text)
        self.assertIn("3:Joriy (yopilmagan) bar", text)
        for s in ("qat'iy lot", "Magic raqam yo'q", "Spread tekshiruvi yo'q", "Kunlik zarar"):
            self.assertIn(s, text)

    def test_mql5_trade_buy_without_sl(self):
        self.assertIn((4, "trade.Buy SL siz (sl=0 yoki berilmagan)"), self.msgs(MQL5_BAD, "mql5"))

    def test_mql5_good_is_clean(self):
        self.assertEqual(self.msgs(MQL5_GOOD, "mql5"), [])

    def test_python_bad(self):
        text = "\n".join(f"{l}:{m}" for l, m in self.msgs(PY_BAD, "python"))
        self.assertIn("3:shift(-n): kelajak ma'lumoti", text)
        self.assertIn("train/test bo'linmagan", text)
        self.assertIn("5:Parametr optimizatsiyasi", text)
        self.assertIn("komissiya/spread/slippage", text)
        self.assertIn("Stop-loss topilmadi", text)

    def test_lang_of(self):
        self.assertEqual([robot.lang_of(n) for n in ("a.mq4", "B.MQ5", "x.mqh", "s.py", "x.pdf")],
                         ["mql4", "mql5", "mql5", "python", None])


class TmpDB(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        from memory import db as mdb
        self.ps = [mock.patch.object(store, "DB_PATH", os.path.join(self.dir, "t.db")),
                   mock.patch.object(mdb, "DB_PATH", os.path.join(self.dir, "t.db")),
                   mock.patch("core.verifier.exists_pypi", return_value=True)]
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def fake_code_model(calls):
    def fake(messages, model=None, fmt=None):
        sys_ = messages[0]["content"]
        calls.append((model, sys_))
        if "tanqidchisan" in sys_:
            return iter([json.dumps({"tuzatishlar": [], "shubhali": [], "xavfli": [], "mos": True,
                                     "yetishmaydi": "", "til_jiddiy_buzilgan": False})])
        if "qismi (qator" in sys_:
            return iter(["- q.4: SL yo'q"])
        return iter(["1) Strategiya mantiqi: MA ustida sotib oladi.\n2) Mantiq xatolari: q.4 SL=0.\n"
                     "3) Risk boshqaruvi: yo'q.\n4) Lookahead: q.3 Close[0].\n5) Yaxshilash.\n6) Backtest rejasi."])
    return fake


class RobotReviewTests(TmpDB):
    def test_review_uses_code_model_and_disclaimer(self):
        p = os.path.join(self.dir, "ea.mq4")
        with open(p, "w", encoding="utf-8") as f:
            f.write(MQL4_BAD)
        calls = []
        with mock.patch("core.llm.chat", fake_code_model(calls)):
            out = robot.review(p, "ea.mq4", log=lambda s: None)
        self.assertEqual(calls[0][0], "qwen2.5:14b")
        self.assertIn("q.4: OrderSend SL yoki TP = 0", out)
        self.assertIn("6) Backtest rejasi", out)
        self.assertIn("Kod ishga tushirilmadi", out)
        self.assertTrue(out.endswith(knowledge.DISCLAIMER))
        self.assertTrue(any("tanqidchisan" in s for _, s in calls))

    def test_invented_mql_function_flagged(self):
        code = MQL4_BAD + "\ndouble CalcLot(double b){ return 0.01; }\n"
        answer = ("AccountEquity() va CalcLot() ishlating, kunlik zarar uchun AccountMaxDrawdown() dan foydalaning. "
                  "Lot (hajm) balansdan hisoblansin.")
        self.assertEqual(robot.unknown_functions(answer, code), ["AccountMaxDrawdown"])

    def test_utf16_metaeditor_file(self):
        p = os.path.join(self.dir, "ea.mq5")
        with open(p, "w", encoding="utf-16") as f:
            f.write(MQL5_BAD)
        with mock.patch("core.llm.chat", fake_code_model([])):
            out = robot.review(p, "ea.mq5", log=lambda s: None)
        self.assertIn("trade.Buy SL siz", out)

    def test_large_file_chunked(self):
        p = os.path.join(self.dir, "big.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(PY_BAD + "\n".join(f"x{i} = {i}  # to'ldiruvchi qator" for i in range(800)))
        calls = []
        with mock.patch("core.llm.chat", fake_code_model(calls)):
            robot.review(p, "big.py", log=lambda s: None)
        self.assertGreater(sum("qismi (qator" in s for _, s in calls), 1)

    def test_limits(self):
        p = os.path.join(self.dir, "e.py")
        open(p, "w").close()
        with self.assertRaises(robot.RobotError):
            robot.review(p, "e.py")
        with mock.patch.object(robot, "MAX_CODE_BYTES", 1):
            with open(p, "w") as f:
                f.write("abc")
            with self.assertRaises(robot.RobotError):
                robot.review(p, "e.py")


class ModeTests(TmpDB):
    def test_mode_persisted(self):
        self.assertFalse(knowledge.is_on())
        knowledge.set_mode(True)
        self.assertTrue(knowledge.is_on())
        knowledge.set_mode(False)
        self.assertFalse(knowledge.is_on())

    def test_disclaimer_once(self):
        t = knowledge.with_disclaimer(knowledge.with_disclaimer("x"))
        self.assertEqual(t.count(knowledge.DISCLAIMER), 1)

    def test_assistant_trading_prompt_and_disclaimer(self):
        from core import assistant
        seen = []
        with mock.patch.object(assistant, "_critic_on", return_value=False), \
             mock.patch.object(assistant.router, "decide", return_value={"search": False, "query": "", "why": ""}), \
             mock.patch.object(assistant, "chat", side_effect=lambda m, model=None, **kw: (seen.append(m), iter(["FVG - bo'shliq."]))[1]):
            ans, _ = assistant.respond("S", [], "FVG nima?", trading=True, log=lambda s: None)
            ans2, _ = assistant.respond("S", [], "salom", trading=False, log=lambda s: None)
        self.assertIn("Fair Value Gap", seen[0][0]["content"])
        self.assertTrue(ans.endswith(knowledge.DISCLAIMER))
        self.assertNotIn(knowledge.DISCLAIMER, ans2)


class BotRoutingTests(TmpDB):
    def send_photo(self, is_chart, chart_result="📈 grafik javobi"):
        import telegram_bot.bot as tb
        from PIL import Image
        import io
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), "white").save(buf, format="PNG")
        m = types.SimpleNamespace(from_user=types.SimpleNamespace(id=tb.OWNER_ID), caption="kirish bormi?",
                                  chat=types.SimpleNamespace(id=1), document=None,
                                  photo=[types.SimpleNamespace(file_size=100, file_id="f")])
        sent = []
        with mock.patch.object(tb.docs, "INBOX", os.path.join(self.dir, "inbox")), \
             mock.patch.object(tb.bot, "get_file", return_value=types.SimpleNamespace(file_path="p")), \
             mock.patch.object(tb.bot, "download_file", return_value=buf.getvalue()), \
             mock.patch.object(tb.bot, "send_message", side_effect=lambda c, t, **k: (sent.append(t), types.SimpleNamespace(message_id=1))[1]), \
             mock.patch.object(tb.bot, "edit_message_text"), \
             mock.patch.object(tb.threading, "Thread", side_effect=lambda target, daemon: types.SimpleNamespace(start=target)), \
             mock.patch.object(tb.chart, "is_chart", return_value=is_chart) as ic, \
             mock.patch.object(tb.chart, "analyze", return_value=chart_result) as ca, \
             mock.patch.object(tb.docs, "analyze_image", return_value="🖼 oddiy rasm javobi") as ai:
            tb.on_file(m)
        return sent, ic, ca, ai

    def test_chart_goes_to_trading_only(self):
        sent, ic, ca, ai = self.send_photo(True)
        ca.assert_called_once()
        ai.assert_not_called()
        self.assertIn("📈 grafik javobi", sent)
        self.assertEqual(ca.call_args.args[1], "kirish bormi?")

    def test_non_chart_goes_to_image_only(self):
        sent, ic, ca, ai = self.send_photo(False)
        ca.assert_not_called()
        ai.assert_called_once()
        self.assertIn("🖼 oddiy rasm javobi", sent)

    def test_model_not_chart_falls_back_once(self):
        sent, ic, ca, ai = self.send_photo(True, chart_result=None)
        ai.assert_called_once()
        self.assertNotIn(None, sent)

    def test_code_file_goes_to_robot(self):
        import telegram_bot.bot as tb
        m = types.SimpleNamespace(from_user=types.SimpleNamespace(id=tb.OWNER_ID), caption=None, photo=None,
                                  chat=types.SimpleNamespace(id=1),
                                  document=types.SimpleNamespace(file_name="ea.mq5", file_size=200, file_id="f"))
        sent = []
        with mock.patch.object(tb.docs, "INBOX", os.path.join(self.dir, "inbox")), \
             mock.patch.object(tb.bot, "get_file", return_value=types.SimpleNamespace(file_path="p")), \
             mock.patch.object(tb.bot, "download_file", return_value=MQL5_BAD.encode()), \
             mock.patch.object(tb.bot, "send_message", side_effect=lambda c, t, **k: (sent.append(t), types.SimpleNamespace(message_id=1))[1]), \
             mock.patch.object(tb.bot, "edit_message_text"), \
             mock.patch.object(tb.threading, "Thread", side_effect=lambda target, daemon: types.SimpleNamespace(start=target)), \
             mock.patch("core.llm.chat", fake_code_model([])):
            tb.on_file(m)
        self.assertTrue(any("🤖 Robot tahlili: ea.mq5" in s for s in sent))
        self.assertEqual(os.listdir(os.path.join(self.dir, "inbox")), [])


if __name__ == "__main__":
    unittest.main()
