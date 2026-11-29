# Kırgızistan Yerel Yönetimleri ve İdari-Bölgesel Yapılanma Veri Seti

Üç resmî kaynaktan (stat.gov.kg, cbd.minjust.gov.kg, mkk.gov.kg) iki aşamalı bir
hat ile veri toplayan modüler kazıma mimarisi.

## Kurulum

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

UTF-8 çıktı için (Windows):

```powershell
$env:PYTHONIOENCODING = "utf-8"
```

## Kullanım

```powershell
# 1) Ham veri
.\.venv\Scripts\python.exe scripts\fetch_raw.py --source all --skip-existing
.\.venv\Scripts\python.exe scripts\fetch_raw.py --source cbd --limit 20 -v

# 2) JSONL + Markdown korpusu
.\.venv\Scripts\python.exe scripts\parse_to_jsonl.py
.\.venv\Scripts\python.exe scripts\parse_to_jsonl.py --dry-run --limit 5

# 3) Sayaç raporu
.\.venv\Scripts\python.exe scripts\report_stats.py
.\.venv\Scripts\python.exe scripts\report_stats.py --json

# 4) Bilgi grafiği
python scripts\build_graph.py --force          # graph.json + graph.html
.\.venv\Scripts\python.exe scripts\graph_summary.py --md graphify-out/GRAPH_SUMMARY.md

# 5) Grafikten deterministik soru-cevap
.\.venv\Scripts\python.exe scripts\graph_to_qa.py --stats data/processed/qa_stats.json

# 6) Akademik set ile birleştir, böl ve Dataset Card üret
.\.venv\Scripts\python.exe scripts\build_master_qa.py

# 7) .gitignore sözleşmesini doğrula
.\.venv\Scripts\python.exe scripts\verify_gitignore.py

# 8) Graphify skill ile sorgu
/graphify query "Ош областындагы айыл өкмөттөрү"
```

## Yayın seti (`build_master_qa.py`)

Grafik Q&A (3.479) ile akademik literatür Q&A (180) birleştirilir, normalize
soru anahtarıyla tekilleştirilir ve train/validation/test'e bölünür.

| Çıktı | İçerik |
|---|---|
| `data/processed/kirgizistan_qa_master.jsonl` | 3.659 kayıt (tekilleştirilmiş birleşim) |
| `data/processed/train.jsonl` | 3.293 (%90) |
| `data/processed/validation.jsonl` | 183 (%5) |
| `data/processed/test.jsonl` | 183 (%5) |
| `data/processed/qa_split_stats.json` | bölme istatistikleri, aile dağılımı |
| `HUGGINGFACE_README.md` | YAML üst verili Dataset Card |

Kurallar:

- Tekilleştirme `NFKC + casefold + boşluk sadeleştirme` uygulanmış **soru**
  metni üzerinden yapılır; çakışmada akademik (insan denetimli, atıflı) kayıt
  korunur. Bu koşuda **0 tekrar** bulundu.
- Bölme aile bazında katmanlıdır ve sabit tohumludur (`--seed 42`); küçük
  ailelerde (n < 4) tüm kayıt train'e gider.
- Bölmeler arasında soru sızıntısı olmadığı `verify_splits()` ile **assert**
  edilir (koşu sırasında ve testlerde).
- Biçim korunur: yalnızca `messages` alanı; ek meta veri yazılmaz.

## GitHub / Hugging Face ayrımı

`.gitignore` yalnızca **kod, test ve özet raporları** GitHub'a bırakır:

| Kapsam | Örnek | Durum |
|---|---|---|
| Kod | `scripts/`, `schemas/`, `tests/`, `config/` | commit |
| Rapor | `README.md`, `HUGGINGFACE_README.md`, `GRAPH_SUMMARY.md` | commit |
| İstatistik | `data/processed/qa_stats.json`, `qa_split_stats.json` | commit |
| Akademik girdi | `data/external/evren_veriseti.jsonl` (95 KB) | **commit** (yeniden üretim) |
| Ham veri | `data/raw/` (341 MB) | ignore |
| Korpus | `data/corpus_md/` (87 MB) | ignore |
| Veri setleri | `data/processed/*.jsonl` (~110 MB) | ignore |
| Grafik çıktıları | `graphify-out/graph.json`, `graph.html` | ignore |
| Yükleme paketi | `dist/` | ignore (türetilmiş) |

Akademik literatür seti **bilinçli istisnadır** (`.gitignore` →
`!data/external/evren_veriseti.jsonl`): 95 KB boyutundadır ve master setin
sıfırdan yeniden üretilebilmesi için tek eksik girdidir. Diğer `data/external/*`
dosyaları ignore edilmeye devam eder.

Doğrulama: `python scripts/verify_gitignore.py` — bu ortamda `git` kurulu
olmadığı için `.gitignore` semantiği (son eşleşme kazanır, `!` ile geri alma,
dizin kalıpları) betikle uygulanır ve sözleşme test edilir. Son koşu:
**52 dosya / 402 KB commit'e girer, 5.888 dosya / 566 MB ignore edilir.**

`.gitattributes` ikili dosyaları (`*.pdf`, `*.docx`, `*.xlsx`, `*.xls`, `*.doc`,
`*.zip`) `binary` olarak işaretler. Windows'ta `core.autocrlf=true` iken bu
olmadan PDF/DOCX dosyaları checkout'ta CRLF'ye çevrilip bozulur (PDF'in xref
ofsetleri kayar). Metin dosyaları depoda `LF` olarak sabitlenmiştir.

## Hugging Face yükleme paketi

`dist/huggingface/` tek seferde yüklenebilecek pakettir (7,9 MB, 5 dosya):

| Dosya | İçerik |
|---|---|
| `README.md` | `HUGGINGFACE_README.md` kopyası (YAML üst verili Dataset Card) |
| `train.jsonl` | 3.293 kayıt |
| `validation.jsonl` | 183 kayıt |
| `test.jsonl` | 183 kayıt |
| `graph.json` | 2.800 düğüm / 5.249 kenar (Graphify biçimi) |

Üretimi:

```powershell
New-Item -ItemType Directory -Force -Path dist/huggingface
Copy-Item HUGGINGFACE_README.md dist/huggingface/README.md
Copy-Item data/processed/train.jsonl, data/processed/validation.jsonl, `
          data/processed/test.jsonl dist/huggingface/
Copy-Item graphify-out/graph.json dist/huggingface/
```

Yükleme (kimlik doğrulaması gerektirir):

```powershell
hf auth login
hf upload <kullanici>/<veri-seti-adi> dist/huggingface . --repo-type dataset
```

## Soru-cevap veri seti (`graph_to_qa.py`)

`graphify-out/graph.json` + `data/corpus_md` üzerinden **LLM'siz, deterministik**
Türkçe soru-cevap çiftleri üretir. Sıfır halüsinasyon ilkesi: her cevap yalnızca
front-matter alanlarından veya Markdown gövdesindeki `Yerleşimler (N): …`
satırından türetilir; alan yoksa soru üretilmez.

Çıktı: `data/processed/kirgizistan_qa_graph.jsonl`

```json
{"messages": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}]}
```

| Kategori | Kaynak | Kayıt |
|---|---|---:|
| `settlement` | yerleşim → ayıl aymağı (yalnızca ülke genelinde tekil adlar) | 1123 |
| `ayil` | üst birim, merkez, yerleşim listesi, СОАТЕ kodu | 920 |
| `agency_doc` | duyuru/ilan → idari birim | 649 |
| `soate_code` | kod → birim | 313 |
| `agency_unit` | birim → duyuru sayısı ve örnekleri | 171 |
| `rayon` | oblast bağı, merkez, ayıl listesi, şehirler | 142 |
| `legal_doc` | belge → idari birim (kod, tarih, durum) | 74 |
| `city` | bağ, merkez, yerleşimler | 31 |
| `legal_unit` | birim → mevzuat belgeleri | 26 |
| `oblast` | merkez, rayon listesi, birim sayıları | 24 |
| `national` | ülke geneli toplamlar | 6 |
| **Toplam** | | **3479** |

Kurallar:

- Aynı soruya farklı cevaplar düşerse (ör. «Кадрлар резерви» gibi genel başlıklı
  duyurular birden çok birime bağlıysa) cevap **birleştirilir** ve tüm varyantlar
  listelenir — sessizce birini seçmek yanlış cevap üretirdi.
- Birden çok birimde geçen yerleşim adları için soru **üretilmez** (tahmin yok).
- 12 karakterden kısa veya «Окуялар/Жаңылыктар» gibi gezinme başlıkları atlanır.
- Her cevaba `Kaynak:` satırı eklenir (`--no-citations` ile kapatılabilir).
- Noktalama temizliği: «ш..» → «ш.», «….» → «…».

Örnek:

```
S: «Ала-Бука айыл аймагы (Ала-Бука району)» ayıl aymağı hangi idari birime bağlıdır?
C: Ала-Бука району, Жалал-Абад областы.
   Kaynak: …a286bc6b….xlsx#41703204005000
```

## Bilgi grafiği

`scripts/build_graph.py`, graphify'ın yerleşik `extract_markdown` çıkarıcısını
kullanır: YAML front-matter, başlıklar ve `[[wiki-link]]`'ler **LLM'siz,
deterministik** olarak düğüm/kenara dönüşür (API anahtarı gerekmez).

- Düğüm kimliği, graphify'ın kendi `normalize_id(mutlak_yol)` kuralıyla üretilir;
  kendi normalizasyonumuzu yazmak kenarları sessizce koparıyordu.
- Wiki-link'ler dosya adı slug'ıyla eşleşir; belirsiz adlar kaynak sayfanın
  `district_rayon` bağlamıyla çözülür, çözülemezse **uydurulmaz** (sayılır).
- Serbest metin birim adları («Кербен шаарынын мэриясы») SOATE indeksi üzerinden
  kanonik ada («Кербен») çevrilir.
- Belge içi başlık düğümleri grafiği parçaladığı için dışlanır.
- Topluluklar deterministik etiketlenir («duyuru · Ош областы» gibi).

Çıktılar: `graphify-out/graph.json`, `graph.html`, `GRAPH_REPORT.md`
(graphify'ın kendi raporu), `GRAPH_SUMMARY.md` (kategori/kenar özeti).

> `graphify` sistem Python'unda kurulu olabilir; betik eksikse sistem
> site-packages'ini `sys.path` sonuna ekleyerek köprüler.

### Grafik sonucu (2026-11-29)

| Metrik | Değer |
|---|---|
| Düğüm | 2800 |
| Kenar | 5249 |
| Topluluk | 58 |
| İzole düğüm | 0 |
| Wiki-link çözümü | 5249/5661 (%92,7) |

| Kategori | Düğüm |
|---|---:|
| duyuru | 1672 |
| mevzuat | 601 |
| idari birim | 317 |
| istatistik | 207 |
| tema hub | 3 |

| Kategoriler arası bağ | Kenar |
|---|---:|
| idari birim ↔ duyuru | 1805 |
| duyuru ↔ tema hub | 1672 |
| mevzuat ↔ tema hub | 601 |
| idari birim ↔ tema hub | 317 |
| istatistik ↔ tema hub | 207 |
| idari birim ↔ mevzuat | 97 |

## Kaynaklar ve erişim yolları

| Kaynak | Erişim | Notlar |
|---|---|---|
| stat.gov.kg | HTML sayfalar + `/media/files/*.{pdf,xlsx,xls,docx,doc,zip}` | `stat.kg` TLS sertifikası geçersiz; kanonik alan adı `stat.gov.kg`. SOATE hem PDF hem XLSX olarak mevcut. Toplu indirmede sunucu IP bazlı kısıtlama uyguluyor: 6 sn gecikme gerekir. |
| cbd.minjust.gov.kg | JSON API (`/api/v1/GetDocuments`, `GetDocument`, `GetFile`, `GetClassificatorItem*`) | Site React SPA; HTML kazınamaz. Tam metin DOCX. |
| mkk.gov.kg | WP REST (`/wp-json/wp/v2/{posts,pages,categories}`) | Gövde `content.rendered`; ekler `/wp-content/uploads/YYYY/MM/`. Yanıt charset belirtmediği için UTF-8 zorlanır. |

### Dayanıklılık

| Mekanizma | Ayar |
|---|---|
| İstekler arası gecikme | `http.delay_seconds` (1.5 sn), kaynak bazlı `per_source_delay` (stat 6 sn) |
| Retry | `http.max_attempts` (4), üstel geri çekilme + `Retry-After` |
| Devre kesici | `http.max_consecutive_failures` (8) — art arda hatada kaynağı durdurur |
| UTF-8 zorlama | `json_payload()` — charset yoksa latin-1 bozulmasını önler |
| Dosya adı çakışması | `_unique_destination()` — aynı ada farklı URL gelirse kısa karma ekler |
| Başarısız URL günlüğü | `data/raw/_failed_urls.txt` |

## Mimari

```
config/sources.yaml        # tohum URL'ler, CBD sorguları, limitler
schemas/record.py          # Pydantic v2 şeması (tek doğruluk kaynağı)
scripts/fetch_raw.py       # Aşama 1 — rate-limit + retry + manifest
scripts/parse_to_jsonl.py  # Aşama 2 — JSONL + corpus_md
scripts/lib/http.py        # 1.5 sn rate-limit, tenacity retry, gerçekçi UA
scripts/lib/manifest.py    # sha256, resume, scraped_at kaynağı
scripts/lib/gazetteer.py   # oblast/rayon/ayıl ökmötü sözlüğü + dil tespiti
scripts/lib/extract.py     # HTML/DOCX/DOC/XLSX/XLS/ZIP/PDF → metin
scripts/lib/doc.py         # Word97 (.doc) parça tablosu çözücü
scripts/lib/corpus.py      # Graphify uyumlu Markdown üretimi
scripts/lib/adapters/      # stat_kg.py, cbd_minjust.py, mkk_gov.py
```

### Ham çıktı

```
data/raw/{html,json,pdf,docx,xlsx}/<kaynak>/<dosya>
data/raw/_manifest.jsonl   # url, path, sha256, bytes, fetched_at, doc_type, ...
```

Manifest append-only'dir; `--skip-existing` (varsayılan) daha önce indirilmiş
URL'leri atlar. `fetched_at` alanı parse aşamasında `scraped_at` olarak korunur.

Kazıma sırasında her 25 hedefte bir ilerleme satırı, her kaynak sonunda da
kaynak bazlı özet (kaydedilen/hata/istek/retry) basılır. Koşu sonunda HTTP
sayaçları raporlanır: istek, retry, HTTP hatası, bağlantı hatası, 404.

`config/sources.yaml` → `cbd.fetch_detail: false` iken CBD'de her belge için
ayrı `GetDocument` çağrısı yapılmaz; arama sonucu satırındaki ad/tür/durum
kullanılır. İstek sayısını yaklaşık yarıya indirir; zengin metadata
(klassifikator, anahtar kelimeler) gerekiyorsa `true` yapın.

### İşlenmiş çıktı

```
data/processed/kirgizistan_raw.jsonl
data/corpus_md/
  admin_units/<oblast>/<rayon>/*.md
  admin_units/_national/*.md      # SOATE PDF gibi ulusal belgeler
  legal/*.md
  agency/<yyyy>/<mm>/*.md
  stat/*.md
```

`parse_to_jsonl.py` çalışırken `corpus_md/{admin_units,legal,agency,stat}` dizinlerini
temizler (türetilmiş çıktıdır). Korumak için `--no-clean` kullanın.

## SOATE satır ayrıştırma

`scripts/lib/soate.py`, SOATE XLSX tablosunu (RU/KG çift sütun: kod, ad, idari merkez)
satır satır okur ve **her idari birim için ayrı kayıt** üretir. Kod şeması 14 hane,
`5+3+3+3` olarak okunur:

| Dilim | Anlamı | Örnek |
|---|---|---|
| `code[:5]` | ülke + oblast | `41702` → Ысык-Көл |
| `code[5:8]` | rayon alt kodu | `205` → Ак-Суу |
| `code[8:11]` | grup: `000` rayon, `600` şehir, `800` ayıl | `805` |
| `code[11:14]` | `000` birimin kendisi, aksi hâlde yerleşim | `010` |

Bir birim, kodun ilk 11 hanesiyle tanımlanır; birim satırı (`000`) kayıt olur,
aynı önekli diğer satırlar o birimin **yerleşimleri** olarak `content_raw` içine yazılır.
`Районы X области`, `Айылные аймаки X района`, `Города ... значения` gibi özet
satırları kayıt üretmez.

### ZIP arşivleri

stat.gov.kg bazı veri setlerini ZIP olarak sunuyor (ör. dış ticaret, yıllık seriler).
`expand_entry()` arşivi açar, içindeki her XLSX/XLS tablosu için **ayrı kayıt** üretir
(`source_url = ZIP_URL#<üye>`, `extra.zip_member`). Zip Slip koruması vardır:
geçici dizin dışına yazan üye adları atlanır.

### Eski `.doc` (Word 97-2003)

stat ve mkk arşivlerinde 39 adet ikili `.doc` var. `scripts/lib/doc.py` bunları
FIB + **parça tablosu** (piece table) üzerinden çözer: `fcClx`/`lcbClx` alanlarından
CLX okunur, her parça için sıkıştırma bitine bakılıp `cp1252` veya UTF-16LE
kodlaması seçilir. Kalite kapısı (`_quality_ok`) anlamsız çıktıyı eler.
LibreOffice kuruluysa önce `--convert-to txt` denenir. Sonuç: 39 dosyanın 38'i
gerçek metin veriyor (aralarında "КР администрациялык-аймактык түзүлүшү тууралуу"
yasası da var).

2025 baskısı (ГК 003-2025) için üretilen yapı:

| Düzey | Adet |
|---|---|
| Oblast / cumhuriyet şehri | 9 (7 oblast + Бишкек + Ош) |
| Rayon | 44 |
| Ayıl aymağı | 230 |
| Şehir | 30 (16 rayon altı, 14 oblast altı) |
| **Toplam birim** | **313** |
| Yerleşim (köy/şehir) | 1832 |

Kurallar:

- `source_url` = XLSX URL'si + `#<soate kodu>` (birim bazında tekilleştirme, izlenebilirlik).
- `language` = `kg` (birincil ad Kırgızca; `content_raw` her iki dili de etiketli taşır).
- Oblast/rayon adları gazetteer kanonik adlarına eşlenir; yeni adlar (ör. Айтматов)
  gazetteer'da tanımlıdır. Ulusal belgeler `admin_units/_national/` altına gider.
- `soate_code`, `soate_kind`, `soate_level`, `name_ru`, `admin_center_*`, `settlement_count`
  alanları Markdown front-matter'ına da yazılır.


## Şema

`source_domain`, `source_url`, `doc_type`, `language` (kg/ru), `region_oblast`,
`district_rayon`, `administrative_unit`, `title`, `content_raw`, `scraped_at`.

`doc_type` değerleri: `soate_classifier`, `stat_table`, `stat_page`, `law`,
`govt_act`, `regulation`, `announcement`, `vacancy_announcement`, `agency_page`.

## Sınıflandırma kuralları

- **SOATE**: PDF başlığında СОАТЕ geçen belgeler ve içeriğinde `СОАТЕ` sayfası
  bulunan XLSX tabloları `soate_classifier` olur; bölge atanmaz (`_national`).
- **Ulusal mevzuat ve istatistik tabloları**: oblast/rayon yalnızca başlıktan
  çıkarılır; gövdede bölge adı geçmesi kaydı o bölgeye bağlamaz.
- **Duyurular**: başlık + ilk 3000 karakterden oblast/rayon/birim çıkarılır.
- **Dil**: URL öneki (`/kg/`, `/ru/`) en güçlü sinyal; yoksa Kırgızca harf
  (ө, ү, ң) ve bağlaç frekansına dayalı heuristik.
- **Boş ilanlar**: `vacancy_announcement` ayrı tür; ek dosyaları indirilmez.

## Testler

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Testler canlı ağa çıkmaz; `FakeClient` ile uyarlayıcılar, `tmp_path` ile
manifest/parse/corpus akışı doğrulanır. SOATE testleri sentetik bir XLSX tablosu
kurar; gerçek tablo `data/raw/...` altındaysa sayısal doğrulama (313 birim,
1832 yerleşim) da çalışır. PDF çıkarımı `tests/fixtures/sample.pdf` ile,
`.doc` çözücüsü sentetik FIB/CLX akışlarıyla sınanır.

Güncel durum: **95 test, 0 atlanan.**

## Kazıma sonucu (2026-11-29)

| Kaynak | Ham dosya | JSONL kaydı |
|---|---|---|
| mkk.gov.kg | 1680 | 1672 |
| cbd.minjust.gov.kg | 1192 | 601 |
| stat.gov.kg | 171 | 524 |
| **Toplam** | **3043** (341.6 MB) | **2797** (104.7 MB) |

- Dil: 1771 Kırgızca, 1026 Rusça.
- Coğrafi atama: 1260 kayıtta oblast, 901'inde rayon, 707'sinde ayıl ökmötü.
- Atlanan 11 kayıt: taranmış görüntü PDF'ler (metin katmanı yok, OCR gerekir).
- Başarısız 9 MKK URL'si: sunucuda gerçekten silinmiş 404 dosyalar.

## Telif

stat.gov.kg verileri sitede belirtilen CC BY-NC-SA 4.0 lisansına tabidir;
mevzuat metinleri kamuya açıktır. Veri setini yayımlarken kaynak alan adlarını
(`source_url`) koruyun.
