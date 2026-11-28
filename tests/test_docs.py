# C3 hujjat va rasm tahlili avtomatik testlari: internet va model kerak emas (model soxtalashtirilgan).
# Namuna fayllar (PDF, DOCX, PPTX, XLSX, CSV, TXT, rasm) kodda yaratiladi.
# Ishga tushirish: .venv\Scripts\python.exe -m unittest tests.test_docs -v
import json
import os
import shutil
import tempfile
import time
import types
import unittest
from unittest import mock

from modules.documents import extract as ex, chunker, tfidf, factcheck
from modules.documents import analyze as A
from userbot import store

CONTRACT = [
    "1. Umumiy qoidalar\nUshbu shartnoma Toshkent shahrida 05.12.2026 da tuzildi.\n"
    "Buyurtmachi: Anvar Karimov. Ijrochi: Radiuz MChJ.",
    "5. Shartnoma muddati\n5.1. Shartnoma 12 oy muddatga tuziladi.\n"
    "5.2. Muddat tugashidan 30 kun oldin ogohlantirilmasa, avtomatik uzaytiriladi.\n"
    "6. Tolov\n6.1. Shartnoma summasi 15 000 000 so'm.\n6.2. Kechikish uchun har kuni 0.5% jarima.",
]


def make_pdf(path, pages):
    """Matnli (yoki bo'sh = skaner) sahifalardan iborat kichik haqiqiy PDF."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        body = " ".join(f"({l.replace('(', '').replace(')', '')}) Tj T*" for l in text.split("\n")) if text else ""
        stream = f"BT /F1 11 Tf 50 750 Td 14 TL {body} ET" if text else ""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = "%PDF-1.4\n", []
    for k, o in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{k} 0 obj\n{o}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    with open(path, "wb") as f:
        f.write(out.encode("latin-1"))


class FakeModel:
    """core.llm.chat o'rniga: system prompt turiga qarab javob beradi, chaqiruvlarni yozib boradi."""
    def __init__(self, final_summary=None, qa=None, ocr=None, critic=None):
        self.calls = []
        self.final_summary = final_summary or (
            "1) Qisqa mazmun: Shartnoma 05.12.2026 da Anvar Karimov bilan tuzilgan, 12 oyga.\n"
            "2) Asosiy fikrlar: summa 15 000 000 so'm [sahifa 2, 6.1-band]; jarima 0.5% [sahifa 2, 6.2-band].\n"
            "3) Muhim joylar: avtomatik uzaytirish [sahifa 2, 5.2-band].\n4) Takliflarim: 5.2-bandni tekshiring.")
        self.qa = qa or "Muddat 12 oy [sahifa 2, 5.1-band]."
        self.ocr = ocr or "Skaner sahifa matni: tolov 99 000 so'm."
        self.critic = critic or {"tuzatishlar": [], "shubhali": [], "xavfli": [], "mos": True,
                                 "yetishmaydi": "", "til_jiddiy_buzilgan": False}

    def __call__(self, messages, model=None, fmt=None):
        sys_ = messages[0]["content"]
        self.calls.append({"system": sys_[:40], "model": model, "images": messages[-1].get("images"),
                           "user": messages[-1]["content"]})
        if "tanqidchisan" in sys_:
            out = json.dumps(self.critic)
        elif "sahifasining rasmi" in sys_:
            out = self.ocr
        elif "Rasmni tahlil" in sys_:
            out = "1) Rasmda qizil kvadrat.\n2) Oddiy shakl.\n3) Matn yo'q."
        elif "muharrir" in sys_:
            out = messages[-1]["content"].split("XULOSA:\n", 1)[1].replace("99 000 000", "15 000 000")
        elif sys_.startswith("Sen hujjat tahlilchisisan"):
            out = "- muhim fakt [sahifa 1]"
        elif "qismlarining qisqa xulosalari" in sys_:
            out = "- birlashtirilgan"
        elif "AYNAN shu 4 bo'lim" in sys_:
            out = self.final_summary
        elif "savolga javob beruvchisan" in sys_:
            out = self.qa
        else:
            out = "?"
        return iter([out])


class TmpDataDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        from memory import db as mdb
        self._patches = [mock.patch.object(store, "DB_PATH", os.path.join(self.dir, "t.db")),
                         mock.patch.object(mdb, "DB_PATH", os.path.join(self.dir, "t.db")),
                         mock.patch.object(A, "INBOX", os.path.join(self.dir, "inbox")),
                         mock.patch("core.verifier.exists_pypi", return_value=True)]
        for p in self._patches:
            p.start()
        A._INDEX.clear()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.dir, name)


class ExtractTests(TmpDataDir):
    def test_pdf_text_pages(self):
        make_pdf(self.path("a.pdf"), CONTRACT)
        d = ex.extract(self.path("a.pdf"), "pdf")
        self.assertEqual(d["pages"], 2)
        self.assertEqual([s["loc"] for s in d["segments"]], ["sahifa 1", "sahifa 2"])
        self.assertIn("15 000 000", d["segments"][1]["text"])
        self.assertEqual(d["scanned_pages"], [])

    def test_pdf_scanned_detected(self):
        make_pdf(self.path("s.pdf"), [CONTRACT[0], "", ""])
        d = ex.extract(self.path("s.pdf"), "pdf")
        self.assertEqual(d["scanned_pages"], [2, 3])

    def test_docx_paragraphs_and_table(self):
        from docx import Document
        doc = Document()
        for line in CONTRACT[1].split("\n"):
            doc.add_paragraph(line)
        t = doc.add_table(rows=2, cols=2)
        t.cell(0, 0).text, t.cell(0, 1).text = "Summa", "15 000 000"
        doc.save(self.path("a.docx"))
        d = ex.extract(self.path("a.docx"), "docx")
        text = "\n".join(s["text"] for s in d["segments"])
        self.assertIn("5.2. Muddat", text)
        self.assertIn("Summa | 15 000 000", text)

    def test_pptx_slides_and_notes(self):
        from pptx import Presentation
        prs = Presentation()
        for i, title in enumerate(["Reja", "Natija 42%"], 1):
            s = prs.slides.add_slide(prs.slide_layouts[1])
            s.shapes.title.text = title
            s.notes_slide.notes_text_frame.text = f"izoh {i}"
        prs.save(self.path("a.pptx"))
        d = ex.extract(self.path("a.pptx"), "pptx")
        self.assertEqual([s["loc"] for s in d["segments"]], ["slayd 1", "slayd 2"])
        self.assertIn("[izoh] izoh 2", d["segments"][1]["text"])

    def test_xlsx_sheets_rows_values(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Savdo"
        for i in range(1, 91):
            ws.append([f"tovar {i}", i * 10])
        ws["C1"] = "=B1*2"  # formula: qiymati yo'q (Excel'da hisoblanmagan) - xavfsiz o'qiladi
        wb.create_sheet("Xarajat").append(["ijara", 500])
        wb.save(self.path("a.xlsx"))
        d = ex.extract(self.path("a.xlsx"), "xlsx")
        locs = [s["loc"] for s in d["segments"]]
        self.assertEqual(locs[0], "varaq 'Savdo', qator 1-40")
        self.assertIn("varaq 'Xarajat', qator 1-1", locs)
        self.assertIn("tovar 90 | 900", d["segments"][2]["text"])

    def test_csv_semicolon_cp1251_and_txt(self):
        with open(self.path("a.csv"), "wb") as f:
            f.write("ism;summa\nАнвар;100\n".encode("cp1251"))
        d = ex.extract(self.path("a.csv"), "csv")
        self.assertIn("Анвар | 100", d["segments"][0]["text"])
        with open(self.path("a.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(f"qator {i}" for i in range(1, 51)))
        d = ex.extract(self.path("a.txt"), "txt")
        self.assertEqual([s["loc"] for s in d["segments"]], ["qator 1-40", "qator 41-50"])

    def test_kind_of(self):
        self.assertEqual([ex.kind_of(n) for n in ["A.PDF", "x.docx", "r.jpg", "v.exe", None]],
                         ["pdf", "docx", "image", None, None])


class ChunkTests(unittest.TestCase):
    def test_band_locators(self):
        segs = [{"text": CONTRACT[0], "loc": "sahifa 1"}, {"text": CONTRACT[1], "loc": "sahifa 2"}]
        chunks = chunker.chunk(segs, size=120, overlap=20)
        locs = [c["loc"] for c in chunks]
        self.assertTrue(any(l.startswith("sahifa 2, 5") for l in locs), locs)
        muddat = next(c for c in chunks if "avtomatik uzaytiriladi" in c["text"])
        self.assertIn("5.2", muddat["loc"])
        self.assertTrue(all(len(c["text"]) <= 140 for c in chunks))

    def test_band_patterns(self):
        self.assertEqual(chunker.bands_in("5-band. Muddat\n3) Tolov\nModda 7\nПункт 2.1 текст"), ["5", "3", "7", "2.1"])


class TfidfTests(unittest.TestCase):
    def test_finds_right_chunk_python_impl(self):
        docs = ["Ijrochi ishni sifatli bajaradi.", "Shartnoma muddati 12 oy, 5.1-band.", "Tolov summasi 15 mln."]
        s = tfidf.PyTfidf(docs).scores("shartnomaning muddati qaysi bandda?")
        self.assertEqual(max(range(3), key=lambda i: s[i]), 1)

    def test_index_falls_back_when_sklearn_blocked(self):
        with mock.patch.object(tfidf, "SkTfidf", side_effect=ImportError("DLL blocked")), \
             mock.patch.object(tfidf, "_SK_OK", None):
            self.assertIsInstance(tfidf.index(["a b", "c d"]), tfidf.PyTfidf)


class FactcheckTests(unittest.TestCase):
    DOC = "\n".join(CONTRACT)

    def test_correct_summary_passes(self):
        s = ("Shartnoma 5-dekabr 2026 da Anvar Karimov bilan tuzilgan [sahifa 1]. Summa 15000000 so'm, "
             "jarima 0,5%, muddat 12 oy, ogohlantirish 30 kun.")
        self.assertEqual(factcheck.check(s, self.DOC), [])

    def test_invented_values_found(self):
        s = "Summa 20 000 000 so'm, Sardor Aliyev imzolagan, 01.01.2027 da tugaydi."
        kinds = {k for k, _ in factcheck.check(s, self.DOC)}
        self.assertEqual(kinds, {"raqam", "ism", "sana"})

    def test_locators_and_list_numbers_ignored(self):
        self.assertEqual(factcheck.check("1) Asosiy [sahifa 47, 9.9-band] (sahifa 99) 2) Qisqa", self.DOC), [])

    def test_mark(self):
        s = factcheck.mark("Summa 20 000 000 so'm.", [("raqam", "20 000 000")])
        self.assertEqual(s, "Summa 20 000 000 (⚠️ hujjatda topilmadi) so'm.")


class PipelineTests(TmpDataDir):
    def run_file(self, model, name="a.pdf", pages=CONTRACT):
        make_pdf(self.path(name), pages)
        with mock.patch("core.llm.chat", model):
            return A.analyze_file(self.path(name), name, log=lambda s: None)

    def test_summary_four_sections_and_saved(self):
        model = FakeModel()
        res = self.run_file(model)
        self.assertEqual(res["more"], 0)
        for part in ("1) Qisqa mazmun", "2) Asosiy", "3) Muhim", "4) Takliflarim"):
            self.assertIn(part, res["summary"])
        self.assertNotIn("topilmadi", res["summary"])
        self.assertTrue(A.doc_chunks(res["doc_id"]))
        self.assertEqual(A.active_doc(), res["doc_id"])
        self.assertTrue(any("tanqidchisan" in c["system"] for c in model.calls))  # model tanqidchisi ishladi

    def test_wrong_number_fixed_by_code_check(self):
        model = FakeModel(final_summary="1) Qisqa mazmun: summa 99 000 000 so'm.\n2) Asosiy\n3) Muhim\n4) Takliflarim")
        res = self.run_file(model)
        self.assertIn("15 000 000", res["summary"])
        self.assertNotIn("99 000 000", res["summary"])
        self.assertTrue(any("muharrir" in c["system"] for c in model.calls))

    def test_unfixable_value_marked(self):
        model = FakeModel(final_summary="1) Qisqa mazmun: Sardor Aliyev imzolagan.\n2) Asosiy\n3) Muhim\n4) Takliflarim")
        res = self.run_file(model)
        self.assertIn("Sardor Aliyev (⚠️ hujjatda topilmadi)", res["summary"])
        self.assertIn("1 ta raqam/sana/ism hujjat matnida topilmadi", res["summary"])

    def test_long_document_map_reduce(self):
        model = FakeModel()
        pages = [CONTRACT[1] + "\n" + ("Qo'shimcha matn bandi. " * 120) for _ in range(12)]
        self.run_file(model, pages=pages)
        maps = [c for c in model.calls if c["system"].startswith("Sen hujjat tahlilchisisan")]
        self.assertGreater(len(maps), 5)

    def test_question_answer_with_locator(self):
        model = FakeModel()
        res = self.run_file(model)
        with mock.patch("core.llm.chat", model):
            self.assertTrue(A.is_doc_question(res["doc_id"], "shartnoma muddati qaysi bandda?"))
            ans = A.answer(res["doc_id"], "shartnoma muddati qaysi bandda?", log=lambda s: None)
        self.assertIn("12 oy [sahifa 2, 5.1-band]", ans)
        self.assertIn("📎 a.pdf: sahifa 2", ans)
        qa = next(c for c in model.calls if c["system"].startswith("Sen hujjat bo'yicha"))
        self.assertIn("5.1. Shartnoma 12 oy", qa["user"])

    def test_unrelated_question_not_routed(self):
        res = self.run_file(FakeModel())
        self.assertFalse(A.is_doc_question(res["doc_id"], "bugun ob-havo qanday?"))

    def test_scanned_pdf_ocr_batches_and_continue(self):
        model = FakeModel(ocr="Sahifa matni: tolov 99 000 so'm, 3-band.")
        steps = []
        make_pdf(self.path("s.pdf"), [CONTRACT[0]] + [""] * 25)
        with mock.patch("core.llm.chat", model):
            res = A.analyze_file(self.path("s.pdf"), "s.pdf", progress=steps.append, log=lambda s: None)
        ocr_calls = [c for c in model.calls if c["images"]]
        self.assertEqual(len(ocr_calls), 20)
        self.assertTrue(all(c["model"] == "gemma3:12b" for c in ocr_calls))
        self.assertIn("7/20 sahifa o'qildi", "\n".join(steps))
        self.assertEqual(res["more"], 5)
        self.assertTrue(os.path.exists(A.get_doc(res["doc_id"])["pending_path"]))
        with mock.patch("core.llm.chat", model):
            res2 = A.continue_ocr(res["doc_id"], log=lambda s: None)
        self.assertEqual(res2["more"], 0)
        self.assertEqual(len([c for c in model.calls if c["images"]]), 25)
        self.assertIsNone(A.get_doc(res["doc_id"])["pending_path"])
        self.assertFalse(os.path.exists(self.path("s.pdf")))

    def test_size_limit(self):
        make_pdf(self.path("big.pdf"), CONTRACT)
        with mock.patch.object(A, "MAX_BYTES", 10):
            with self.assertRaises(A.DocError) as cm:
                A.analyze_file(self.path("big.pdf"), "big.pdf")
        self.assertIn("20 MB", str(cm.exception))

    def test_empty_document_error(self):
        open(self.path("e.txt"), "w").close()
        with self.assertRaises(A.DocError):
            A.analyze_file(self.path("e.txt"), "e.txt")

    def test_image_uses_vision_model(self):
        from PIL import Image
        Image.new("RGB", (64, 64), "red").save(self.path("r.png"))
        model = FakeModel()
        with mock.patch("core.llm.chat", model):
            out = A.analyze_image(self.path("r.png"), "bu nima?")
        self.assertIn("qizil kvadrat", out)
        self.assertEqual(model.calls[0]["model"], "gemma3:12b")
        self.assertTrue(model.calls[0]["images"])
        self.assertEqual(model.calls[0]["user"], "bu nima?")


class StorageTests(TmpDataDir):
    def test_keep_delete_and_retention(self):
        from core import retention
        with mock.patch("core.llm.chat", FakeModel()):
            make_pdf(self.path("a.pdf"), CONTRACT)
            d1 = A.analyze_file(self.path("a.pdf"), "a.pdf", log=lambda s: None)["doc_id"]
            make_pdf(self.path("b.pdf"), CONTRACT)
            d2 = A.analyze_file(self.path("b.pdf"), "b.pdf", log=lambda s: None)["doc_id"]
        old = retention.month_start_ts(retention.month_add(retention.current_month(), -4))
        store._run("UPDATE documents SET created_at = ?", (old,))
        self.assertTrue(A.keep_doc(d1))
        counts = retention.purge()
        self.assertEqual(counts["hujjatlar"], 1)
        self.assertIsNotNone(A.get_doc(d1))      # doimiy
        self.assertIsNone(A.get_doc(d2))         # 3 oydan eski - o'chdi
        self.assertEqual(A.doc_chunks(d2), [])
        self.assertTrue(A.delete_doc(d1))
        self.assertIsNone(A.get_doc(d1))

    def test_inbox_cleanup(self):
        os.makedirs(A.INBOX)
        old, new = os.path.join(A.INBOX, "old.pdf"), os.path.join(A.INBOX, "new.pdf")
        for p in (old, new):
            open(p, "w").close()
        os.utime(old, (time.time() - 2 * 86400,) * 2)
        A.cleanup_inbox()
        self.assertEqual(os.listdir(A.INBOX), ["new.pdf"])


class BotTests(TmpDataDir):
    def test_non_owner_file_ignored(self):
        import telegram_bot.bot as tb
        m = types.SimpleNamespace(from_user=types.SimpleNamespace(id=tb.OWNER_ID + 1), photo=None,
                                  document=types.SimpleNamespace(file_name="x.pdf", file_size=10, file_id="f"))
        with mock.patch.object(tb.bot, "get_file") as gf, mock.patch.object(tb.bot, "reply_to") as rt:
            tb.on_file(m)
        gf.assert_not_called()
        rt.assert_not_called()

    def test_owner_big_file_rejected_before_download(self):
        import telegram_bot.bot as tb
        m = types.SimpleNamespace(from_user=types.SimpleNamespace(id=tb.OWNER_ID), photo=None, caption=None,
                                  chat=types.SimpleNamespace(id=1),
                                  document=types.SimpleNamespace(file_name="x.pdf", file_size=25 * 1048576, file_id="f"))
        with mock.patch.object(tb.bot, "get_file") as gf, mock.patch.object(tb.bot, "reply_to") as rt:
            tb.on_file(m)
        gf.assert_not_called()
        self.assertIn("20 MB", rt.call_args.args[1])

    def test_owner_file_processed_and_inbox_emptied(self):
        import telegram_bot.bot as tb
        make_pdf(self.path("src.pdf"), CONTRACT)
        raw = open(self.path("src.pdf"), "rb").read()
        m = types.SimpleNamespace(from_user=types.SimpleNamespace(id=tb.OWNER_ID), photo=None, caption=None,
                                  chat=types.SimpleNamespace(id=1),
                                  document=types.SimpleNamespace(file_name="shartnoma.pdf", file_size=len(raw), file_id="f"))
        sent, edits = [], []
        msg = types.SimpleNamespace(message_id=5)
        with mock.patch("core.llm.chat", FakeModel()), \
             mock.patch.object(tb.bot, "get_file", return_value=types.SimpleNamespace(file_path="p")), \
             mock.patch.object(tb.bot, "download_file", return_value=raw), \
             mock.patch.object(tb.bot, "send_message", side_effect=lambda c, t, **k: (sent.append(t), msg)[1]), \
             mock.patch.object(tb.bot, "edit_message_text", side_effect=lambda t, *a, **k: edits.append(t)), \
             mock.patch.object(tb.threading, "Thread", side_effect=lambda target, daemon: types.SimpleNamespace(start=target)):
            tb.on_file(m)
        self.assertTrue(sent[0].startswith("⏳"))
        self.assertTrue(any("4) Takliflarim" in s for s in sent))
        self.assertEqual(edits[-1], "✅ Tayyor")
        self.assertEqual(os.listdir(A.INBOX), [])  # tahlildan keyin o'chirildi


if __name__ == "__main__":
    unittest.main()
