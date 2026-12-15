# FAZ 01 RAPORU — Screen Translator v0.2.0

Her madde dört durumdan biriyle işaretlidir:
**✅ Test edildi** (bu ortamda gerçekten çalıştırıldı) · **🧪 Mock ile doğrulandı** (sahte HTTP/OS katmanı ile) ·
**📝 Yazıldı, çalıştırılmadı** (Windows/Qt gerekir) · **❌ Yapılamadı**.

Test ortamı: Linux, Python 3.12.3, PySide6 **yok** (çevrimdışı), Windows **yok**.

---

## Executive Summary

Mevcut Python + PySide6 mimarisi korunarak çevirinin güvenilirliği, metin yerleşimi ve yapılandırma/güvenlik tarafı yeniden yazıldı.
Çekirdek (çeviri servisi, hata/yeniden deneme, önbellek, OCR gruplama, dil filtresi, yerleşim motoru, ayarlar/sır saklama, kısayol yaşam döngüsü) Qt'den bağımsız modüllere ayrıldı ve **154 otomatik testle** doğrulandı.
Qt arayüzü (yeni ayarlar penceresi, overlay çizimi, yakalama) ve tüm Windows'a özgü kod **yazıldı ama çalıştırılmadı** — bu ortamda PySide6 ve Windows yok. Gerçek Setup/Portable paketleri **üretilemedi**; bunun yerine çalıştırılabilir build betikleri, PyInstaller spec'i, Inno Setup betiği ve GitHub Actions workflow'u hazırlandı (hiçbiri çalıştırılmadı).

**Karar: CONDITIONAL GO** — kaynak teslime hazır; Windows'ta build + `MANUAL_TEST_CHECKLIST.md` geçilmeden "GO" denemez.

---

## Root Cause Analysis

Her kök neden için kanıt düzeyi belirtildi. Kullanıcının ekran görüntüleri elimizde olmadığından gerçek vakaları birebir yeniden üretemedim.

| # | Sorun | Kök neden | Kanıt |
|---|---|---|---|
| 1 | Google rate limit | `deep-translator.translate_batch` aslında **metin başına ayrı HTTP isteği** gönderen bir döngü (tek istek değil); v0.1 buna ek olarak 6 iş parçacığıyla paralel çağırıyordu → kısa sürede N istek patlaması; uç nokta resmi API değil | Kütüphane kaynağı/PR'ı incelendi (web araması); v0.1 kodu |
| 2 | Gemini 2.5 Flash 404 | Varsayılan model adı koda sabitlenmişti; model anahtarınız için artık yok | Kullanıcı raporu + v0.1 `config.py` |
| 3 | Gemini 503 | Sağlayıcı tarafı geçici yoğunluk; v0.1'de **hiç yeniden deneme yoktu** | v0.1 `translator.py` |
| 4 | Orijinal metin kutunun arkasından görünüyor | v0.1 kutuyu `overlay_opacity=%92` ile **yarı saydam** boyuyordu | v0.1 `overlay.py` |
| 5 | Çeviri yazısı küçük | v0.1 font'u orijinal kutuya sığana kadar küçültüyordu (başlangıç = 0,78×satır yüksekliği, alt sınır %60); Türkçe çeviri genelde daha uzun → hep küçülme | v0.1 `_layout` |
| 6 | Kutular üst üste | Her kutu bağımsız hesaplanıyordu, çakışma kontrolü yoktu | v0.1 `_layout` |
| 7–8 | Başlık/liste/menü tek paragrafta | Gruplama yalnızca geometriye dayanıyordu | **v0.1 kodu zip'ten çalıştırıldı:** başlık+paragraf → 1 blok; Play/Options/Quit → 1 blok |
| 9 | Hedef dildeki metin tekrar çevriliyor | Tek kontrol "çeviri == orijinal" idi (çeviri sonrası) | v0.1 `main.py` |
| 10 | "Türkçe:" öneki | Dönüş biçimi serbest metindi, etiket yasağı yoktu | v0.1 istemi |
| 11 | Cümle bölünüyor + kutular çakışıyor | **v0.1 gruplaması**, satır yüksekliği farkı %40'ı aşınca (ör. 26 px vs 15 px) veya satır aralığı ≈1 satır olunca cümleyi **2 bloğa böldü** (v0.1 kodu zip'ten sentetik OCR kutularıyla çalıştırılarak yeniden üretildi). İki blok ayrı çevrilince anlam bozulur; her biri orijinalinden uzun olunca kutular çakışır | Sentetik yeniden üretim ✅. **Gerçek ekran görüntünüzde hangisinin olduğunu doğrulayamadım.** Model yanıtı kaynaklı olasılık (v0.1 uzunluk uyuşmazlığını sessizce dolduruyordu) kodda kapatıldı ama gerçekleştiği kanıtlanmadı |
| 12 | `Ctrl+Alt+T` çakışması | Tarayıcı (Brave Split View) kısayolu; ayrıca birçok klavye düzeninde Ctrl+Alt = AltGr (yazı yazmayı etkileyebilir — Türkçe klavyede doğrulamadım) | Kullanıcı raporu |
| 13 | Ham JSON hata | v0.1 `r.text[:240]`'ı doğrudan istisna mesajına koyuyordu | v0.1 `translator.py` |
| 15 | Düz metin anahtar | `config.json` içinde saklanıyordu | v0.1 `config.py` |
| 16 | Python 3.14'te OCR kurulmuyor | `rapidocr-onnxruntime`/ONNX bağımlılıkları 3.14 için hazır değil (kullanıcı gözlemi). Temel sürüm 3.12 yapıldı; paketlenmiş uygulamada kullanıcıya Python gerekmez | Kullanıcı raporu; 3.14'te kurulum denenmedi |
| 17 | Gereksiz PySide6 paketleri | Kod yalnızca QtCore/QtGui/QtWidgets içe aktarıyor → `PySide6-Essentials` yeterli | `grep` ile ✅ (kurulumla doğrulanmadı) |

**Kendi bulduğum ek sorunlar (v0.1):** overlay odak alıp önceki uygulamaya geri vermiyordu; çalışan işlem iptal edilemiyordu; OCR modeli süresiz bellekte kalıyordu; başarısız/eksik sonuç önbelleğe girebiliyordu; sağlayıcı hataları tek tip metindi.
**Yeni testlerin yakaladığı hata:** ekran kenarındaki metinde kapatma kutusu ekran dışına taşıyordu (rastgele yerleşim testi) — düzeltildi.

---

## Fixed Issues

| Sorun | Durum |
|---|---|
| 1 Google rate limit | ✅ Paralellik kaldırıldı, ≥0,4 sn aralık, tekrar eden metin birleştirme+önbellek (test edildi); **gerçek Google uç noktası denenmedi** |
| 2 Gemini 404 | ✅ Sabit model yok; canlı liste; eski varsayılan taşımada temizlenir. 🧪 HTTP mock ile |
| 3 Gemini 503 | 🧪 En fazla 2 ek deneme, üstel geri çekilme+jitter, `Retry-After`, 25 sn bütçe, iptal |
| 4 Orijinal görünüyor | 📝 Opak yama + renk örnekleme (hesap ✅ test edildi; **çizim Qt'de çalıştırılmadı**) |
| 5 Küçük yazı | ✅ Boyut tahmini+ayar (hesap testli); 📝 görsel doğrulama yok |
| 6 Çakışma | ✅ Yerleşim motoru: rastgele 25×4 mod stres testi + yoğun ekran testi, çakışma 0, kesilme 0, ekran dışı 0 |
| 7–8 Başlık/liste | ✅ Smart gruplama testleri |
| 9 Hedef dil | ✅ Yerel filtre testleri (aşağıdaki sınırlara bakın) |
| 10 "Türkçe:" | ✅ İstem + `strip_label` + şema; **gerçek modelle denenmedi** |
| 11 Cümle bütünlüğü | ✅ Regresyon testleri (v0.1'in bozduğu 3 girdi + örnek cümle, uçtan uca pipeline+yerleşim) |
| 12 Kısayol | ✅ Yeni varsayılan + taşıma testi; 📝 Windows'ta `RegisterHotKey` çalıştırılmadı |
| 13 Ham JSON | ✅ Tüm HTTP kodları için eşleme testi; kullanıcı mesajında `{`/anahtar yok |
| 14 Arayüz | 📝 Yazıldı, **hiç görüntülenmedi** |
| 15 Düz anahtar | ✅ Taşıma mantığı (bellek deposu ile); 📝 Windows Credential Manager kodu çalıştırılmadı |
| 16 Python 3.14 | ⚠️ Çözülmedi, sınırlandı: 3.12 baz sürüm |
| 17 PySide6 boyutu | 📝 `PySide6-Essentials`; indirme boyutu ölçülmedi |

---

## New Features

Hepsi için durum "Qt/Windows dışı mantık ✅ test edildi; Qt/Windows kısmı 📝". Ayrıntı `CHANGELOG.md`.
Özet: Translation Engine 2.0, Automatic mod (yalnızca izin verilen sağlayıcılar), yerel dil filtresi, Smart OCR gruplama, Adaptive Overlay 2.0 (4 mod), RegisterHotKey tabanlı kısayollar, Cache 2.0, boşta OCR boşaltma, döngülü log, Diagnostics, click-through, odak iadesi, `--self-test`.

## UI Improvements

📝 Koyu tema (açık tema seçeneği), kenar çubuğu + 7 sayfa, çizilmiş simgeler, kısayol kaydedici (`QKeySequenceEdit` tabanlı), canlı overlay önizlemesi, ince kaydırma çubuğu, tepside çalışma.
**Hiçbiri gerçek Qt'de açılmadı.** Doğrulananlar: sayfaların `load()/apply()` gidiş-dönüşü ve denetleyici mantığı (sahte Qt ile, `tests/qt_stub.py`) — bu bir Qt testi **değildir**.

## Translation Engine Improvements

- ✅ Sağlayıcı arayüzü; hata türleri; yeniden deneme politikası; sağlayıcı sağlığı/soğuma; izinli yedek; chunk'lama; önbellek.
- 🧪 Gemini: sayfalı model listesi (`pageSize=1000`, `pageToken`; belgeden doğrulandı), `generateContent` filtresi, `Refresh Models`, `Test API Connection`, yapılandırılmış yanıt doğrulaması (eksik/yinelenen/bilinmeyen kimlik, tür hatası, boş çeviri reddedilir).
- 🧪 LibreTranslate (kendi sunucunuz, tek istekte toplu) ve Argos (yerel; model indirmez) — **gerçek servis/kütüphane ile denenmedi.**
- Google Translate: resmi olmayan uç nokta; kararlılık/SLA garantisi yok. Gerçek toplu istek **yok** (kütüphane desteklemiyor).
- Ücretsiz kota: arayüzde yalnızca "listede görünmek ücretsiz kullanım garantisi değildir" notu var; kota bilgisi gösterilmiyor.

## OCR Improvements

- ✅ Güvenilirlik süzgeci, yinelenen kutu temizleme, madde işareti yapıştırma, 3 gruplama modu, benzersiz kimlikler, başlık/liste/menü/düğme/etiket/tablo/altyazı/teknik ayrımı, 2200 px üstü küçültme+geri ölçekleme.
- **Dil desteği (araştırma):** RapidOCR'ın varsayılan tanıma modeli **Çince + İngilizce**. Japonca/Korece/Kiril/Arapça için `rapidocr` v3 ek model indirmesi gerekir; Tesseract için dil paketleri gerekir. Arayüz yalnızca gerçekten çalışabilecek profilleri listeler (v3 kurulu değilse yalnızca varsayılan). Kullanıcı testinde doğrulanan: İngilizce, Almanca, Fransızca, İspanyolca. v3 profilleri 📝 **denenmedi**.
- **OCR hiç çalıştırılmadı bu ortamda** (rapidocr kurulu değil): OCR çıktı ayrıştırma sahte motorla test edildi.

## Overlay Improvements

✅ Yerleşim hesabı (4 mod, çakışmasız, ekran sınırı, yan panel, kesilme yok, min. 10 px) ve renk örnekleme (düz/karmaşık, kontrast ≥3). 📝 Çizim, click-through bayrakları, odak iadesi, canlı önizleme. Kusursuz arka plan restorasyonu/inpainting **yok** (kapsam dışı, vaat edilmiyor).

## Security Improvements

- ✅ Sır taşıma kuralları (taşıma/okuma-doğrulama başarısızsa anahtar silinmez), loglarda ve hata mesajında maskeleme, bellek-içi önbellek, telemetri yok, ekran görüntüsü diske yazılmaz.
- 📝 `WindowsCredentialStore` (ctypes `CredWriteW/ReadW`) **yalnızca Windows'ta çalışır, burada çalıştırılmadı.**
- Anahtar çalışma sırasında bellekte düz metindir (provider çağrısı için kaçınılmaz). Portable kopya başka makineye taşınırsa anahtar yeniden girilmelidir.

## Performance Results

**Yalnızca bu sandbox'ta (Linux, sentetik, Qt'siz çekirdek) ölçüldü** — `python tools/benchmark.py`:

| Ölçüm | Sonuç |
|---|---|
| Temizleme + Smart gruplama, 200 satır | ≈ 35 ms |
| Dil filtresi, 1000 metin | ≈ 59 ms (≈ 59 µs/metin) |
| Yerleşim, 60 kutu (replace/floating/below/bilingual) | ≈ 9–12 ms (yaklaşık ölçer; gerçek Qt ölçümü hariç) |
| Yerleşim, 160 çok yoğun kutu (sıkı satırlar) | ≈ 460 ms |
| Renk örnekleme, 60 kutu, 1080p | ≈ 21 ms |
| Önbellek isabeti | ≈ 0,24 µs |
| 20 ardışık pipeline: Python yığın büyümesi / RSS | 4,5 KiB / 58,2 → 58,3 MB (sızıntı belirtisi yok) |
| Sahte OCR+sağlayıcı ile pipeline (40 satır) | ≈ 5,6 ms |

**Ölçülmedi (Windows/Qt gerekir):** cold/warm startup, boşta RAM/CPU, OCR ilk yükleme ve işlem süresi, gerçek çeviri gecikmesi, overlay çizim süresi, 20 çeviri sonrası uygulama RAM'i, kapanışta kalan işlem. Bunlar için `tools/measure_windows.ps1`, Diagnostics sayfası ve kontrol listesi 63–67 hazır.
Önceki 114–119 MB gözlemi doğrulanmış benchmark değildir.

## Automated Test Results

**154 test, 154 geçti** (Linux, Python 3.12.3, ~1 sn). Kapsam: OCR gruplama/başlık/madde/çok sütun/menü, hedef dil ve karışık bloklar, yanıt doğrulama ve blok kimliği eşleme, önbellek isabet/ıska/model izolasyonu/LRU/yalnızca-bellek, API 400/401/403/404/429/500/503 eşleme, yeniden deneme sınırları ve bütçe, izinsiz/izinli yedek, çakışma/kesilme/ekran sınırı, DPI (%100/125/150/200, negatif monitör), ayar taşıma, sır saklama akışları, kısayol kayıt yaşam döngüsü (sahte Win32 API ile), log maskeleme/döngü, LibreTranslate/Argos (mock), Gemini model listesi (mock HTTP), pipeline uçtan uca (mock), renk örnekleme, OCR ayrıştırma (sahte motor), statik tanımsız-ad taraması.
Bunlardan 5 test `tests/qt_stub.py` ile **sahte Qt** üzerinde çalışır; gerçek Qt davranışını kanıtlamaz.
Gerçek API anahtarı gerektiren test yok (istenen "isteğe bağlı" testler yazılmadı).

## Build & Packaging Status

| Madde | Durum |
|---|---|
| `requirements.txt` (PySide6-Essentials) | 📝 sürüm aralıkları belirlendi; **bu ortamda kurulum doğrulanmadı**. Sandbox'ta kurulu olup testlerde kullanılan: numpy 2.5.4, requests 2.34.2, Pillow 13.0.0, onnxruntime 1.31.0 |
| PyInstaller one-folder spec (`ScreenTranslator.spec`) | 📝 çalıştırılmadı |
| Portable zip (`build_windows.ps1`) | 📝 çalıştırılmadı |
| Setup (`installer.iss`, Inno Setup) | 📝 derlenmedi |
| GitHub Actions (`build-windows.yml`) | 📝 çalıştırılmadı |
| `--self-test` (paketlenmiş exe'nin OCR modelini doğrular) | ✅ hata yolu test edildi; başarı yolu Windows'ta |
| `ScreenTranslator-Setup-v0.2.0-win-x64.exe` / `…Portable…zip` | ❌ **üretilemedi** (bu ortamda Windows yok) |

Tek-EXE yerine klasör dağıtımı seçildi (tek-EXE her açılışta geçici klasöre açılır ve başlangıcı yavaşlatır; ölçülmedi, tasarım gerekçesi).

## Known Limitations

1. Windows'ta hiçbir şey çalıştırılmadı; Qt arayüzü hiç görüntülenmedi.
2. Exclusive Fullscreen oyunlarda overlay görünmeyebilir (Borderless Windowed kullanın). Anti-cheat uyumluluğu konusunda garanti yok.
3. Yerel dil algılama 13 Latin dili için durak sözcük tabanlıdır; kısa metinlerde bilerek "bilinmiyor" der ve sağlayıcıya gönderir. Kiril/Arapça/Han yazısında dil ayrımı yaklaşık (ru/uk, ar/fa, zh/ja).
4. Marka adı tespiti sezgiseldir (camelCase, rakam+harf, kısa kısaltma); diğerlerini model `needs_translation=false` ile ayırır.
5. RapidOCR varsayılanı yalnızca Çince/İngilizce; diğer diller ek kurulum ister. Dikey/döndürülmüş yazılar desteklenmez.
6. Google Translate uç noktası resmi değildir; sınırlanabilir veya değişebilir. İstekler sıralı olduğundan çok bloklu ekranlarda yavaştır.
7. Renk/kalınlık/hiza tahmini sezgiseldir; karmaşık arka planda opak kutuya düşer. Kusursuz arka plan onarımı yok.
8. 160+ çok yoğun kutuda yerleşim ≈0,5 sn sürebilir.
9. Odak iadesi Windows'un ön plan kuralları nedeniyle her zaman başarılı olmayabilir.
10. Kısayolların *uygulama içi* çakışmaları (RegisterHotKey görmez) tespit edilemez.
11. Gemini model adı sezgileri (`pick_default_model`) gelecekte yeni adlandırmalarda yanlış seçebilir; Settings'ten elle seçilebilir. "Gemini 3.5 Flash Lite" adının varlığı sizin bildiriminize dayanır, doğrulanmadı.
12. Portable modda anahtar makineye bağlıdır (Credential Manager).
13. Argos/LibreTranslate/Tesseract/rapidocr v3 yolları gerçek bağımlılıklarla denenmedi.

## Manual Test Checklist

`MANUAL_TEST_CHECKLIST.md` — 70 numaralı, işaretlenebilir madde (işlem + beklenen sonuç).

## Final Decision: **CONDITIONAL GO**

- **GO için eksik:** (1) `packaging\build_windows.ps1` Windows'ta başarıyla çalışmalı (testler + PyInstaller + self-test), (2) kontrol listesindeki en az A, B, D, E, F bölümleri geçmeli, (3) I bölümü ölçümleri rapora eklenmeli.
- **Neden NO-GO değil:** çekirdek mantık geniş testlerle doğrulandı, bilinen kök nedenlerin hepsi koda yansıdı, hiçbir test başarısız değil.
- Başarısız/yapılamayan hiçbir madde başarılı olarak gösterilmedi.
