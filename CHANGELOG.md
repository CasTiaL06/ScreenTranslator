# Changelog

## 0.2.1 — Bug fix & stability

> Kaynak ve 227 otomatik test hazır (Linux sandbox: 226 çalışır, 1 Windows'a özgü test atlanır). Windows, gerçek Qt, gerçek API ve GitHub Actions ile **çalıştırılmadı**;
> Setup/Portable paketleri bu ortamda üretilmedi. Ayrıntı ve kanıt düzeyleri: `BUGFIX_REPORT.md`.

### Fixed
- **Eksik çeviri:** tamamı büyük harfli kısa etiketler (PLAY, EXIT, SAVE, MENU, OK…) hiç gönderilmiyordu (kanıtlı); yalnızca bilinen kısaltmalar atlanır.
- Sağlayıcı yanıtı artık yerelde denetlenir: aynen bırakılan, çok kısa, yarı çevrilmiş sonuçlar için tek seferlik zorunlu onarım turu; kalan sorunlar "Partial result…" ile bildirilir. Şüpheli sonuçlar önbelleğe girmez.
- Modelin atladığı kimlikler tüm isteği düşürmüyor; eksikler daha küçük isteklerle yeniden istenir. Kesilen (MAX_TOKENS) yanıt bölünerek tekrarlanır. `temperature=0`.
- Metin kutusu çiziminde sessiz kırpma kapatıldı (`TextDontClip`).
- Çevrilmeyen/atlanan metinler yerleşimde engel sayılır (Below/Replace/Bilingual artık onları kapatmaz).
- Farklı dildeki satırlar tek blokta birleşmez; ortalanmış tek satır başlıklar ortalı kalır.
- İptal/zaman aşımı sonrası kilit anında açılır; iptal edilen işin geç sonucu veya hatası gösterilmez; işlem üst sınırı 60 sn.
- Alt+Tab, pencere küçültme/kapatma ve ekran değişikliğinde eski overlay kapanır.
- Smart Replace her zaman opak; başlık dolgusu metin yüksekliğiyle ölçeklenir; Floating Box en az %92 opak; Bilingual'da ayırıcı çizgi.
- Diagnostics "Memory" Windows'ta n/a gösteriyordu (eksik ctypes prototipleri).
- **CI saatlerce takılıyordu:** her paketleme aşaması (kurulum, self-test, kaldırma) artık kendi zaman sınırına sahip (120 sn; temizlik beklemesi 60 sn), süreç ağacı sonlandırılır, Inno `/LOG` çıktısı yazdırılır; job sınırı 15 dk. Sessiz kaldırma hiç soru sormaz ve ayarları/API anahtarını korur; normal kaldırmada onay penceresi durur (varsayılan Hayır, `MB_DEFBUTTON2`).
- **Etiket/sürüm eşleştirme zorunluluğu kaldırıldı:** `Tag v0.2.2 does not match version.py (0.2.1)` hatası artık oluşamaz. Release derlemelerinde Git etiketi (`v` atılarak) otomatik olarak uygulama sürümü, kurulum sürümü ve `Setup`/`Portable` dosya adları olur; `version.py` yalnızca derleme çalışma kopyasında damgalanır (testlerden sonra, PyInstaller'dan önce), depodaki dosya değişmez. Paketlenmiş exe'nin bildirdiği sürüm self-test ile etikete karşı doğrulanır. Testlerdeki sabit sürüm değeri kaldırıldı (sürüm artırmak testleri bozmaz).
- **CI testi `MsgBox(` sayısını yanlış sayabiliyordu:** `installer.iss` testi düz metin sayıyordu (yorumlar ve çift tanımlı prosedürler dahil). Artık yalnızca `[Code]` bölümündeki gerçek kodu (yorumsuz, dizgesiz) inceler; tam olarak 1 mesaj kutusu çağrısı, tek `CurUninstallStepChanged`, çağrının `UninstallSilent` kontrolünün `else` dalında olması ve `DelTree`'nin yalnızca `purge` ile çalışması beklenir. Hata mesajı bulunan çağrıları listeler.
- CI artık `main` dalına yapılan her commit'te, elle ve `v*` etiketinde çalışır; yalnızca etiket Release oluşturur. Dal çalıştırmaları üst üste biniyorsa eskisi iptal edilir, Release derlemesi asla iptal edilmez.
- Zaman aşımı işleyicisindeki `taskkill` hatası gerçek hatayı gizleyemez; paketleme dosyaları ASCII (Windows PowerShell 5.1 / Inno BOM'suz uyumu); `.gitattributes` eklendi.
- Windows'ta geçersiz HWND için `window_state` testi platforma göre ayrıldı (Linux: "ok", Windows: "gone").
- **Setup üretilmiyordu:** PowerShell `$env:ProgramFiles(x86)` ayrıştırma hatası + hata vermeden "başarılı" bitme.

### Added
- Her çalıştırmada blok sayaçları (satır → blok → atlanan → gönderilen → çevrilen → gösterilen), API süresi, bekleme süresi, deneme sayısı, belirteç sayıları; başarısız/iptal çalıştırmalar da Diagnostics'te.
- Tam ekran kaynak pencerede odaksız seçim/overlay (oyunu masaüstüne düşürme riskini azaltmak için; CS2'de doğrulanmadı).
- Boşluksuz OCR metni için sağlayıcıdan boşluklu kaynak (`source_text`, yalnızca Gemini).
- Release otomasyonu: `ScreenTranslator-v0.2.1-win-x64-Setup.exe`, `…-Portable.zip`, `SHA256SUMS.txt`; etiket/sürüm denetimi; Setup sessiz kur/kaldır testi; paket yoksa workflow başarısız olur.

### Changed
- Gemini istek başına 40 blok / 6 000 karakter; okuma zaman aşımı girdiyle ölçeklenir (≤45 sn); gemini modeli açılışta arka planda çözülür.
- Varsayılan davranışlar, kısayollar, ayarlar ve bellek tasarımı değişmedi.

### Not fixed (kanıt yok)
Küçük yazıların OCR'da kaçırılması, "gereksiz büyük arka plan kutuları", ikinci monitörde yavaşlık/kalite, kısa gönderide ~30 sn gecikmenin nedeni, sayfa kaydırınca eski çevirinin kalması (güvenilir ve kancasız tespit yok).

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
