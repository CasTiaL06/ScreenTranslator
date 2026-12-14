# Changelog

## 0.2.0 — FAZ 01 (Stabilization, Translation Intelligence, Overlay Redesign, Windows)

> Durum: kaynak kod ve otomatik testler tamamlandı (Linux sandbox'ta 154 test geçti). Windows üzerinde çalıştırılmadı;
> Setup/Portable paketleri burada üretilemedi — bkz. `FAZ_01_REPORT.md`.

### Added
- **Translation Engine 2.0**: sağlayıcı arayüzü; Gemini, Google Translate (resmi olmayan), LibreTranslate (kendi sunucunuz), Argos (yerel, isteğe bağlı); *Automatic* mod yalnızca kullanıcının işaretlediği sağlayıcıları kullanır.
- Gemini: canlı model listesi (sayfalı, süzülmüş, önbellekli), *Refresh Models*, *Test API Connection*, model adı sabitlenmez.
- Yapılandırılmış Gemini yanıtı: blok kimlikleri, `source_language`, `needs_translation`; yanlış/eksik/tekrarlı kimlik ve boş yanıt kabul edilmez.
- Hata sınıflandırması (400/401/403/404/429/500/503, timeout, çevrimdışı, geçersiz/boş yanıt), sınırlı üstel geri çekilme + jitter + `Retry-After`, toplam zaman bütçesi, iptal.
- Yerel dil filtresi (hedef dildeki ve sayı/birim/sürüm/yol/marka metinler API'ye gitmez; karışık bloklar ayrı yönetilir).
- Smart OCR gruplama (Smart / Paragraph / Line by Line): başlık, madde işareti, numaralı liste, menü, düğme, etiket, tablo hücresi, altyazı, teknik metin ayrımı; benzersiz blok kimlikleri; yinelenen OCR sonuçlarının temizlenmesi.
- **Adaptive Overlay 2.0**: Smart Replace (opak, arka plan/yazı rengi tahmini), Floating Box, Below Original, Bilingual; çakışmasız yerleşim motoru; yer yoksa yan panel; click-through modu; otomatik gizleme; canlı önizleme.
- Windows'ta yerel `RegisterHotKey` (kayıt başarısı doğrulanır, çakışma bildirilir); tuş kaydeden kontrol; 3. kısayol: *Close overlay / cancel*.
- Overlay kapanınca odak önceki uygulamaya döner (Windows, en iyi çaba).
- Yeni arayüz: koyu tema, kenar çubuğu, 7 sayfa (Overview, Translation, Text Recognition, Overlay, Shortcuts, General, Diagnostics); sistem tepsisinde çalışır.
- Translation Cache 2.0: LRU, anahtar = sağlayıcı + model + hedef dil + istem sürümü + metin; yalnızca bellekte; istatistik; *Clear Translation Cache*.
- OCR modelini boşta serbest bırakma; OCR ilk yükleme ve işlem süreleri ayrı ölçülür.
- Döngülü, boyutu sınırlı log (512 KB × 3) + sırların otomatik maskelenmesi; Diagnostics sayfası.
- Windows build altyapısı: PyInstaller (one-folder), Inno Setup, portable zip, GitHub Actions, `--self-test`.
- 154 otomatik test, `tools/check_names.py`, `tools/benchmark.py`, `tools/measure_windows.ps1`.

### Changed
- Varsayılan kısayollar: `Ctrl+Shift+F9` / `F10` / `F11` (eski `Ctrl+Alt+T/F` varsayılanları otomatik taşınır; özelleştirilmiş kısayollar korunur).
- Varsayılan overlay modu *Smart Replace*; çeviri yazı boyutu artık orijinal tahmini boyuttan başlar (eskiden %78'inden başlayıp küçülüyordu).
- `PySide6` → `PySide6-Essentials` (yalnızca QtCore/QtGui/QtWidgets kullanılıyor).
- Google Translate: paralel istek yok; tek tek, en az 0,4 sn arayla.
- Ayarlar sürümlü (`config_version: 2`) ve otomatik taşınır.

### Fixed
- Gemini model listesi uzunluğu uyuşmadığında sessizce kesme/doldurma (artık hata).
- Önbellek anahtarında model yoktu.
- Başlık+paragraf, menü öğeleri ve madde işaretlerinin tek bloğa birleşmesi.
- Satır yüksekliği oynaması / geniş satır aralığı nedeniyle cümlenin ikiye bölünmesi.
- Çeviri kutularının üst üste binmesi ve orijinal metnin kutunun arkasından görünmesi.
- Ham API JSON çıktısının kullanıcıya gösterilmesi.
- Ekran kenarındaki metinlerde kutunun ekran dışına taşması (yeni testlerle bulundu).

### Security
- API anahtarı Windows Credential Manager'da; mevcut düz metin anahtar, okuma doğrulandıktan sonra taşınır, başarısızsa silinmez.
- Anahtar loglara/hata mesajlarına girmez; ekran görüntüsü ve çevrilen metin diske yazılmaz; telemetri yok.

### Known limitations
Bkz. `FAZ_01_REPORT.md` → *Known Limitations*.
