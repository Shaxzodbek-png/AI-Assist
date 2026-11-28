# Segmentlarni ~1200 belgilik bo'laklarga bo'lish (paragraf chegarasida, 150 belgi ustma-ust).
# Band/modda sarlavhalari aniqlanib joylashuvga qo'shiladi: "sahifa 3, 5.2-band".
import re

CHUNK_SIZE = 1200
OVERLAP = 150

BAND_RE = re.compile(
    r"^\s*(?:"
    r"(?P<num>\d{1,2}(?:\.\d{1,2}){0,3})[.)]\s+\S"                                   # 5. / 5.2. / 3)
    r"|(?P<num2>\d{1,2}(?:\.\d{1,2})*)\s*-\s*(?:band|modda|bo'lim)"                   # 5-band
    r"|(?:band|modda|bob|bo'lim|статья|пункт|раздел|article|section|§)\s*(?P<num3>\d{1,2}(?:\.\d{1,2})*)"
    r")", re.I | re.M)


def bands_in(text):
    out = []
    for m in BAND_RE.finditer(text.replace("’", "'").replace("ʻ", "'")):
        n = m.group("num") or m.group("num2") or m.group("num3")
        if n and n not in out:
            out.append(n)
    return out


def _loc(seg_loc, bands, carried):
    if bands:
        b = f"{bands[0]}-band" if len(bands) == 1 else f"{bands[0]}–{bands[-1]}-bandlar"
        return f"{seg_loc}, {b}"
    if carried:
        return f"{seg_loc}, {carried}-band"
    return seg_loc


def chunk(segments, size=CHUNK_SIZE, overlap=OVERLAP):
    """[{"idx", "loc", "text"}]. Bo'lak segment chegarasidan o'tmaydi (joylashuv aniq qolsin)."""
    chunks, carried = [], None
    for seg in segments:
        paras = [p for p in re.split(r"\n\s*\n|\n", seg["text"]) if p.strip()]
        buf = ""
        for p in paras:
            while len(p) > size:  # juda uzun paragraf
                head, p = p[:size], p[size - overlap:]
                buf = _flush(chunks, buf + ("\n" if buf else "") + head, seg["loc"], carried, overlap)
                carried = _last_band(chunks, carried)
            if buf and len(buf) + len(p) + 1 > size:
                buf = _flush(chunks, buf, seg["loc"], carried, overlap)
                carried = _last_band(chunks, carried)
            buf = (buf + "\n" + p) if buf else p
        if buf.strip():
            _flush(chunks, buf, seg["loc"], carried, 0)
            carried = _last_band(chunks, carried)
    for i, c in enumerate(chunks):
        c["idx"] = i
    return chunks


def _flush(chunks, text, seg_loc, carried, overlap):
    text = text.strip()
    if text:
        chunks.append({"loc": _loc(seg_loc, bands_in(text), carried), "text": text, "_bands": bands_in(text)})
    return text[-overlap:] if overlap else ""


def _last_band(chunks, carried):
    return chunks[-1]["_bands"][-1] if chunks and chunks[-1]["_bands"] else carried
