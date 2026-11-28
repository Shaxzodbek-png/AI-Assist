# Savdo roboti kodini tahlil qilish (.py / .mq4 / .mq5 / .mqh). Kod HECH QACHON ishga tushirilmaydi.
# 1) Kod tekshiruvi (regex, qator raqami bilan): SL/TP yo'q, qat'iy lot, martingale, repaint, lookahead ...
# 2) MODEL_CODE (qwen2.5:14b) kodni qator raqamlari bilan o'qiydi; katta fayl - bo'laklab (map-reduce).
# 3) Tanqidchi (C2) - javob sifatini tekshiradi.
import os
import re

from config import MODEL_CODE, MODEL_MAIN
from core import llm, verifier
from core.prompts import ROBOT_MAP_PROMPT, ROBOT_PROMPT
from modules.trading.knowledge import with_disclaimer

CODE_KINDS = {".py": "python", ".mq4": "mql4", ".mq5": "mql5", ".mqh": "mql5"}
MAX_CODE_BYTES = 300 * 1024
CHUNK_CHARS = 6000          # NUM_CTX=4096 ga sig'ishi uchun


class RobotError(Exception):
    pass


def lang_of(filename):
    return CODE_KINDS.get(os.path.splitext(filename or "")[1].lower())


def _lines(code, rx):
    return [i for i, line in enumerate(code.splitlines(), 1) if rx.search(line)]


def _split_args(s):
    """Funksiya argumentlarini yuqori darajadagi vergul bo'yicha ajratadi."""
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


def _calls(code, name):
    """[(qator, argumentlar)] - name( ... ) chaqiruvlari."""
    res = []
    for m in re.finditer(rf"\b{name}\s*\(", code):
        line = code.count("\n", 0, m.start()) + 1
        res.append((line, _split_args(code[m.end():])))
    return res


def _is_zero(a):
    return re.fullmatch(r"0(\.0*)?|NULL", (a or "").strip()) is not None


def static_checks(code, lang):
    """[(qator yoki None, xabar)] - avtomatik topilgan muammolar."""
    f = []
    has = lambda pat: re.search(pat, code, re.I) is not None  # noqa: E731
    if lang in ("mql4", "mql5"):
        for line, args in _calls(code, "OrderSend"):
            if lang == "mql4" and len(args) >= 7 and (_is_zero(args[5]) or _is_zero(args[6])):
                f.append((line, "OrderSend SL yoki TP = 0: himoyasiz savdo"))
        for name in ("Buy", "Sell"):
            for line, args in _calls(code, rf"(?:trade|m_trade|Trade)\s*\.\s*{name}"):
                if len(args) < 4 or _is_zero(args[3]):
                    f.append((line, f"trade.{name} SL siz (sl=0 yoki berilmagan)"))
        if lang == "mql5" and has(r"\bOrderSend\s*\(") and not has(r"\.\s*sl\s*="):
            f.append((None, "MqlTradeRequest da .sl belgilanmagan - SL yo'q"))
        if not has(r"AccountBalance|AccountEquity|AccountFreeMargin|ACCOUNT_BALANCE|ACCOUNT_EQUITY|ACCOUNT_MARGIN_FREE"):
            f.append((None, "Lot balans/equity'dan hisoblanmaydi (qat'iy lot) - risk foizi nazorat qilinmaydi"))
        for line in _lines(code, re.compile(r"(lot|volume)\w*\s*(\*=\s*\d|=\s*\w*(lot|volume)\w*\s*\*\s*[1-9])", re.I)):
            f.append((line, "Martingale belgisi: zarardan keyin lot ko'paytiriladi"))
        if has(r"martingale|grid"):
            f.append((None, "Martingale/grid strategiyasi - hisobni yo'qotish xavfi juda yuqori"))
        if not has(r"magic"):
            f.append((None, "Magic raqam yo'q - robot o'z savdolarini boshqalardan ajrata olmaydi"))
        if not has(r"SPREAD"):
            f.append((None, "Spread tekshiruvi yo'q - keng spreadda ham savdo ochadi"))
        if not has(r"OrdersTotal|PositionsTotal"):
            f.append((None, "Ochiq savdolar soni cheklanmagan"))
        if not has(r"daily|kunlik|drawdown|\bDD\b|MaxLoss|max_loss|AccountProfit|ACCOUNT_PROFIT"):
            f.append((None, "Kunlik zarar / drawdown chegarasi yo'q"))
        cur_bar = re.compile(r"\b(Close|Open|High|Low)\s*\[\s*0\s*\]|"
                             r"\bi(Close|Open|High|Low|MA|RSI|MACD|Bands|Stochastic|CCI|ATR|Custom)\s*\([^;]*,\s*0\s*\)")
        for line in _lines(code, cur_bar)[:5]:
            f.append((line, "Joriy (yopilmagan) bar qiymati - signal 'repaint' qilishi va backtestdan farq qilishi mumkin"))
    else:  # python
        for line in _lines(code, re.compile(r"\.shift\(\s*-\s*\d+"))[:5]:
            f.append((line, "shift(-n): kelajak ma'lumoti (lookahead) - backtest natijasi soxta yaxshi bo'ladi"))
        for line in _lines(code, re.compile(r"\[\s*\w+\s*\+\s*[1-9]\s*\]|\.iloc\[\s*\w+\s*\+\s*[1-9]"))[:5]:
            f.append((line, "Keyingi qator/bar ma'lumotiga murojaat - lookahead xavfi"))
        if has(r"\.fit\(") and not has(r"train_test_split|TimeSeriesSplit|walk.?forward|out.?of.?sample|test_size"):
            f.append((None, "Model butun ma'lumotda o'qitiladi, train/test bo'linmagan - overfitting/leakage"))
        for line in _lines(code, re.compile(r"GridSearchCV|RandomizedSearchCV|optuna|itertools\.product|\.optimize\("))[:3]:
            f.append((line, "Parametr optimizatsiyasi - out-of-sample tekshiruvsiz overfitting xavfi"))
        if has(r"backtest|Backtest|pnl|equity|returns") and not has(r"commission|fee|slippage|spread"):
            f.append((None, "Backtestda komissiya/spread/slippage hisobga olinmagan"))
        if not has(r"stop.?loss|\bsl\b|stop_price|StopLoss|\bstop\b"):
            f.append((None, "Stop-loss topilmadi"))
        if not has(r"risk|balance|equity|position.?siz|kelly"):
            f.append((None, "Pozitsiya hajmi risk/balansdan hisoblanmaydi"))
    return f


# Standart MQL4/MQL5 funksiyalari (eng ko'p ishlatiladiganlari). Javobda tilga olingan funksiya shu ro'yxatda
# ham, foydalanuvchi kodida ham bo'lmasa - to'qilgan bo'lishi mumkin deb ogohlantiriladi.
MQL_BUILTINS = set("""
AccountBalance AccountEquity AccountFreeMargin AccountMargin AccountProfit AccountLeverage AccountCurrency
AccountInfoDouble AccountInfoInteger AccountInfoString AccountNumber AccountFreeMarginCheck
OrderSend OrderClose OrderModify OrderDelete OrderSelect OrdersTotal OrdersHistoryTotal OrderType OrderLots
OrderOpenPrice OrderStopLoss OrderTakeProfit OrderProfit OrderMagicNumber OrderSymbol OrderTicket OrderCloseTime
OrderOpenTime OrderCommission OrderSwap OrderCloseBy OrderCalcMargin OrderCalcProfit OrderCheck OrderGetTicket
PositionsTotal PositionSelect PositionSelectByTicket PositionGetTicket PositionGetDouble PositionGetInteger
PositionGetString PositionGetSymbol HistorySelect HistoryDealsTotal HistoryDealGetTicket HistoryDealGetDouble
HistoryDealGetInteger HistoryOrdersTotal SymbolInfoDouble SymbolInfoInteger SymbolInfoString SymbolInfoTick
SymbolSelect MarketInfo NormalizeDouble MathAbs MathMax MathMin MathFloor MathCeil MathRound MathPow MathSqrt
MathLog MathRand MathSrand iMA iRSI iMACD iATR iBands iStochastic iCCI iADX iCustom iClose iOpen iHigh iLow
iTime iVolume iBars iBarShift iHighest iLowest CopyBuffer CopyClose CopyOpen CopyHigh CopyLow CopyTime CopyRates
IndicatorRelease ArraySetAsSeries ArrayResize ArraySize ArrayMaximum ArrayMinimum ArrayInitialize TimeCurrent
TimeLocal TimeGMT TimeDayOfWeek TimeHour TimeToString TimeToStruct StructToTime DayOfWeek Hour Minute Seconds
Print Comment Alert PrintFormat StringFormat DoubleToString IntegerToString StringToDouble GetLastError
ResetLastError RefreshRates IsTradeAllowed IsConnected IsTesting IsOptimization TerminalInfoInteger
MQLInfoInteger GlobalVariableGet GlobalVariableSet GlobalVariableCheck Sleep EventSetTimer EventKillTimer
OnInit OnDeinit OnTick OnTimer OnTrade OnTester OnChartEvent ObjectCreate ObjectDelete ObjectSet
ObjectSetInteger ObjectSetDouble ChartRedraw Buy Sell PositionClose PositionModify SetExpertMagicNumber
SetDeviationInPoints ResultRetcode ResultOrder Bid Ask Point Digits Period Symbol
""".split())
_FUNC_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]{2,})\(")  # "Lot (hajmi)" kabi matn - funksiya emas


def unknown_functions(answer, code):
    """Javobda tilga olingan, lekin standart MQL ro'yxatida ham, kodda ham yo'q funksiyalar."""
    defined = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", code))
    found = []
    for name in _FUNC_RE.findall(answer):
        if name not in MQL_BUILTINS and name not in defined and name not in found:
            found.append(name)
    return found


def _numbered(code, start=1):
    return "\n".join(f"{i:4d}| {line}" for i, line in enumerate(code.splitlines(), start))


def _chunks(code):
    lines, out, cur, start = code.splitlines(), [], [], 1
    for i, line in enumerate(lines, 1):
        cur.append(line)
        if sum(len(x) + 1 for x in cur) > CHUNK_CHARS:
            out.append((start, "\n".join(cur)))
            cur, start = [], i + 1
    if cur:
        out.append((start, "\n".join(cur)))
    return out


def _llm(system, user):
    err = None
    for m in (MODEL_CODE, MODEL_MAIN):  # qwen2.5:14b, ishlamasa gemma3
        try:
            out = "".join(llm.chat([{"role": "system", "content": system},
                                    {"role": "user", "content": user}], model=m)).strip()
            if out:
                return out
        except Exception as e:
            err = e
    raise RobotError(f"Model ishlamadi: {err}")


def review(path, filename, progress=lambda s: None, log=print):
    lang = lang_of(filename)
    if not lang:
        raise RobotError("Faqat .py, .mq4, .mq5, .mqh fayllar.")
    if os.path.getsize(path) > MAX_CODE_BYTES:
        raise RobotError(f"Kod fayli juda katta (chegara {MAX_CODE_BYTES // 1024} KB).")
    with open(path, "rb") as f:
        raw = f.read()
    code = None
    for enc in ("utf-8-sig", "utf-16", "cp1251"):  # MetaEditor ko'pincha UTF-16 da saqlaydi
        try:
            code = raw.decode(enc)
            if "\x00" not in code:
                break
        except UnicodeDecodeError:
            continue
    if not code or not code.strip():
        raise RobotError("Fayl bo'sh yoki o'qib bo'lmadi.")

    progress("🔍 kod tekshiruvi...")
    found = static_checks(code, lang)
    found_txt = "\n".join(f"- {'q.' + str(l) + ': ' if l else ''}{m}" for l, m in found) or "- topilmadi"
    chunks = _chunks(code)
    if len(chunks) == 1:
        body = f"TIL: {lang}\nKOD:\n{_numbered(code)}"
    else:
        notes = []
        for i, (start, part) in enumerate(chunks, 1):
            progress(f"🤖 kod o'qilyapti {i}/{len(chunks)} ({MODEL_CODE})")
            notes.append(_llm(ROBOT_MAP_PROMPT, f"TIL: {lang}\n{_numbered(part, start)}"))
        body = f"TIL: {lang}\nQISMLAR TAHLILI:\n" + "\n\n".join(notes)
    user = f"{body}\n\nAVTOMATIK TEKSHIRUV:\n{found_txt}"
    progress(f"🤖 yakuniy tahlil ({MODEL_CODE})...")
    answer = _llm(ROBOT_PROMPT, user)
    progress("🧐 tanqidchi...")
    answer, _ = verifier.review(f"{filename} savdo robotini tahlil qil", answer, found_txt, log=log,
                                regen=lambda fb: _llm(ROBOT_PROMPT, user + "\n\nTANQIDCHI ESLATMASI:\n" + fb))
    head = (f"🤖 Robot tahlili: {filename} ({lang}, {len(code.splitlines())} qator)\n\n"
            f"Avtomatik tekshiruv ({len(found)} ta):\n{found_txt}\n\n")
    tail = ""
    if lang in ("mql4", "mql5"):
        unknown = unknown_functions(answer, code)
        if unknown:
            tail += ("\n\n⚠️ Bu funksiyalar standart MQL ro'yxatida ham, kodingizda ham topilmadi - to'qilgan "
                     "bo'lishi mumkin, ishlatishdan oldin MQL hujjatlaridan tekshiring: "
                     + ", ".join(f"{n}()" for n in unknown[:8]))
    return with_disclaimer(head + answer + tail + "\n\nℹ️ Kod ishga tushirilmadi, faqat o'qildi.")
