# C1 avtomatik testlari: internet va model kerak emas (hammasi soxtalashtirilgan).
# Ishga tushirish (radiuz papkasidan): .venv\Scripts\python.exe -m unittest tests.test_search -v
import datetime
import json
import types
import unittest
from unittest import mock

import requests

from search import filter as sf
from search import searx, pipeline
from core import router, verifier

TODAY = datetime.date(2026, 11, 26)
DOMAINS = ({"pinterest.com", "quora.com"},
           ["docs.python.org", "pypi.org", "github.com", "*.readthedocs.io", "docs.*"])


def R(url, title="t", pos=0, published="", content="c"):
    return {"url": url, "title": title, "position": pos, "published": published, "content": content}


def fake_chat(reply):
    """core.llm.chat o'rniga: har chaqiruvda reply (dict -> JSON) qaytaradi."""
    def _chat(messages, model=None, fmt=None):
        yield json.dumps(reply) if isinstance(reply, dict) else reply
    return _chat


class FilterTests(unittest.TestCase):
    def test_dedupe_tracking_www_slash(self):
        res = sf.rank([R("https://www.example.com/a/?utm_source=x", pos=0),
                       R("http://example.com/a", pos=1),
                       R("https://example.com/a#part", pos=2)], today=TODAY, domains=DOMAINS)
        self.assertEqual(len(res), 1)

    def test_near_duplicate_title_same_site(self):
        res = sf.rank([R("https://a.com/1", "Python requests tutorial guide"),
                       R("https://a.com/2", "Python requests tutorial guide", 1),
                       R("https://b.com/1", "Python requests tutorial guide", 2)], today=TODAY, domains=DOMAINS)
        self.assertEqual([r["domain"] for r in res], ["a.com", "b.com"])

    def test_spam_removed(self):
        res = sf.rank([R("https://www.pinterest.com/x"), R("https://quora.com/q", pos=1),
                       R("https://ok.com", pos=2)], today=TODAY, domains=DOMAINS)
        self.assertEqual([r["domain"] for r in res], ["ok.com"])

    def test_official_first(self):
        res = sf.rank([R("https://blog.com/x", pos=0), R("https://random.net/y", pos=1),
                       R("https://docs.python.org/3/library/json.html", pos=5),
                       R("https://requests.readthedocs.io/en/latest/", pos=6),
                       R("https://docs.docker.com/engine/", pos=7)], today=TODAY, domains=DOMAINS)
        self.assertTrue(all(r["official"] for r in res[:3]))
        self.assertEqual(res[3]["domain"], "blog.com")

    def test_stale_goes_down(self):
        res = sf.rank([R("https://old.com/2015/post", "Guide 2015", pos=0),
                       R("https://new.com/p", pos=1, published="2026-10-01T00:00:00")], today=TODAY, domains=DOMAINS)
        self.assertEqual(res[0]["domain"], "new.com")
        self.assertTrue(res[1]["stale"])

    def test_domain_patterns(self):
        self.assertTrue(sf.matches("api.github.com", "github.com"))
        self.assertFalse(sf.matches("notgithub.com", "github.com"))
        self.assertTrue(sf.matches("x.readthedocs.io", "*.readthedocs.io"))
        self.assertTrue(sf.matches("docs.ollama.com", "docs.*"))

    def test_domains_file_loads(self):
        spam, official = sf.load_domains()
        self.assertIn("pinterest.com", spam)
        self.assertIn("pypi.org", official)


class SearxTests(unittest.TestCase):
    def test_connection_error_has_docker_help(self):
        with mock.patch("search.searx.requests.get", side_effect=requests.ConnectionError("refused")):
            with self.assertRaises(searx.SearchError) as cm:
                searx.search("x")
        self.assertIn("docker run", str(cm.exception))
        self.assertIn("127.0.0.1:8080", str(cm.exception))

    def test_json_disabled_403(self):
        with mock.patch("search.searx.requests.get", return_value=mock.Mock(status_code=403)):
            with self.assertRaises(searx.SearchError) as cm:
                searx.search("x")
        self.assertIn("json", str(cm.exception).lower())

    def test_parse_results(self):
        data = {"results": [{"url": "https://a.com", "title": " A ", "content": "x", "engine": "ddg",
                             "publishedDate": "2026-01-02"}, {"title": "no url"}]}
        resp = mock.Mock(status_code=200, json=lambda: data)
        with mock.patch("search.searx.requests.get", return_value=resp) as g:
            out = searx.search("python")
        self.assertEqual(out, [{"title": "A", "url": "https://a.com", "content": "x", "engine": "ddg",
                                "published": "2026-01-02", "position": 0}])
        self.assertEqual(g.call_args.kwargs["params"]["format"], "json")

    def test_ping_down(self):
        with mock.patch("search.searx.requests.get", side_effect=requests.ConnectionError()):
            ok, info = searx.ping()
        self.assertFalse(ok)
        self.assertIn("docker run", info)


class PipelineTests(unittest.TestCase):
    def test_sources_block_written_by_code(self):
        res = [{"title": "Docs", "url": "https://docs.python.org", "domain": "docs.python.org"}]
        self.assertEqual(pipeline.sources_block(res), "\n\nManbalar:\n1. Docs - https://docs.python.org")
        self.assertEqual(pipeline.sources_block([]), "")

    def test_context_has_rules_and_numbers(self):
        res = [{"title": "T", "url": "u", "domain": "d.com", "content": "c", "date": "2026-01-01",
                "official": True, "stale": False}]
        ctx = pipeline.context_block(res, "q")
        self.assertIn("[1] T (d.com, 2026-01-01, rasmiy)", ctx)
        self.assertIn("Bilmayman", ctx)

    def test_gather_error(self):
        with mock.patch("search.pipeline.search", side_effect=searx.SearchError("down")):
            self.assertEqual(pipeline.gather("x"), ([], "down"))


class RouterTests(unittest.TestCase):
    def decide(self, q, reply, context="owner"):
        with mock.patch.dict("sys.modules", {"core.llm": types.SimpleNamespace(chat=fake_chat(reply))}):
            return router.decide(q, context)

    def test_smalltalk_no_model(self):
        with mock.patch.dict("sys.modules", {"core.llm": types.SimpleNamespace(chat=mock.Mock())}) as m:
            for q in ["salom", "rahmat!", "ok", "nima gap?"]:
                self.assertFalse(router.decide(q)["search"], q)

    def test_model_decides(self):
        d = self.decide("requests kutubxonasining oxirgi versiyasi qaysi?",
                        {"qidiruv": True, "sorov": "requests latest version pypi"})
        self.assertEqual((d["search"], d["query"]), (True, "requests latest version pypi"))
        d = self.decide("TCP va UDP farqi nima?", {"qidiruv": False})
        self.assertFalse(d["search"])

    def test_force_keyword_overrides_model(self):
        d = self.decide("dollar kursi qancha bugun?", {"qidiruv": False, "sorov": "USD UZS kurs"})
        self.assertTrue(d["search"])

    def test_model_down_falls_back_to_keywords(self):
        broken = types.SimpleNamespace(chat=mock.Mock(side_effect=RuntimeError("500")))
        with mock.patch.dict("sys.modules", {"core.llm": broken}):
            self.assertTrue(router.decide("qidir: ollama yangi versiya")["search"])
            self.assertFalse(router.decide("python'da ro'yxatni qanday saralayman?")["search"])

    def test_guest_personal_question_not_searched(self):
        d = self.decide("Shahzodbek qayerda ishlaydi?", {"qidiruv": True, "sorov": "x", "shaxsiy": True}, "guest")
        self.assertFalse(d["search"])


class VerifierTests(unittest.TestCase):
    def setUp(self):
        verifier._cache.clear()

    def test_extract(self):
        text = ("pip install -U requests==2.32 'fastapi[all]>=0.1' -r req.txt\n"
                "npm i @types/node@20 express --save\n"
                "sudo apt install -y nmap\n"
                "https://github.com/psf/requests.git va github.com/features\n"
                "import os\nimport cv2\nfrom sklearn.model_selection import x\nimport superlib\n")
        e = verifier.extract(text)
        self.assertEqual(e["pypi"], {"requests", "fastapi"})
        self.assertEqual(e["npm"], {"@types/node", "express"})
        self.assertEqual(e["apt"], {"nmap"})
        self.assertEqual(e["github"], {("psf", "requests")})
        self.assertEqual(e["imports"], {"opencv-python", "scikit-learn", "superlib"})

    def test_missing_package_warned_and_install_marked(self):
        exists = {"requests": True, "fakepkg-xyz": False}
        with mock.patch.object(verifier, "exists_pypi", side_effect=lambda n: exists[n]):
            out, rep = verifier.check("O'rnating:\npip install requests fakepkg-xyz\n")
        self.assertEqual(rep["missing"], [("PyPI", "fakepkg-xyz")])
        self.assertIn("# ⚠️ fakepkg-xyz topilmadi - o'rnatmang", out)
        self.assertIn("to'qib chiqarilgan bo'lishi mumkin", out)

    def test_real_package_no_warning(self):
        with mock.patch.object(verifier, "exists_pypi", return_value=True):
            out, rep = verifier.check("pip install requests")
        self.assertEqual(out, "pip install requests")
        self.assertEqual(rep["missing"], [])

    def test_network_down_unknown_not_missing(self):
        with mock.patch("core.verifier.requests.get", side_effect=requests.ConnectionError()):
            out, rep = verifier.check("pip install requests")
        self.assertEqual(rep["missing"], [])
        self.assertEqual(rep["unknown"], [("PyPI", "requests")])
        self.assertIn("Tekshirib bo'lmadi", out)
        self.assertNotIn("to'qib", out)

    def test_status_codes_and_cache(self):
        with mock.patch("core.verifier.requests.get", return_value=mock.Mock(status_code=404)) as g:
            self.assertFalse(verifier.exists_npm("no-such-pkg"))
            self.assertFalse(verifier.exists_npm("no-such-pkg"))
        self.assertEqual(g.call_count, 1)  # keshdan
        with mock.patch("core.verifier.requests.get", return_value=mock.Mock(status_code=200)):
            self.assertTrue(verifier.exists_github("psf", "requests"))

    def test_apt_and_soft_import(self):
        with mock.patch.object(verifier, "exists_pypi", return_value=False):
            out, rep = verifier.check("import mymodule\n")
        self.assertEqual(rep["soft_missing"], ["mymodule"])
        self.assertIn("loyihaning o'z moduli", out)
        out, rep = verifier.check("sudo apt install nmap")
        self.assertIn("apt paketlari tekshirilmadi: nmap", out)


class AssistantTests(unittest.TestCase):
    def setUp(self):  # tanqidchi C2 testlarida alohida tekshiriladi
        p = mock.patch("core.assistant._critic_on", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def run_respond(self, q, decision, gathered, llm_answer, force=None):
        from core import assistant
        with mock.patch.object(assistant.router, "decide", return_value=decision), \
             mock.patch.object(assistant.pipeline, "gather", return_value=gathered) as g, \
             mock.patch.object(assistant, "chat", side_effect=lambda msgs, model=None, **kw: iter([llm_answer])) as c, \
             mock.patch.object(assistant.verifier, "check", side_effect=lambda a: (a, {"missing": []})):
            ans, meta = assistant.respond("SYS", [], q, force, log=lambda s: None)
        return ans, meta, g, c

    def test_search_answer_has_sources(self):
        res = [{"title": "PyPI requests", "url": "https://pypi.org/project/requests/", "domain": "pypi.org",
                "content": "2.32.3", "date": "", "official": True, "stale": False}]
        ans, meta, g, c = self.run_respond("requests versiyasi?", {"search": True, "query": "requests version", "why": "m"},
                                           (res, None), "2.32.3 [1]")
        self.assertTrue(ans.startswith("2.32.3 [1]"))
        self.assertIn("Manbalar:\n1. PyPI requests - https://pypi.org/project/requests/", ans)
        self.assertIn("Faqat shu natijalarga tayan", c.call_args.args[0][0]["content"])

    def test_no_search_no_sources(self):
        ans, meta, g, c = self.run_respond("TCP nima?", {"search": False, "query": "", "why": "m"}, ([], None), "TCP - ...")
        self.assertEqual(ans, "TCP - ...")
        g.assert_not_called()

    def test_search_down_says_dont_guess(self):
        ans, meta, g, c = self.run_respond("narx?", {"search": True, "query": "narx", "why": "k"},
                                           ([], "SearXNG'ga ulanib bo'lmadi\ndocker run ..."), "Bilmayman")
        self.assertIn("taxmin qilma", c.call_args.args[0][0]["content"])
        self.assertIn("⚠️ Qidiruv ishlamadi", ans)

    def test_qidir_forces_search(self):
        from core import assistant
        with mock.patch.object(assistant.router, "decide") as d, \
             mock.patch.object(assistant.pipeline, "gather", return_value=([], None)) as g, \
             mock.patch.object(assistant, "chat", side_effect=lambda msgs, model=None, **kw: iter(["x"])), \
             mock.patch.object(assistant.verifier, "check", side_effect=lambda a: (a, {})):
            assistant.respond("S", [], "ollama", force_query="ollama", log=lambda s: None)
        d.assert_not_called()
        g.assert_called_once_with("ollama")


if __name__ == "__main__":
    unittest.main()
