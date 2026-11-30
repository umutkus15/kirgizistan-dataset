# Katkıda Bulunma Rehberi (Contributing)

Bu depo, Kırgızistan yerel yönetimleri ve idari yapılanmasına ilişkin deterministik veri işleme hattını (`fetch_raw → parse → graphify → graph_to_qa`) barındırır. Hata bildirimleri, yeni kaynak uyarlayıcıları ve test iyileştirmeleri için katkılara açıktır.

## Geliştirme ve Test Kuralları

1. **Ham Veri Yüklemeyin:** `data/raw/`, `data/corpus_md/` ve büyük `.jsonl` çıktıları `.gitignore` kapsamındadır; yalnızca kod, şema ve test dosyalarını gönderin.
2. **Testleri Çalıştırın:** Değişiklik göndermeden önce tüm birim testlerinin ve `.gitignore` sözleşme kontrolünün geçtiğini doğrulayın:
   ```bash
   pytest
   python scripts/verify_gitignore.py
