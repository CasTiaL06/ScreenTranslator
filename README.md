# Screen Translator v0.2.1

Windows için arka planda çalışan ekran çeviri aracı: **kısayol → ekran yakalama → yerel OCR → çeviri → şeffaf katman**.
Arayüz dili İngilizcedir. Oyunlarda (Borderless Windowed), masaüstü uygulamalarında ve web sitelerinde kullanılır.

> **Durum (v0.2.1):** Kaynak kod ve 227 otomatik test hazır (Linux'ta 226 çalışır, 1 Windows'a özgü test atlanır; Windows'ta gerçek Qt kurulu olduğundan sahte-Qt testleri atlanır). Windows'ta çalıştırma, gerçek Qt arayüzü, gerçek API ve Setup/Portable paketleri bu geliştirme ortamında **üretilemedi/test edilemedi**. Hata ayrıntıları ve kanıt düzeyleri: `BUGFIX_REPORT.md`; değişenler: `CHANGELOG.md`; test listesi: `MANUAL_TEST_CHECKLIST.md`.

## Kullanım (paketlenmiş sürüm)
1. GitHub → **Releases → v0.2.1 → Assets** bölümünden `ScreenTranslator-v0.2.1-win-x64-Setup.exe` ile kurun **veya** `ScreenTranslator-v0.2.1-win-x64-Portable.zip` dosyasını açıp `ScreenTranslator.exe` çalıştırın. Python gerekmez. Doğrulama için `SHA256SUMS.txt`.
2. İlk açılışta **Translation** sayfasından Gemini API anahtarınızı girin (aistudio.google.com/apikey) → **Test API Connection**. Anahtar istemiyorsanız Engine = *Google Translate (unofficial)*.
3. Kısayollar (Shortcuts sayfasından değişir):

| Eylem | Varsayılan |
|---|---|
| Alan seç ve çevir | `Ctrl+Shift+F9` (Enter = tüm ekran, Esc = iptal) |
| Tüm ekranı çevir | `Ctrl+Shift+F10` |
| Overlay'i kapat / çeviriyi iptal et | `Ctrl+Shift+F11` |

Kutuya tıklamak çeviriyi panoya kopyalar. Pencereyi kapatmak uygulamayı tepsiye indirir; çıkmak için Tray → Quit.

## Windows'ta build (geliştirici)
```powershell
# Python 3.12 x64 gerekir (3.13/3.14 desteklenen sürüm değildir)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```
Betik: venv → bağımlılıklar → testler → PyInstaller (one-folder) → paketlenmiş exe `--self-test` → Portable zip → Inno Setup → `dist\SHA256SUMS.txt`. `-RequireInstaller` ile Setup üretilemezse **hata verir** (CI her zaman bunu kullanır); `-TestInstaller` Setup'ı sessizce kurup self-test'i çalıştırır ve kaldırır.

**Sürüm yayınlama:** İstediğiniz etiketi oluşturup gönderin (ör. `git tag v0.2.2 && git push origin v0.2.2`) veya GitHub'da *Releases → Draft a new release* ile yeni bir etiket oluşturun. `version.py` dosyasını **elle değiştirmenize gerek yoktur**: etiket (`v` öneki atılarak) uygulamanın sürümü olur ve `ScreenTranslator-v<sürüm>-win-x64-Setup.exe`, `…-Portable.zip` dosya adlarına, kurulum sürümüne ve exe'nin bildirdiği sürüme (self-test ile doğrulanır) uygulanır. Etiket ile `version.py` karşılaştırılmaz. Etiketteki karakterler yalnızca dosya adı için güvenli olmalıdır (harf, rakam, `. _ + -`).
`.github/workflows/build-windows.yml` **`main` dalına yapılan her commit'te**, elle (*Run workflow*) ve `v*` etiketinde çalışır; her çalıştırma testleri, PyInstaller'ı, Portable/Setup paketlerini ve Setup kur/kaldır testini yapıp artifact yükler. Release'e dosya yalnızca `v*` etiketinde eklenir; paket üretilemezse workflow başarısız olur. `main` ve elle çalıştırmalarda sürüm `version.py` içindeki değerdir. (Windows'ta tam bir yeşil çalıştırma henüz doğrulanmadı.)

## Kaynaktan çalıştırma
```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py            # --debug: konsola log, --minimized: pencere açmadan
```
Testler: `python -m unittest discover -s tests -t .` · Statik kontrol: `python tools/check_names.py` · Ölçüm: `python tools/benchmark.py`
(Qt kurulu değilse 5 test sahte Qt ile çalışır; bu gerçek Qt testi değildir.)

## Önemli davranışlar
- **OCR yerel çalışır**; ekran görüntüsü hiçbir yere gönderilmez ve diske yazılmaz. Sağlayıcıya yalnızca tanınan metin gider.
- Hedef dilde olan metinler ve sayı/sürüm/yol/bilinen kısaltma gibi çevrilmeyecek metinler yerelde elenir; kısa yabancı başlıklar (ör. *Display Settings*, *PLAY*) elenmez.
- Sağlayıcı sonucu denetlenir: aynen bırakılmış, kısalmış veya yarı çevrilmiş bloklar için bir kez zorunlu yeniden deneme yapılır; hâlâ sorunluysa **"Partial result…"** bildirimi gösterilir.
- Overlay, çeviri yapılan pencereye bağlıdır: başka uygulamaya geçince, pencere küçülünce/kapanınca veya ekran yapılandırması değişince kapanır. `Ctrl+Shift+F11` her zaman çalışır.
- Tam ekran oyunlarda seçim/overlay pencereleri odak almaz (oyunun masaüstüne düşmesini önlemek için); bu durumda Esc yerine sağ tık / `Ctrl+Shift+F11` kullanın.
- **Automatic** mod ve **yedek motor** yalnızca sizin işaretlediğiniz sağlayıcıları kullanır; başka sağlayıcıya sessizce geçilmez.
- Geçici hatalarda en fazla 2 ek deneme (üstel geri çekilme); kalıcı hatalar (anahtar, model yok, kota) tekrarlanmaz.
- API anahtarı Windows Credential Manager'dadır; `config.json`'a yazılmaz. v0.1'den kalan düz metin anahtar doğrulanarak taşınır.
- Ayarlar: `%USERPROFILE%\.screen_translator\` (Portable: `.\data\`). Loglar `logs\` altında, 512 KB × 3 ile sınırlı; anahtar/ekran metni içermez.
- Çeviri önbelleği yalnızca bellekte tutulur.

## OCR dilleri (gerçek durum)
Varsayılan RapidOCR: **İngilizce + Çince** (Almanca/Fransızca/İspanyolca metin kullanıcı testinde çalıştı). Japonca, Korece, Kiril, Arapça için ya Tesseract (+ dil paketleri) ya da `requirements-optional.txt` içindeki `rapidocr` v3 (ilk kullanımda model indirir) gerekir; arayüz desteklenmeyen dilleri listelemez.

## Bilinen sınırlar
Exclusive Fullscreen oyunlarda katman görünmeyebilir; anti-cheat uyumluluğu garanti edilmez. Tüm liste: `BUGFIX_REPORT.md` ve `docs/FAZ_01_REPORT_v0.2.0.md`.

## Dosya yapısı
`main.py` denetleyici · `pipeline.py` OCR→çeviri akışı · `translation_service.py` + `providers/` motorlar · `textblocks.py` gruplama · `langdetect_local.py` dil filtresi · `overlay_layout.py` yerleşim · `overlay*.py`, `capture.py`, `ui/` Qt katmanı · `hotkey_core.py`, `hotkeys.py` kısayollar · `config.py`, `secrets_store.py` ayarlar · `packaging/`, `tools/`, `tests/`.
