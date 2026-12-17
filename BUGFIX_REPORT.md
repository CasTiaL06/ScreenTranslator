# BUGFIX REPORT — Screen Translator v0.2.1

Kanıt düzeyleri: **[KANITLI]** bu ortamda çalıştırılarak/ölçülerek gösterildi · **[KOD]** kaynak kod okunarak belirlendi, çalışma zamanında doğrulanmadı ·
**[VARSAYIM]** olası neden; kanıtlanmadı, düzeltme/ölçüm eklendi. Test ortamı: Linux, Python 3.12, **PySide6 ve Windows yok**.

**Sayılar:** 227 otomatik test (Linux: 226 geçti, 1 Windows'a özgü test atlandı; v0.2.0'daki 154 + 73 yeni). Windows/gerçek Qt/gerçek API/gerçek GitHub Actions ile **hiçbir şey çalıştırılmadı**.

---
## 1. Eksik / tutarsız çeviri (P0)

Aşamalar ayrı ayrı incelendi. Sayaçlar artık her çalıştırmada kaydedilir:
`satır → blok → atlanan (hedef dil / metin değil) → gönderilen → çevrilen (aynen bırakılan, eksik, şüpheli) → gösterilen`.

| Aşama | Bulgu | Kanıt | Düzeltme |
|---|---|---|---|
| Yerel dil filtresi | 2–5 harfli **BÜYÜK HARF** her sözcük "kısaltma" sayılıp **hiç gönderilmiyordu** (PLAY, EXIT, SAVE, MENU, NEXT, BUILD, OK, BACK). | **[KANITLI]** v0.2.0 kaynağı çalıştırıldı: hepsi `non_linguistic`. Sizin listenizdeki 5 başlık (Download Complete, Performance Settings, Connection Status, Display Settings, System Information) v0.2.0'da `unknown` → **gönderiliyordu**, yani onların çevrilmemesi bu filtreden gelmiyor. | Yalnızca bilinen kısaltmalar (FPS, GPU, HDMI…) atlanır (`langdetect_local.py`). |
| Model kararı | İstem, "ürün/marka adı"nı çevirmemesini söylüyordu ve `needs_translation=false` yanıtı **sorgusuz** kabul ediliyordu; kısa başlıklar için makul bir neden. | **[KOD]**; gerçek model davranışı **[VARSAYIM]** | İstem yeniden yazıldı (UI etiketleri/başlıklar **mutlaka** çevrilir, şüphede çevir). Sonuç yerel olarak denetlenir (aşağıda). |
| Sonuç denetimi | v0.2.0 yanıtı yalnızca kimlik/şema açısından doğruluyordu; aynen bırakılan İngilizce, kısalmış çeviri veya yarı çevrilmiş paragraf "başarılı" sayılıyordu. | **[KOD]** | Yeni kalite denetimi (`unchanged / too_short / still_foreign / empty`) + **tek seferlik zorunlu onarım turu** (`force`), sonra hâlâ şüpheliyse kullanıcıya bildirim. Şüpheli sonuçlar **önbelleğe girmez**. |
| Eksik kimlikler | Modelin atladığı tek bir kimlik **tüm isteği** geçersiz yapıyordu (yeniden dene → hata). | **[KOD]** | Geçerli yanıtlar alınır, eksikler daha küçük isteklerle yeniden istenir (en çok 3 kat bölme). Hâlâ yanıtsızsa "Partial result: X of Y …" bildirimi. Yanlış biçimli yanıt (yinelenen/bilinmeyen kimlik, boş çeviri) **hâlâ reddedilir**. |
| Uzun metin | `finishReason=MAX_TOKENS` denetlenmiyordu: uzun lisans metinlerinde kesilen JSON "geçersiz yanıt" olarak aynen tekrarlanıyordu. | **[KOD]**; gerçekleştiği **[VARSAYIM]** | `TRUNCATED` hata türü: istek ikiye bölünür. İstek başına 6 000 karakter / 40 blok. |
| Tutarsızlık | `temperature=0.2`; ayrıca modelin "çevirme" kararı önbelleğe yazılıyordu (hatalı karar kalıcı olurdu). | **[KOD]** | `temperature=0`; "çevrilmesine gerek yok" kararı yalnızca yerel kanıtla/ikinci onayla önbelleğe girer. |
| Çizim | Qt `drawText`, metni kutuya **kırpar**; ölçüm ile çizim arasında 1 px sarma farkı son satırı sessizce siliyordu. | **[KOD]** (Qt davranışı, çalıştırılmadı) | `TextDontClip` + ek pay. "Cümlenin yalnızca son kelimeleri" belirtisinin buna bağlı olup olmadığı **doğrulanamadı**. |
| Yerleşim | Çevrilmeyen/atlanan bloklar engel sayılmıyordu; çeviri kutuları onların üstünü kapatabiliyordu. | **[KANITLI]** testle (Below modu komşu metnin üstüne biniyor) | `layout(..., extra_obstacles)`; tüm modlarda uygulanır. |
| OCR küçük yazı | Küçük/oyun arayüzü metinleri için **kanıtlanmış bir neden bulunamadı** (olası: RapidOCR iç yeniden boyutlandırma, güven eşiği). | — | **Düzeltilmedi.** Sayaçlar ve Diagnostics eklendi; "Minimum confidence" ayarı mevcut. Gerçek ekran görüntüsü olmadan davranış değiştirmedim. |

**Dosyalar:** `langdetect_local.py`, `providers/{base,prompt,gemini}.py`, `translation_service.py`, `pipeline.py`, `overlay_layout.py`, `overlay_paint.py`, `cache.py`, `errors.py`.
**Doğrulama:** `tests/test_v021_regressions.py` (kalite denetimi, kısmi yanıt, bölme, onarım, önbellek kuralları, boru hattı sayaçları). Gerçek Gemini ile **denenmedi**.
**Kalan sınır:** Onarım turu ek bir API isteği demektir (yalnızca şüpheli blok varsa). Kısa özel adlar ikinci istekte de aynı dönerse "korunur" kabul edilip önbelleğe alınır.

## 2. OCR ve gruplama (P1)

| Sorun | Durum |
|---|---|
| Başlık+paragraf, liste, menü, çok sütun | v0.2.0'da çözülmüştü; testler korunuyor. |
| Farklı dillerdeki satırların tek blokta birleşmesi | **Düzeltildi:** iki satır da güvenilir biçimde farklı dilde algılanırsa birleştirilmez (`textblocks.py`). Kısa/belirsiz satırlarda etkisiz kalır. |
| Ortalanmış tek satır başlık | Yatayda ortadaysa `center` hizası verilir. |
| Bilingual'da boşluksuz metin (`Allrequiredfiles…`) | **[VARSAYIM]** OCR modeli küçük İngilizce yazıda boşluk düşürüyor; kodumuz satırları boşlukla birleştiriyor (kanıtlı). 18+ harflik boşluksuz parça görülürse sağlayıcıdan `source_text` (yalnızca boşluk eklenmiş hali) istenir; harf dizisi aynı değilse **reddedilir**. Yalnızca Gemini destekler. |
| Çok sütunlu blok **sırası** | Değiştirilmedi (yerleşimi etkilemez; yalnızca sağlayıcıya gidiş sırası). |
| Küçük yazı kaçırma | Bkz. §1, çözülmedi. |

## 3. Hız ve hata yönetimi (P0)

| Belirti | Neden | Düzeltme |
|---|---|---|
| "is busy" / kilitlenme | **[KOD]** İptalde `busy` yalnızca işçi iş parçacığı bitince açılıyordu; takılı bir HTTP isteği (≤40 sn) boyunca yeni işlem reddediliyordu. İş havuzu 2 parçacıktı. | İş kimliği (`job id`): iptal anında kilidi açar, eski işin sonucu/hatası **düşürülür**. Havuz 4. `_finish_job()` tek çıkış noktası. |
| Sonsuz bekleme | **[KOD]** Okuma zaman aşımı 40 sn sabit; deneme+bekleme toplamı sınırsızdı. | İstek zaman aşımı girdiyle ölçeklenir (≤45 sn), işlem üst sınırı 60 sn (`operation_timeout_seconds`), denetleyicide bekçi zamanlayıcı. |
| "Translating" kayboldu, sonuç yok | **[VARSAYIM]** Başarısız/boş sonuç sessizdi. | Her sonuç türü bildirim üretir; kısmi sonuç "Partial result…" ile bildirilir. |
| ~30 sn kısa gönderi | **Neden belirlenemedi.** Aday: yeniden denemeler, ya da düşünme (thinking) belirteçleri. | Diagnostics artık **API süresi, bekleme süresi, deneme sayısı, düşünme/çıktı belirteci sayısı** gösterir; bir sonraki yavaş denemede neden okunabilir. |
| İlk çeviri yavaş | Kısmen **[KANITLI]** tasarım gereği: OCR modeli ilk kullanımda yüklenir (ölçülüyor: "OCR initialisation"); Gemini model listesi ilk istekte alınıyordu. | Model, açılışta arka planda çözülür (RAM maliyeti yok). OCR yüklemesi **bilerek** ertelenmeye devam ediyor (boşta RAM'i korumak için). |
| F11 sonrası sonuç geliyor | **[KOD]** İptal bayrağı yalnızca bazı noktalarda denetleniyordu. | İş kimliği kontrolü sonucu her durumda düşürür. |

Ücretli sağlayıcıya otomatik geçiş yok; yedek yalnızca sizin işaretlediğiniz sağlayıcılara gider (testle korunuyor). **Dosyalar:** `main.py`, `translation_service.py`, `retry.py` (değişmedi), `providers/gemini.py`, `config.py`.

## 4. Overlay yaşam döngüsü (P0)

**Kök neden [KOD]:** katman `WindowStaysOnTopHint` ile açılıyor ve kaynak pencereyle hiçbir bağı yoktu; Alt+Tab'tan sonra da üstte kalıyordu.
**Düzeltme:** kaynak pencere (`GetForegroundWindow`) kaydedilir; yalnızca overlay/iş varken **400 ms'de bir** yoklanır (kanca yok, ekran yakalama yok). Kapanma koşulları: başka bir uygulamaya geçiş (kendi pencerelerimiz hariç tutulur), kaynak pencere küçültüldü/kapandı, ekran eklendi/çıkarıldı/geometri değişti. Çeviri sürerken kaynak değişirse iş iptal edilir ve sonucu gösterilmez. Fare tekerleği (etkileşimli modda) katmanı kapatır. F11 her zaman çalışır. Click-through ve odak davranışı korunur.
**Doğrulama:** karar mantığı ve denetleyici testleri (sahte Qt ile). `GetForegroundWindow`/`IsIconic` gerçek davranışı **Windows'ta denenmedi.**
**Sayfa kaydırma:** Güvenilir ve kancasız tespit **mümkün olmadı** (fare tekerleği için genel kanca gerekir; oyunlarda riskli bulunduğundan eklenmedi). Çözüm: etkileşimli katmanda tekerlek kapatır; click-through'da "Auto-hide after" ayarı kullanılabilir. **Kalan sınır.**

## 5. Overlay modları (P1)

| Mod | Düzeltme | Doğrulama |
|---|---|---|
| Smart Replace | Her zaman opak yama (adaptif renk kapalıyken bile; v0.2.0'da %92 saydamdı → arkadan görünme). Dolgu metin yüksekliğiyle ölçeklenir (başlıklar tam kapanır). Metin kırpılmaz. Atlanan metinler engel sayılır. | Yerleşim mantığı ✅ testli; çizim **Qt'de çalıştırılmadı.** |
| Floating Box | Orijinali kapatan kutu en az %92 opak (kaydırıcı yalnızca kapatmayan kutuları etkiler); arayüzde açıklandı. | `box_alpha` ✅ testli. |
| Below Original | Çevrilmeyen bloklar engel sayılır; yer yoksa üst/yan/panel. | ✅ (v0.2.0'daki hata testle gösterildi). |
| Bilingual | Kaynak/çeviri arasında ayırıcı çizgi, kaynakta soluk renk; boşluklar yukarıdaki `source_text` ile. | Ayırıcı payı testli; çizim Qt'de denenmedi. |

"Gereksiz büyük arka plan kutusu" için **neden kanıtlanamadı** (olası: aşırı birleştirilmiş bloklar); ekran görüntüsü olmadan başka değişiklik yapmadım.

## 6. Oyun uyumluluğu (P1)

CS2 (1280×960, 4:3): **kök neden kanıtlanamadı.** Güçlü aday **[VARSAYIM]**: çözünürlük masaüstünden farklı olduğunda oyun gerçek (exclusive) tam ekrandır ve bizim penceremizin **etkinleştirilmesi** oyunu etkisizleştirip masaüstüne düşürür (seçim ekranı ve katman `activateWindow()` çağırıyordu).
**Önlem:** kaynak pencere monitörü tamamen kaplıyorsa (`GetWindowRect` = monitör alanı; yalnızca geometri okunur) seçim ekranı ve katman **odak almadan** gösterilir (fare çalışır; Esc yerine sağ tık/F11). Yakalama başarısızsa Borderless/Windowed öneren bildirim gösterilir. Enjeksiyon/kanca/anti-cheat müdahalesi yok. **CS2'de doğrulanmadı; uyumluluk garantisi verilmez.** Exclusive fullscreen'de ekran görüntüsü alınamayabilir.

## 7. Çoklu monitör / DPI (P1)

Hesaplar (negatif koordinat, %100–200 ve kesirli ölçek) v0.2.0'daki testlerle korunuyor. "Küçük ikinci monitörde yavaş ve düşük kalite" için **kaynaktan neden bulunamadı**; olası neden düşük çözünürlüklü ekranda daha küçük yazı (OCR doğruluğu). Teşhis için Diagnostics'e **yakalama boyutu, ölçek, ekran adı ve seçilen alan** eklendi. Kod davranışı değiştirilmedi.

## 8. Diagnostics (P2)

**Memory n/a — kök neden [KOD]:** `GetCurrentProcess`/`GetProcessMemoryInfo` **`argtypes`/`restype` olmadan** çağrılıyordu; 64-bit sahte tanıtıcı 32-bit'e kesilince çağrı başarısız olup `None` dönüyordu. Düzeltme: açık prototipler (`kernel32.K32GetProcessMemoryInfo`, yedek `psapi`), hata nedeni "n/a (…)" içinde gösterilir. **Windows'ta çalıştırılmadı.**
Başarısız ve iptal edilen çalıştırmalar da kaydedilir (sonuç/hata türü, sağlayıcı/model, OCR başlangıç+işlem, API süresi, deneme, blok sayıları, toplam). Logda anahtar/ekran metni yok (testli).

## 9. Setup, Portable, GitHub Actions (P1)

**Setup'ın bulunamamasının kök nedeni [KOD, PowerShell semantiği]:** `build_windows.ps1` Inno Setup'ı `"$env:ProgramFiles(x86)\…"` ile arıyordu; PowerShell bunu `$env:ProgramFiles` + düz metin `(x86)` olarak ayrıştırır, yol hiç var olmaz, betik **yalnızca uyarı verip "başarılı"** bitiyordu. İş akışı da yalnızca "artifact" yüklüyordu, **Release'e dosya eklemiyordu.**
**Düzeltme:** `${env:ProgramFiles(x86)}` + `Get-Command ISCC.exe`; `-RequireInstaller` ile Setup yoksa **hata**; çıktı doğrulamaları; sürüm/etiket denetimi (`v0.2.1` ≠ `version.py` ise hata); `-TestInstaller` (sessiz kur → `--self-test` → kaldır); dosya adları `ScreenTranslator-v0.2.1-win-x64-Setup.exe`, `…-Portable.zip`, `SHA256SUMS.txt`; `if-no-files-found: error`; `softprops/action-gh-release` ile etikette Release'e otomatik ekleme (`fail_on_unmatched_files`).
**Doğrulama:** metin/YAML düzeyinde statik testler ✅. **Betik, Inno Setup ve workflow bu ortamda ÇALIŞTIRILMADI; Setup ve Portable paketleri ÜRETİLMEDİ.**

## 10. Korunanlar
Mevcut 154 test değişmeden geçiyor; ayarlar sayfası, kısayollar, iptal, kopyalama, sağ tık, click-through, Credential Manager akışı ve RAM tasarımı (OCR modeli ihtiyaç anında yüklenir) korundu. Bellek/CPU tarafında değişiklik yapılmadı; v0.2.1'deki ek kalite denetimleri CPU'da ihmal edilebilir (aşağıda).

## 11. Ölçümler (yalnızca bu sandbox, sentetik)
200 satırlık gruplama ≈ 35 → **56 ms** (dil denetimi eklendi), 40 satırlık sahte boru hattı ≈ 5,6 → **16 ms** (kalite denetimi), yerleşim 60 kutu ≈ 9–12 ms, 20 ardışık çalıştırmada bellek büyümesi yok (RSS 58,1 → 58,2 MB). Gerçek uygulama RAM/CPU/hız ölçümü **yapılmadı.**

## 12. Çalıştırılamayan testler
Windows'ta: kısayol kaydı, ön plan penceresi yoklama, tam ekran tespiti, Credential Manager, bellek sorgusu, PyInstaller/Inno/GitHub Actions. Gerçek Qt'de: tüm çizim, odaksız pencere bayrakları, tekerlek olayı, ayarlar penceresi. Gerçek API ile: model davranışı, onarım turunun etkisi. `tests/test_qt_smoke.py` içindeki 8 test sahte Qt (`tests/qt_stub.py`) üzerinde çalışır; bunlar Python mantığını sınar, Qt davranışını kanıtlamaz.

## 13. CI turu: `test_silent_uninstall_never_prompts_and_keeps_user_data` (AssertionError 2 != 1)
- **Kanıtlanan:** Gönderdiğim `installer.iss` içinde `MsgBox` tam **1** kez geçiyor (tüm yazım biçimleri aranarak doğrulandı) ve test Linux'ta ve açılmış zip kopyasında geçiyor. Windows CI'ın gördüğü dosyada 2 çağrı var; yani GitHub'daki `installer.iss`, zip'teki dosyayla **aynı değil**.
- **Doğrulanamayan:** GitHub deposunun alt sayfalarına/dosyalarına erişemedim (yalnızca depo ana sayfası okunabildi), bu yüzden fazladan çağrının nerede olduğunu **göremedim**. Olası nedenler (hepsi **[VARSAYIM]**): elle birleştirmede `CurUninstallStepChanged` prosedürünün çift kalması, eski `MsgBox`'ın kalması veya yorumda `MsgBox(` yazması. Depoda ayrıca zip'te olmayan kök `FAZ_01_REPORT.md` ve `.gitattributes` görünüyor: depo, zip'in birebir kopyası değil.
- **Test zayıflığı [KANITLI]:** Eski test yalnızca `#`/`;` yorum satırlarını eliyordu; Pascal `//`, `{ }`, `(* *)` yorumlarını ve büyük/küçük harf farkını bilmiyordu. Yani yorumdaki `MsgBox(` da sayılıyordu. Beklenen değer (1) **değiştirilmedi**; test artık yalnızca gerçek kodu inceliyor (`_pascal_code`), hata mesajı bulunan çağrıları listeliyor ve ek olarak şunları doğruluyor: tek `CurUninstallStepChanged`, `InitializeUninstall` yok, tek çağrı `if UninstallSilent then purge := False else purge := MsgBox(` kalıbının `else` dalında, `DelTree` yalnızca `if purge` sonrasında. Sahte bozuk dosyalarla denendi: yorum sayılmıyor; çift prosedür, ek `MsgBox` ve kaldırılmış sessiz kontrol yakalanıyor.
- **Sonuç:** Zip'teki `installer.iss` (tek çağrı, sessizde soru yok, veri korunur) depodakinin yerine geçtiğinde test geçmelidir. Depodaki dosya zip ile değiştirilmezse aynı hata sürer; bu bir test hatası değil gerçek bir yinelenen çağrıdır. **Windows'ta doğrulanmadı.**
- **Diğer CI/paketleme incelemesi:** `Stop-Tree` içindeki `taskkill` stderr çıktısı `$ErrorActionPreference="Stop"` altında istisna üretip asıl zaman aşımı hatasını gizleyebilirdi (düzeltildi); paketleme dosyalarında ASCII dışı bayt yok (testle korunuyor); iş akışı `main` her commit'inde, elle ve `v*` etiketinde çalışır, Release yalnızca etikette. Windows CI'da gerçek Qt kurulu olduğundan 8 sahte-Qt testi + 1 Linux'a özgü test = **9 atlanan test beklenen davranıştır**.

## 14. Etiket / `version.py` zorunluluğu (CI: "Tag v0.2.2 does not match version.py (0.2.1)")
- **Neden [KANITLI, kaynakta]:** İş akışındaki "Check tag against version.py" adımı ve betikteki `-ExpectedTag` kontrolü etiketle `version.py` eşit değilse derlemeyi durduruyordu (v0.2.0 paketleme düzeltmesinde benim eklediğim güvenlik kontrolüydü).
- **Çözüm:** İki kontrol de kaldırıldı. Etiket sürümü belirler (`Resolve version` adımı; `v` atılır, yalnızca dosya adı güvenliği doğrulanır, etiket adı betik metnine değil ortam değişkenine verilir). `build_windows.ps1 -Version` değeri: testlerden **sonra** çalışma kopyasındaki `version.py`'ye damgalanır (`tools/stamp_version.py`), `/DAppVersion` ile Setup'a ve dosya adlarına uygulanır, paketlenmiş exe'nin self-test çıktısındaki sürümün etiketle aynı olduğu doğrulanır. Etiket dışı derlemelerde sürüm `version.py`'den gelir.
- **Diğer engelleyici kontroller:** Testlerde sabit `0.2.1` değeri ve iş akışında yalnızca sürümle ilişkili `Verify the release assets` adımı vardı (artık çözümlenen sürümü kullanır); sabit değer testten çıkarıldı, böylece sürüm artırmak testleri bozmaz. Bırakılan tek doğrulama dosya adı güvenliğidir (ör. `/`, boşluk, `$(…)` içeren etiketler reddedilir).
- **Doğrulama:** Damgalama/normalizasyon mantığı (Python) ve iş akışı/betik yapısı Linux'ta testlerle doğrulandı. PowerShell betiği, workflow ve Release **Windows/GitHub'da çalıştırılmadı.**
