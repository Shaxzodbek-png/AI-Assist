# Grafik skrinshot tahlili (gemma3 vision). Model faqat ko'ringanini JSON da beradi, KOD tekshiradi:
# narx o'qi o'qilmagan yoki darajasi ko'rinadigan oraliqdan tashqarida bo'lsa - olib tashlanadi;
# long/short mantig'i (SL/TP to'g'ri tomonda) tekshiriladi; R:R ni kod hisoblaydi.
import json
import re

from config import MODEL_VISION
from core import llm
from core.prompts import CHART_CHECK_PROMPT, CHART_PROMPT
from modules.trading.knowledge import with_disclaimer

RANGE_TOLERANCE = 0.05   # narx o'qi oralig'idan 5% chetga chiqish ruxsat
LOW_RR = 1.0
NOT_VISIBLE = "aniq ko'rinmayapti"


def _ask(system, user, b64):
    raw = "".join(llm.chat([{"role": "system", "content": system},
                            {"role": "user", "content": user, "images": [b64]}],
                           model=MODEL_VISION, fmt="json"))
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)


def is_chart(b64):
    """Rasm trading grafigimi. Model ishlamasa yoki noaniq bo'lsa - False (oddiy rasm tahliliga)."""
    try:
        return bool(_ask(CHART_CHECK_PROMPT, "Bu grafikmi?", b64).get("grafik"))
    except Exception:
        return False


def _f(x):
    try:
        v = float(str(x).replace(",", ".").replace(" ", ""))
        return v if v == v else None  # NaN emas
    except (TypeError, ValueError):
        return None


def price_range(d):
    r = d.get("narx_oraligi") or {}
    lo, hi = _f(r.get("min")), _f(r.get("max"))
    if r.get("korinadi") and lo is not None and hi is not None and lo < hi:
        return lo, hi
    return None


def in_range(price, rng):
    if price is None or rng is None:
        return False
    lo, hi = rng
    pad = (hi - lo) * RANGE_TOLERANCE
    return lo - pad <= price <= hi + pad


def validate_scenario(s, rng):
    """(ssenariy yoki None, sabab). R:R kodda hisoblanadi."""
    if not s or not s.get("bor"):
        return None, "aniq ssenariy yo'q"
    side = str(s.get("yonalish") or "").lower()
    entry, sl = _f(s.get("kirish")), _f(s.get("sl"))
    tps = [t for t in (_f(x) for x in (s.get("tp") or [])) if t is not None]
    if side not in ("long", "short"):
        return None, "yo'nalish noaniq"
    if entry is None or sl is None or not tps:
        return None, f"kirish/SL/TP narxlari {NOT_VISIBLE}"
    if rng is None:
        return None, f"narx o'qi {NOT_VISIBLE} - aniq darajalar berib bo'lmaydi"
    bad = [p for p in [entry, sl] + tps if not in_range(p, rng)]
    if bad:
        return None, f"darajalar grafikdagi narx oralig'idan tashqarida ({', '.join(f'{b:g}' for b in bad)}) - ishonchsiz"
    if side == "long" and not (sl < entry and all(t > entry for t in tps)):
        return None, "mantiq xato: long uchun SL kirishdan past, TP yuqori bo'lishi kerak"
    if side == "short" and not (sl > entry and all(t < entry for t in tps)):
        return None, "mantiq xato: short uchun SL kirishdan yuqori, TP past bo'lishi kerak"
    risk = abs(entry - sl)
    rr = [round(abs(t - entry) / risk, 2) for t in tps]
    return {"side": side, "entry": entry, "sl": sl, "tps": tps, "rr": rr,
            "confirm": str(s.get("tasdiq") or "").strip(), "cancel": str(s.get("bekor") or "").strip()}, "ok"


def _zone_line(z, rng):
    lo, hi = _f(z.get("dan")), _f(z.get("gacha"))
    tur, yon = z.get("tur") or "zona", z.get("yonalish") or ""
    if lo is not None and hi is not None and in_range(lo, rng) and in_range(hi, rng):
        where = f"{min(lo, hi):g} - {max(lo, hi):g}"
    elif lo is not None and in_range(lo, rng):
        where = f"{lo:g}"
    else:
        where = f"narxi {NOT_VISIBLE}"
    izoh = f" - {z['izoh']}" if z.get("izoh") else ""
    return f"• {tur} ({yon}): {where}{izoh}"


def format_analysis(d):
    rng = price_range(d)
    out = []
    seen = []
    for key, label in (("instrument", "Instrument"), ("taymfreym", "Taymfreym")):
        v = d.get(key) or {}
        seen.append(f"{label}: {v.get('qiymat')}" if v.get("korinadi") and v.get("qiymat") else f"{label}: {NOT_VISIBLE}")
    seen.append(f"Narx oralig'i: {rng[0]:g} - {rng[1]:g}" if rng else f"Narx o'qi: {NOT_VISIBLE}")
    out.append("1) Ko'rinayotgan narsalar\n" + "\n".join(f"• {s}" for s in seen))
    t = d.get("trend") or {}
    out.append(f"2) Trend: {t.get('yonalish') or 'noaniq'}" + (f" - {t['izoh']}" if t.get("izoh") else ""))
    st = [f"• {x.get('tur')} {x.get('yonalish') or ''}"
          + (f" ({_f(x.get('narx')):g})" if in_range(_f(x.get("narx")), rng) else "")
          + (f" - {x['izoh']}" if x.get("izoh") else "") for x in (d.get("struktura") or []) if isinstance(x, dict)]
    out.append("3) Struktura\n" + ("\n".join(st) if st else f"• BOS/CHoCH {NOT_VISIBLE}"))
    zs = [_zone_line(z, rng) for z in (d.get("zonalar") or []) if isinstance(z, dict)]
    out.append("4) Zonalar (OB / FVG / likvidlik)\n" + ("\n".join(zs) if zs else f"• {NOT_VISIBLE}"))
    pd = d.get("premium_discount") or {}
    out.append(f"5) Premium/discount: {pd.get('holat') or 'noaniq'}" + (f" - {pd['izoh']}" if pd.get("izoh") else ""))
    sc, why = validate_scenario(d.get("ssenariy"), rng)
    if sc:
        tp_txt = ", ".join(f"TP{i}: {tp:g} (R:R 1:{rr:g})" for i, (tp, rr) in enumerate(zip(sc["tps"], sc["rr"]), 1))
        lines = [f"6) Ssenariy: {sc['side'].upper()}",
                 f"• Kirish: {sc['entry']:g} | SL: {sc['sl']:g} (risk {abs(sc['entry'] - sc['sl']):g})",
                 f"• {tp_txt}  - R:R ni tizim hisobladi"]
        if min(sc["rr"]) < LOW_RR:
            lines.append(f"⚠️ R:R 1:{min(sc['rr']):g} - 1:1 dan past, bu savdo foydasiz bo'lishi mumkin")
        none = "ko'rsatilmagan"
        lines.append(f"7) Kirish sharti (tasdiq): {sc['confirm'] or none}")
        lines.append(f"   Bekor bo'ladi: {sc['cancel'] or none}")
        out.append("\n".join(lines))
    else:
        out.append(f"6) Ssenariy: yo'q - {why}.\n7) Kirishdan oldin struktura (BOS/CHoCH) va zona tasdig'ini kuting.")
    hidden = [str(x) for x in (d.get("korinmaydi") or []) if str(x).strip()]
    if hidden:
        out.append("ℹ️ Aniq ko'rinmagan: " + "; ".join(hidden[:5]))
    # model ba'zan arab/fors harflarini aralashtiradi ("siگنal") - olib tashlanadi
    text = re.sub(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]+", "", "\n\n".join(out))
    return with_disclaimer("📈 Grafik tahlili (SMC)\n\n" + text)


def analyze(b64, caption=""):
    """Grafik JSON -> kodda tekshirilgan matn. Model grafik emas desa None (oddiy rasm tahliliga)."""
    user = caption.strip() or "Grafikni tahlil qil."
    d = _ask(CHART_PROMPT, user, b64)
    if d.get("grafikmi") is False:
        return None
    return format_analysis(d)
