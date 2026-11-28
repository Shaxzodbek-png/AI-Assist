# /risk <balans> <risk%> <SL pips/punkt> [instrument] [narx=...] - lot va pul riski KODDA (model emas).
# Formula: risk_puli = balans * risk% / 100
#          pip_qiymati (1 lot) = contract * pip              (quote = USD)
#                              = contract * pip / narx       (base = USD, narx kerak)
#          lot = risk_puli / (SL * pip_qiymati)  -> lot qadamiga PASTGA yaxlitlanadi (risk oshmasin)
import json
import math
import os
import re

INSTRUMENTS_FILE = os.path.join(os.path.dirname(__file__), "instruments.json")
LOT_STEP = 0.01
MIN_LOT = 0.01
MAX_RISK_PCT = 10
USAGE = ("Format: /risk <balans> <risk%> <SL pips/punkt> <instrument> [narx=...]\n"
         "Masalan: /risk 1000 1 20 EURUSD  |  /risk 5000 0.5 150 XAUUSD  |  /risk 2000 1 30 USDJPY narx=151.2")


def load_instruments(path=INSTRUMENTS_FILE):
    with open(path, encoding="utf-8") as f:
        return {k.upper(): v for k, v in json.load(f).items() if not k.startswith("_")}


def _num(s):
    return float(s.replace(",", ".").rstrip("%$"))


def parse(args):
    """'1000 1 20 EURUSD narx=1.08' -> dict yoki ValueError (tushunarli matn bilan)."""
    parts = args.split()
    price = None
    rest = []
    for p in parts:
        m = re.fullmatch(r"(?:narx|price)=([\d.,]+)", p, re.I)
        if m:
            price = _num(m.group(1))
        else:
            rest.append(p)
    if len(rest) < 3:
        raise ValueError(USAGE)
    try:
        balance, risk_pct, sl = _num(rest[0]), _num(rest[1]), _num(rest[2])
    except ValueError:
        raise ValueError("Balans, risk% va SL raqam bo'lishi kerak.\n" + USAGE)
    instrument = rest[3].upper().replace("/", "") if len(rest) > 3 else None
    return {"balance": balance, "risk_pct": risk_pct, "sl": sl, "instrument": instrument, "price": price}


def calculate(balance, risk_pct, sl, instrument, price=None, table=None):
    """Natija matni. Noto'g'ri yoki noma'lum holatda ValueError (taxmin qilinmaydi)."""
    if balance <= 0 or sl <= 0 or risk_pct <= 0:
        raise ValueError("Balans, risk% va SL musbat bo'lishi kerak.")
    if not instrument:
        raise ValueError("Qaysi instrument? Masalan: /risk 1000 1 20 EURUSD (taxmin qilmayman).")
    table = table if table is not None else load_instruments()
    spec = table.get(instrument)
    if not spec:
        raise ValueError(f"{instrument} jadvalda yo'q - taxmin qilmayman. Uni "
                         f"modules/trading/instruments.json ga qo'shing (contract, pip, base, quote) "
                         f"yoki bor instrumentlardan birini yozing: {', '.join(sorted(table))}")
    contract, pip = float(spec["contract"]), float(spec["pip"])
    if spec.get("quote") == "USD":
        pip_value = contract * pip
        pv_formula = f"{contract:g} × {pip:g} = {pip_value:g}$"
    elif spec.get("base") == "USD":
        if not price:
            raise ValueError(f"{instrument} uchun pip qiymati narxga bog'liq. Joriy narxni yozing: "
                             f"/risk {balance:g} {risk_pct:g} {sl:g} {instrument} narx=...")
        pip_value = contract * pip / price
        pv_formula = f"{contract:g} × {pip:g} / {price:g} = {pip_value:.4f}$"
    else:
        raise ValueError(f"{instrument} kross juftlik (USD yo'q): hisob uchun kurs kerak, hozircha qo'llab-quvvatlanmaydi.")

    risk_money = balance * risk_pct / 100
    raw_lot = risk_money / (sl * pip_value)
    lot = math.floor(raw_lot / LOT_STEP + 1e-9) * LOT_STEP
    lines = [f"📐 {instrument}: balans {balance:g}$, risk {risk_pct:g}%, SL {sl:g} pip/punkt", ""]
    if lot < MIN_LOT:
        min_risk = MIN_LOT * sl * pip_value
        lines.append(f"⚠️ Hisoblangan lot {raw_lot:.4f} - minimal lotdan ({MIN_LOT}) kichik. "
                     f"Minimal lot bilan risk {min_risk:.2f}$ ({min_risk / balance * 100:.2f}%) bo'ladi - "
                     f"bu siz belgilagandan ko'p. SL ni qisqartiring yoki savdoni o'tkazib yuboring.")
    else:
        actual = lot * sl * pip_value
        lines += [f"✅ Lot: {lot:.2f}",
                  f"Haqiqiy risk: {actual:.2f}$ ({actual / balance * 100:.2f}%)"]
    lines += ["", "Formula:",
              f"  risk puli = {balance:g} × {risk_pct:g}% = {risk_money:.2f}$",
              f"  1 lot uchun 1 pip qiymati = {pv_formula}",
              f"  lot = {risk_money:.2f} / ({sl:g} × {pip_value:.4g}) = {raw_lot:.4f} -> {LOT_STEP} qadamga pastga yaxlitlandi",
              "", "Taxminlar:",
              f"  - 1 lot = {contract:g} birlik, 1 pip/punkt = {pip:g} narx o'zgarishi"
              + (f" ({spec['izoh']})" if spec.get("izoh") else ""),
              "  - hisob valyutasi USD; spread, komissiya va svop hisobga olinmagan",
              "  - brokeringiz kontrakt hajmi boshqacha bo'lsa natija o'zgaradi (instruments.json)"]
    if risk_pct > 2:
        lines.append(f"⚠️ {risk_pct:g}% risk - odatiy 1-2% dan yuqori.")
    if risk_pct > MAX_RISK_PCT:
        lines.append("⚠️ Bu juda katta risk: bir necha zarar ketma-ketligi hisobni yo'q qilishi mumkin.")
    return "\n".join(lines)


def command(args):
    try:
        p = parse(args)
        return calculate(p["balance"], p["risk_pct"], p["sl"], p["instrument"], p["price"])
    except ValueError as e:
        return f"⚠️ {e}"
