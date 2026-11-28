# TF-IDF qidiruv: harf n-grammalari (3-5), so'z chegarasida ("char_wb") - o'zbekcha qo'shimchalarga chidamli.
# scikit-learn ishlasa o'shani ishlatadi; bu kompyuterda Windows siyosati SciPy DLL ni bloklagani uchun
# sof Python varianti (natijasi bir xil yondashuv) zaxira sifatida bor.
import math
import re
from collections import Counter

NGRAM = (3, 5)


def _norm(text):
    return re.sub(r"[‘’ʻʼ`´']", "", (text or "").lower())


def _ngrams(text):
    grams = Counter()
    for w in re.findall(r"\w+", _norm(text)):
        w = f" {w} "
        for n in range(NGRAM[0], NGRAM[1] + 1):
            for i in range(max(1, len(w) - n + 1)):
                grams[w[i:i + n]] += 1
    return grams


class PyTfidf:
    def __init__(self, docs):
        tfs = [_ngrams(d) for d in docs]
        n = len(docs)
        df = Counter(g for tf in tfs for g in tf)
        self.idf = {g: math.log((1 + n) / (1 + c)) + 1 for g, c in df.items()}
        self.vecs = [self._vec(tf) for tf in tfs]

    def _vec(self, tf):
        v = {g: (1 + math.log(c)) * self.idf.get(g, 0) for g, c in tf.items() if g in self.idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {g: x / norm for g, x in v.items()}

    def scores(self, query):
        q = self._vec(_ngrams(query))
        return [sum(w * d.get(g, 0) for g, w in q.items()) for d in self.vecs]


class SkTfidf:
    def __init__(self, docs):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.v = TfidfVectorizer(analyzer="char_wb", ngram_range=NGRAM, preprocessor=_norm, sublinear_tf=True)
        self.m = self.v.fit_transform(docs)

    def scores(self, query):
        return (self.m @ self.v.transform([query]).T).toarray().ravel().tolist()


_SK_OK = None  # scikit-learn ishlaydimi (bir marta tekshiriladi)


def index(docs):
    global _SK_OK
    if _SK_OK is not False:
        try:
            idx = SkTfidf(docs)
            _SK_OK = True
            return idx
        except Exception:  # scikit-learn yo'q yoki bloklangan
            _SK_OK = False
    return PyTfidf(docs)


def top(docs, query, k=4):
    """[(ball, indeks)] eng moslari, ball kamayish tartibida."""
    if not docs:
        return []
    s = index(docs).scores(query)
    return sorted(((sc, i) for i, sc in enumerate(s)), reverse=True)[:k]
