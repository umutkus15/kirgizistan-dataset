---
language:
  - tr
license: cc-by-nc-sa-4.0
task_categories:
  - question-answering
  - text-generation
task_ids:
  - question-answering
pretty_name: Kırgızistan Yerel Yönetimleri — İdari Yapılanma ve Mevzuat Q&A
size_categories:
  - 1K<n<10K
tags:
  - turkish
  - kyrgyzstan
  - local-government
  - public-administration
  - administrative-division
  - soate
  - knowledge-graph
  - instruction-tuning
  - retrieval-augmented-generation
  - graphify
configs:
  - config_name: default
    data_files:
      - split: train
        path: train.jsonl
      - split: validation
        path: validation.jsonl
      - split: test
        path: test.jsonl
---

# Kırgızistan Yerel Yönetimleri — İdari Yapılanma ve Mevzuat Q&A

Kırgızistan Cumhuriyeti'nin **idari-bölgesel yapılanması**, **yerel öz yönetim
mevzuatı** ve **kurumsal duyuruları** üzerine, tamamen **deterministik** yöntemle
üretilmiş Türkçe soru-cevap veri seti.

Veri setindeki hiçbir cevap bir dil modeli tarafından yazılmamıştır. Her cevap,
resmî kaynaklardan çıkarılan yapılandırılmış alanlardan (SОАТЕ kodu, oblast,
rayon, idari merkez, belge kodu, kabul tarihi, kaynak URL) veya belge gövdesindeki
açık listelerden kurallı olarak türetilmiştir.

## Temel bilgiler

| Alan | Değer |
|---|---|
| Kayıt sayısı | **3.659** |
| Dil | Türkçe (varlık adları Kırgızca/Rusça özgün yazımıyla) |
| Biçim | `{"messages": [...]}` — instruction/response |
| Bölmeler | train 3.293 (%90) · validation 183 (%5) · test 183 (%5) |
| Lisans | CC BY-NC-SA 4.0 (stat.gov.kg verisi); mevzuat metinleri kamuya açık |
| Üretim | LLM'siz, kural tabanlı (sıfır halüsinasyon hedefi) |

## Veri yapısı

Her satır tek bir soru-cevap çiftidir:

```json
{
  "messages": [
    {"role": "user", "content": "«Ала-Бука айыл аймагы (Ала-Бука району)» ayıl aymağı hangi idari birime bağlıdır?"},
    {"role": "assistant", "content": "Ала-Бука району, Жалал-Абад областы.\n\nKaynak: https://www.stat.gov.kg/media/files/a286bc6b-….xlsx#41703204005000"}
  ]
}
```

Ek alan yoktur; `messages` dizisi hem sohbet hem instruction-tuning biçimiyle
uyumludur.

## Kaynaklar

| Kaynak | İçerik | Ham dosya |
|---|---|---|
| `stat.gov.kg` | СОАТЕ (ГК 003-2025) idari sınıflandırma tablosu; bölgesel istatistik tabloları | 171 |
| `cbd.minjust.gov.kg` | Merkezî Hukuki Bilgi Bankası — yasa, karar, tüzük tam metinleri | 1.192 |
| `mkk.gov.kg` | Devlet Hizmeti ve Yerel Öz Yönetim İşleri Ajansı (GAGSMSU) duyuruları | 1.680 |
| Akademik literatür | Kırgızistan yerel yönetimi üzerine 9 makale/kitap bölümü (Kenzhebekova, Crewett, Bozkuş vd.) | 180 Q&A |

## Kapsam ve dağılım

Soru ailesine göre dağılım (train / validation / test):

| Aile | Toplam | train | val | test |
|---|---:|---:|---:|---:|
| settlement — yerleşim → ayıl aymağı | 1.123 | 1.011 | 56 | 56 |
| ayil — ayıl aymağı üst birim/merkez/kod | 921 | 829 | 46 | 46 |
| agency — duyuru/ilan ↔ idari birim | 820 | 738 | 41 | 41 |
| soate_code — kod → birim | 313 | 281 | 16 | 16 |
| relation — literatür kavram ilişkileri | 165 | 149 | 8 | 8 |
| rayon — rayon bağı/merkez/liste | 128 | 116 | 6 | 6 |
| legal — mevzuat ↔ idari birim | 100 | 90 | 5 | 5 |
| city — şehir kayıtları | 31 | 27 | 2 | 2 |
| other — sınıflanmamış akademik sorular | 28 | 26 | 1 | 1 |
| oblast — oblast özetleri | 21 | 19 | 1 | 1 |
| national — ülke geneli toplamlar | 9 | 7 | 1 | 1 |
| **Toplam** | **3.659** | **3.293** | **183** | **183** |

İdari hiyerarşi (СОАТЕ 2025): 7 oblast, 2 cumhuriyet statülü şehir, 44 rayon,
230 ayıl aymağı, 30 şehir kaydı, 1.832 yerleşim adı.

## Üretim yöntemi

1. **Kazıma** — üç kaynaktan rate-limit'li (1,5 sn), retry'lı indirme; 3.043 ham
   dosya (341,6 MB) manifest + sha256 ile kayıt altına alındı.
2. **Ayrıştırma** — HTML/DOCX/DOC/XLSX/XLS/PDF/ZIP → yapılandırılmış JSONL.
   `.doc` için Word97 parça tablosu (piece table) çözücüsü yazıldı.
3. **Grafik** — her belge YAML front-matter'lı Markdown'a çevrildi; `[[wiki-link]]`
   kenarlarından 2.800 düğüm / 5.249 kenarlık bilgi grafiği kuruldu.
4. **Soru üretimi** — grafik alanlarından kurallı şablonlarla 3.479 Q&A üretildi.
5. **Birleştirme** — 180 akademik + 3.479 grafik kaydı normalize soru anahtarıyla
   tekilleştirildi; **tekrar bulunmadı** (0 kayıt atıldı) → 3.659.
6. **Bölme** — aile bazında katmanlı, sabit tohumla (seed=42) deterministik;
   bölmeler arasında soru sızıntısı yoktur (otomatik doğrulandı).

### Yeniden üretilebilirlik

Master set sıfırdan iki komutla üretilebilir. Girdilerden biri olan akademik
literatür seti (`data/external/evren_veriseti.jsonl`, 180 kayıt, 95 KB) küçük
olduğu için **sürüm kontrolünde tutulur** (`.gitignore` içinde
`!data/external/evren_veriseti.jsonl` istisnası vardır):

```bash
# 1) Grafik Q&A (ham veriden; uzun sürer)
python scripts/graph_to_qa.py --stats data/processed/qa_stats.json

# 2) Birleştir, tekilleştir, böl
python scripts/build_master_qa.py --seed 42
```

Yalnızca ikinci adım için `data/processed/kirgizistan_qa_graph.jsonl` (1,5 MB)
gerekir; o dosya yükleme paketine dahil edilmez, birinci adımla ham veriden
yeniden üretilir.

Ek olarak pakette `graph.json` bulunur: 2.800 düğüm / 5.249 kenarlık bilgi
grafiğinin ham verisidir (Graphify biçimi). `datasets` yükleyicisi onu okumaz;
`configs` bölümünde yalnızca üç JSONL dosyası tanımlıdır. Grafiği keşfetmek
isteyenler `graphify` aracıyla açabilir.

## Kullanım

```python
from datasets import load_dataset

ds = load_dataset("kullanici/kirgizistan-yerel-yonetim-qa")
print(ds)
print(ds["train"][0]["messages"])
```

Sohbet şablonuyla fine-tuning:

```python
def to_text(example, tokenizer):
    return {"text": tokenizer.apply_chat_template(
        example["messages"], tokenize=False, add_generation_prompt=False)}
```

## Sınırlar ve dürüst notlar

- **Şablon çeşitliliği düşüktür.** Grafik kaynaklı 3.479 soru sınırlı sayıda
  kalıptan üretilmiştir. Model bu kalıplara aşırı uyum sağlayabilir; serbest
  üsluplu değerlendirme için ayrı bir test seti önerilir.
- **Kapsam eşit değildir.** Yerleşim ve ayıl aymağı soruları toplamın %56'sını
  oluşturur; oblast/ulusal düzey sorular azdır.
- **İstatistik tabloları bölgeye bağlanmamıştır.** 207 ulusal tablo tek bir
  oblast/rayon ataması taşımadığı için yalnızca tema düzeyinde temsil edilir.
- **Taranmış PDF'ler dışarıda bırakıldı.** 11 belge görüntü tabanlıdır (metin
  katmanı yok); OCR yapılmadı, sahte metin üretilmedi.
- **Silinmiş kaynaklar.** 9 MKK bağlantısı sunucuda gerçekten 404 döndü; kazıma
  hatası değildir.
- **Akademik set 180 kayıttır** (ilk 10'u atıflı makale cevabı, 170'i literatür
  grafiğinden türetilmiş kavram ilişkisi). Cevap kalitesi bu alt kümede daha
  yüksektir; dağıtımda bu fark korunmuştur.
- **Coğrafi adlar çok dillidir.** Sorular Türkçe, varlık adları Kırgızca kiril
  (ör. `Ысык-Көл областы`) veya Rusça yazımla geçer.
- **Hukuki tavsiye değildir.** Mevzuat alıntıları bilgi amaçlıdır; yürürlük
  durumu (`Действует` / `Утратил силу`) alan olarak korunmuştur ancak güncellik
  garantisi verilmez.

## Lisans ve atıf

- `stat.gov.kg` verileri **CC BY-NC-SA 4.0** lisansına tabidir; ticari kullanım
  için kaynak kurumdan izin gerekir.
- `cbd.minjust.gov.kg` mevzuat metinleri kamuya açıktır.
- `mkk.gov.kg` duyuruları kamuya açık kurumsal içeriktir.
- Akademik kaynaklardan türetilen 180 kayıt için ilgili yayınlara atıf yapılması
  beklenir (Kenzhebekova 2019; Crewett 2015; Bozkuş, Abdiyeva & Baigonushova 2024;
  Yükücü & Bilgili 2022 vd.).

Bu veri setini kullanırken lütfen kaynak alan adlarını ve `source_url` alanlarını
koruyun; her cevabın sonunda kaynak URL'si yer alır.

## Sürüm

| Sürüm | Tarih | Not |
|---|---|---|
| 1.0.0 | 2026-11-29 | İlk yayın: 3.659 kayıt, 90/5/5 bölme |
