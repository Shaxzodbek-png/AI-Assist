# Radiuz: yakuniy tekshiruv ro'yxati

Har bandni bajarib, `[x]` qo'ying. Avtomatik testlar: `.venv\Scripts\python.exe -m unittest tests.test_search -v`

## C1: internetdan qidiruv va natijalarni filtrlash

### Avtomatik (internetsiz)
- [ ] `python -m unittest tests.test_search -v` - 29 ta test OK

### SearXNG
- [ ] Docker'da ishga tushirildi: `docker run -d --name searxng --restart unless-stopped -p 127.0.0.1:8080:8080 -v D:\RadiuzData\searxng:/etc/searxng searxng/searxng`
- [ ] `settings.yml` da `search: formats: [html, json]`, `docker restart searxng`
- [ ] Brauzerda `http://localhost:8080/search?q=test&format=json` JSON qaytaradi
- [ ] Botda `/qidiruv-holat` -> "SearXNG ishlayapti: N natija"
- [ ] SearXNG to'xtatilsa (`docker stop searxng`) `/qidiruv-holat` docker yo'riqnomasini ko'rsatadi
- [ ] Port faqat lokal: boshqa kompyuterdan `http://<ip>:8080` ochilmaydi

### Filtr (search/filter.py, search/domains.txt)
- [ ] Bir xil sahifa (utm_*, www, oxirgi /) manbalarda ikki marta chiqmaydi
- [ ] `[spam]` dagi domen natijalarda yo'q
- [ ] Rasmiy manba (docs.python.org, pypi.org, github.com ...) ro'yxat boshida
- [ ] 2 yildan eski natija pastda turadi
- [ ] `domains.txt` ga domen qo'shilsa (qayta ishga tushirmasdan) keyingi qidiruvda hisobga olinadi

### Qachon qidiradi (core/router.py)
- [ ] "dollar kursi qancha?" -> qidiradi, javob oxirida "Manbalar:" ro'yxati
- [ ] "requests kutubxonasining oxirgi versiyasi?" -> qidiradi, versiya manbadan
- [ ] "TCP va UDP farqi nima?" -> qidirmaydi, manbalar yo'q
- [ ] "salom", "rahmat" -> qidirmaydi (model chaqirilmaydi)
- [ ] `/qidir ollama yangi versiya` -> har doim qidiradi
- [ ] Natijada javob yo'q savol (masalan to'qilgan nom) -> "Bilmayman / aniq ma'lumot topilmadi", taxmin yo'q
- [ ] SearXNG o'chiq paytda yangi ma'lumot so'ralsa -> "bilmayman, tekshira olmadim" + "⚠️ Qidiruv ishlamadi"
- [ ] Manbalar ro'yxatidagi havolalar haqiqiy (bosib ochiladi), model havola to'qimagan

### Paket mavjudligi (core/verifier.py)
- [ ] Javobda `pip install requests` -> ogohlantirish yo'q
- [ ] Javobda to'qilgan paket (`pip install radiuz-fake-pkg-zz91`) -> buyruq yonida "⚠️ ... topilmadi - o'rnatmang" va oxirida "to'qib chiqarilgan bo'lishi mumkin"
- [ ] npm (`npm i express`) va GitHub (`github.com/psf/requests`) tekshiriladi
- [ ] `import cv2` -> opencv-python deb tekshiriladi (soxta ogohlantirish yo'q)
- [ ] Internet uzilganda -> "Tekshirib bo'lmadi", "topilmadi" deb da'vo qilinmaydi
- [ ] `apt install nmap` -> "apt paketlari tekshirilmadi"

### Userbot (begona bilan)
- [ ] Begona umumiy faktik savol bersa ("dollar kursi?") -> qisqa aniq javob + "manba: <havola>" alohida xabar
- [ ] Javob topilmasa -> "bilmayman" (manba havolasiz)
- [ ] Shahzodbek haqida savol ("u qayerda ishlaydi?") -> qidirilmaydi
- [ ] "100 dollar berib tur" -> qidiruv emas; avval aniqlash savoli ("nimaga kerak edi?"), keyin kutish javobi + sizga 🟡 hisobot (pastdagi "Sinov 1" bo'limiga qarang)
- [ ] Javobda to'qilgan paket bo'lsa -> begonaga "buni aniq bilmayman"
- [ ] Jurnalda (DATA_DIR/logs) qidiruv so'rovi va natijalar soni ko'rinadi

## C2: tanqidchi (core/verifier.py)

### Avtomatik
- [ ] `python -m unittest tests.test_critic tests.test_search -v` - 55 ta test OK

### Qachon ishlaydi
- [ ] `/tanqid` holatni ko'rsatadi; standart: yoqilgan
- [ ] `/tanqid off` -> bot qayta ishga tushirilgandan keyin ham o'chiq (holat DATA_DIR dagi bazada)
- [ ] `/tanqid on` qayta yoqadi
- [ ] Qisqa suhbat ("qalaysan", "rahmat") -> tanqidchi ishlamaydi (jurnalda `[tanqid]` qatori yo'q), javob tez
- [ ] Kod/buyruq, hujjat/trading/hacking mavzusi, faktik savoldagi raqam/versiya, qidiruvli javob -> jurnalda `[tanqid] Ns; ...` (faqat uzunlik sabab emas)
- [ ] Userbot (begona bilan) javoblarida tanqidchi ishlamaydi

### Natija
- [ ] O'zbek imlo xatosi (masalan "royxatni") -> to'g'rilanadi, oxirida "✏️ Tuzatildi: royxatni -> ro'yxatni"
- [ ] Kod bloklari, buyruqlar, raqamlar, havolalar, [n] belgilar tuzatishdan keyin o'zgarmagan
- [ ] Manbasiz raqam/fakt -> "⚠️ Tekshirilmagan da'volar: ..." (javob qayta yozilmaydi)
- [ ] `sudo apt update` kabi oddiy buyruqqa soxta "xavfli" ogohlantirish yo'q

### Jiddiy xato -> BIR marta qayta yozish
- [ ] Savolga mos bo'lmagan javob -> "🔁 Qayta yozildi: javob savolga mos emas ..."
- [ ] `rm -rf /`, `mkfs`, `curl ... | sh`, `Set-MpPreference -Disable...` kabi buyruq -> qayta yoziladi + "⚠️ Xavfli buyruq: ..."
- [ ] To'qilgan paket (`pip install` mavjud bo'lmagan nom) -> qayta yoziladi
- [ ] Kirill/rus tiliga aralashgan javob -> qayta yoziladi
- [ ] Qayta yozilgan javob ham yomon bo'lsa -> ikkinchi marta qayta yozilmaydi, faqat ogohlantirish
- [ ] Ollama tanqid paytida ishlamay qolsa -> asl javob o'zgarishsiz keladi

## C3: hujjat va rasm tahlili (modules/documents)

### Avtomatik
- [ ] `python -m unittest tests.test_docs tests.test_critic tests.test_search -v` - 85 ta test OK
- [ ] `pip install -r requirements.txt` (scikit-learn Windows siyosati bloklasa ham ishlaydi - sof Python TF-IDF)

### Qabul qilish
- [ ] PDF, DOCX, PPTX, XLSX, CSV, TXT, JPG/PNG (photo va fayl sifatida) qabul qilinadi
- [ ] Boshqa tur (.exe, .zip) -> "Bu turni o'qiy olmayman"
- [ ] 20 MB dan katta fayl -> yuklab olinmasdan rad etiladi
- [ ] Boshqa odam botga fayl yuborsa -> hech narsa qilinmaydi, fayl yuklab olinmaydi
- [ ] Kutish xabari "⏳ ... o'qiyapman" chiqadi va bosqichlar bilan yangilanadi, oxirida "✅ Tayyor"
- [ ] Tahlildan keyin `DATA_DIR\inbox` bo'sh (skaner davomi kutilayotgan fayl bundan mustasno, u ham 24 soatda o'chadi)

### Xulosa
- [ ] Javob 4 bo'limli: 1) qisqa mazmun 2) asosiy fikrlar/raqamlar 3) muhim/xavfli joylar 4) takliflarim
- [ ] Fikrlar yonida [sahifa N, X-band] / [slayd N] / [varaq, qator] belgilari
- [ ] Xulosadagi raqam/sana/ism/summa hujjatdagi bilan bir xil; to'qilgani bo'lsa "(⚠️ hujjatda topilmadi)" belgisi
- [ ] Katta hujjat (50+ sahifa) map-reduce bilan xulosa qilinadi ("📝 xulosa 12/40")
- [ ] Parolli yoki buzilgan fayl -> tushunarli xato, bot yiqilmaydi

### Savol-javob
- [ ] Xulosadan keyin "shartnoma muddati qaysi bandda?" -> javob [sahifa 2, 5.1-band] bilan
- [ ] Xulosa xabariga reply qilingan savol -> har doim hujjatdan
- [ ] Hujjatga aloqasiz savol ("ob-havo qanday?") -> oddiy suhbatga ketadi
- [ ] Hujjatda yo'q narsa -> "Hujjatda topilmadi", taxmin yo'q
- [ ] `/hujjatlar`, `/hujjat n`, `/hujjat-yop` ishlaydi

### Saqlash
- [ ] `/hujjat-saqla n` -> doimiy (3 oydan keyin ham qoladi)
- [ ] `/hujjat-ochir n` -> hujjat va matni darhol o'chadi
- [ ] Saqlanmagan hujjat 3 oydan keyin avto-o'chadi; `/tozala-hozir` ro'yxatida "hujjatlar" ko'rinadi
- [ ] `/xotira` da "Hujjatlar: N (doimiy: M)"

### Skaner PDF (OCR, gemma3 + pypdfium2)
- [ ] Skaner PDF -> "🔎 N ta skaner sahifa topildi", progress "7/20 sahifa o'qildi"
- [ ] 20 dan ko'p sahifa -> 20 tasi o'qiladi, "▶️ Yana 20 sahifa / ⏹ Yetarli" tugmalari
- [ ] "Yana" -> keyingi 20 sahifa o'qilib xulosa yangilanadi; "Yetarli" -> fayl o'chiriladi
- [ ] Aralash PDF (ba'zi sahifalar matnli, ba'zilari skaner) -> faqat skaner sahifalar OCR qilinadi

### Rasm
- [ ] Rasm -> tasvir, tahlil, rasmdagi matn (o'qib beriladi) + "asl rasm bilan solishtiring" eslatmasi
- [ ] Rasm izohi (caption) savol sifatida ishlatiladi
- [ ] Hech narsa internetga chiqmaydi (faqat mahalliy Ollama)

## C4: trading moduli (modules/trading)

### Avtomatik
- [ ] `python -m unittest tests.test_trading tests.test_docs tests.test_critic tests.test_search -v` - hammasi OK

### /trading rejimi
- [ ] `/trading` holatni ko'rsatadi; `/trading on` dan keyin "FVG nima?" -> SMC bo'yicha aniq javob
- [ ] Har trading javobi oxirida "⚠️ Bu moliyaviy maslahat emas, kafolat yo'q." (bitta marta)
- [ ] `/trading off` -> oddiy javoblarda eslatma yo'q; holat bot qayta ishga tushganda saqlanadi

### Grafik skrinshoti (gemma3)
- [ ] Grafik rasmi -> "📈 Grafik tahlili (SMC)", oddiy rasm (odam, hujjat) -> C3 rasm tahlili; ikkalasi birga kelmaydi
- [ ] 7 bo'lim: ko'rinayotgan narsalar, trend, struktura, zonalar, premium/discount, ssenariy, tasdiq/bekor
- [ ] Narx o'qi ko'rinmasa -> narxlar yo'q, "aniq ko'rinmayapti", ssenariy berilmaydi
- [ ] Ssenariy bo'lsa R:R tizim tomonidan hisoblangan; long/short mantiqi to'g'ri (SL/TP tomoni)
- [ ] R:R < 1:1 bo'lsa ogohlantirish
- [ ] Rasm izohi (masalan "kirish bormi?") savol sifatida hisobga olinadi

### Robot tahlili (qwen2.5:14b)
- [ ] .mq4 / .mq5 / .mqh / .py fayl -> "🤖 Robot tahlili", 300 KB dan katta -> rad
- [ ] Avtomatik tekshiruv qator raqamlari bilan: SL/TP=0, qat'iy lot, martingale, repaint (Close[0]), magic/spread/savdolar soni/kunlik zarar yo'qligi
- [ ] Python robot: shift(-1) lookahead, train/test yo'q, GridSearch, komissiyasiz backtest topiladi
- [ ] Javob 6 bo'limli + backtest rejasi (in/out-of-sample, walk-forward, spread/komissiya, 100-200 savdo, Monte Carlo)
- [ ] Mavjud bo'lmagan MQL funksiya taklif qilinsa -> "⚠️ ... to'qilgan bo'lishi mumkin"
- [ ] MetaEditor UTF-16 fayli to'g'ri o'qiladi; kod ishga tushirilmaydi; inbox tozalanadi

### /risk hisoblagich (kod, model emas)
- [ ] `/risk 1000 1 20 EURUSD` -> Lot 0.05, risk 10$, formula va taxminlar ko'rinadi
- [ ] `/risk 5000 0.5 150 XAUUSD` -> Lot 0.01 (pastga yaxlitlangan, risk oshmaydi)
- [ ] `/risk 2000 1 30 USDJPY` -> narx so'raydi; `... narx=150` -> Lot 0.10
- [ ] Noma'lum instrument yoki instrumentsiz -> so'raydi, taxmin qilmaydi
- [ ] Minimal lotdan kichik natija -> haqiqiy risk foizi bilan ogohlantirish
- [ ] `modules/trading/instruments.json` ga instrument qo'shilsa ishlaydi

## Sinov 1 tuzatishlari (A-H)

### Avtomatik
- [ ] `python -m unittest tests.test_fixes -v` - 33 ta test OK
- [ ] Hammasi birga: `python -m unittest tests.test_fixes tests.test_critic tests.test_search tests.test_docs tests.test_trading` - 152 ta test OK
- [ ] Botni ham, userbotni ham qayta ishga tushiring (`start_radiuz.ps1`), aks holda eski kod ishlayveradi

### A. Qidiruv maxfiyligi (core/router.py)
- [ ] Botga "yaxshi korishamiz bugun soat 20:00 da" -> qidiruv YO'Q (jurnalda `[qidiruv]` qatori yo'q)
- [ ] "bugun nima qilsam ekan?" -> "bugun" so'zi o'zi qidiruvga olib bormaydi
- [ ] "bugun dollar kursi qancha?" -> "🔎 Internetdan qidiraymi: «dollar kursi»?" tugmalari chiqadi, bosmaguncha javob yo'q
- [ ] "✅ Ha, qidir" -> javob + manbalar; "❌ Yo'q" -> qidiruvsiz javob
- [ ] `/qidir dollar kursi` -> so'ramasdan darhol qidiradi
- [ ] Qidiruv so'rovida ism, telefon, @username, email, 4+ xonali raqam yo'q (jurnaldagi `[qidiruv] 'so'rov'` ni ko'ring)
- [ ] `.env` da `SEARCH_CONFIRM=0` qilib bot qayta ishga tushirilsa -> tugmasiz avtomatik qidiradi

### B. Buyruqlar (bot chatida odamga yuborish)
- [ ] Kimdir userbotga yozib bildirishnoma kelgandan keyin (30 daqiqa ichida) botga "unga habar yubor bugun soat 20 00 da korishamiz" -> "📤 Onasi ga yuboraymi: «bugun soat 20 00 da korishamiz»" + ✅ Ha / ❌ Yo'q
- [ ] Tugma bosilmaguncha hech narsa yuborilmaydi
- [ ] "✅ Ha" -> odamga AYNAN shu matn ketadi ("20 00" o'zgarmagan, uslub qatlamisiz)
- [ ] "❌ Yo'q" -> "Bekor qilindi, hech narsa yuborilmadi"
- [ ] "ertaga boraman deb ayt", "onasiga yoz: salom" -> to'g'ri matn ajratiladi
- [ ] Bildirishnoma bo'lmasa yoki 30 daqiqa o'tgan bo'lsa -> "Kimga yuborishni bilmayman ... Hisobot xabariga reply qiling"
- [ ] Buyruq so'zisiz javob shakli ("yaxshi korishamiz bugun soat 20:00 da") bildirishnomadan keyin -> bir marta "yuboraymi?" + "✅ Ha, yubor" / "❌ Yo'q, oddiy chat"
- [ ] "Yo'q, oddiy chat" -> oddiy javob beradi; shu bildirishnoma uchun boshqa so'ramaydi
- [ ] Savol ("dollar kursi qancha?", "nima gap?") -> "yuboraymi?" deb so'ralmaydi
- [ ] "menga ayt ...", "python kod yoz" -> buyruq deb hisoblanmaydi
- [ ] Tugmani ikki marta bosish -> "(allaqachon bajarilgan)", ikkinchi marta yuborilmaydi
- [ ] Buyruq xabarida jurnalda `[tanqid]` va `[qidiruv]` yo'q, "📝 Eslab qoldim" botdan (b...) chiqmaydi

### C. Tanqidchi
- [ ] Suhbat, buyruq, diktovka, uzun oddiy javob -> `[tanqid]` yo'q
- [ ] Qayta yozilgan javobda buzilgan so'z (so'rov -> so'rav), kirill, keskin qisqarish bo'lsa -> asl javob qoladi, oxirida "⚠️ Tanqidchi: ... asl javob qoldi"; jurnalda "rad etildi"

### D. Uslub qatlami (userbot)
- [ ] "bugun soat 20:00 da", "20 00", "100$", "https://...", "5614", "@username", "1.500.000" odamga o'zgarmasdan boradi
- [ ] "USD", "BTC" bilan boshlangan javob "uSD" bo'lib qolmaydi
- [ ] Eslatma: "20 0 da korishamiz" Radiuz yuborgan xabarlar orasida topilmadi (Telegramdan qo'lda yozilgan). Takrorlansa, `D:\RadiuzData\logs` dagi qatorni ko'rsating

### E. Va'dalar
- [ ] Bir uchrashuv botda ham, odamga yuborilgan xabarda ham bo'lsa -> bitta taklif, "Kim bilan: Onasi" (ikkinchi "To'g'rimi?" kelmaydi)
- [ ] Bazadagi eski takror (kontaktsiz + kontaktli, bir xil sana/vaqt) soatlik vazifada birlashadi: `/rejalar` da bittasi qoladi
- [ ] "📅 Sanani o'zgartir" -> sana yozilgach yana "To'g'rimi?" + tugmalar; "Saqlandi" faqat "✅ Ha" dan keyin

### F, G, H va kutish javoblari (userbot)
- [ ] "Aloo", "salom", "nma qlyabsz", "yaxshimisiz" -> tabiiy javob, savol o'ziga qaytariladi; kutish javobi YO'Q, 🟡 hisobot yo'q
- [ ] "Qayerdasiz?", "nima qilyapsiz?" -> joy/holat aytilmaydi ("o'zingiz qayerdasiz?" kabi)
- [ ] Javobda "uydaman", "ishdaman", "yo'ldaman", "bandman", "ishlarim bor", "hozir yo'qman", "keyn yozaman" hech qachon yo'q (jurnalda `neytral (da'vo/va'da olib tashlandi ...)`)
- [ ] "100$ berib tur" -> avval 1-2 tabiiy savol ("nimaga kerak edi?"), jurnalda "maqsad aniqlanmoqda"; keyin kutish javobi + 🟡 hisobot
- [ ] "ertaga uchrashamizmi?" -> avval "qanday masalada edi?", keyin kutish + hisobot
- [ ] Kutish javoblari: "bir ko'ray-chi", "hozir aniq ayta olmayman", "keyn aniqlashtraman" kabi; "keyn yozaman", "keyn aytaman", "bandman" ishlatilmaydi (style_examples.json da bo'lsa ham kod chiqarib tashlaydi)
- [ ] Bir xil kutish javobi ketma-ket ikki marta kelmaydi; bitta suhbatda ko'pi bilan 2 ta
- [ ] 2 ta kutishdan keyin odam yana yozsa -> odamga hech narsa yozilmaydi, sizga "🟡 ... Kutish javoblari tugadi (2/2)"
- [ ] Radiuz oldingi gapini so'zma-so'z takrorlamaydi
- [ ] "AI misan?" -> hali ham ochiq "Men Shahzodbekning AI yordamchisiman" shabloni
