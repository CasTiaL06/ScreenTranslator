# Screen Translator v0.2.0

Windows için arka planda çalışan ekran çeviri aracı: **kısayol → ekran yakalama → yerel OCR → çeviri → şeffaf katman**.
Arayüz dili İngilizcedir. Oyunlarda (Borderless Windowed), masaüstü uygulamalarında ve web sitelerinde kullanılır.

> **Durum:** Kaynak kod ve 154 otomatik test hazır. Windows'ta çalıştırma, gerçek Qt arayüzü ve Setup/Portable paketleri bu geliştirme ortamında **üretilemedi/test edilemedi** (bkz. `FAZ_01_REPORT.md`). İlk adım olarak aşağıdaki build'i Windows'ta çalıştırın.

## Kullanım (paketlenmiş sürüm)
1. `ScreenTranslator-Setup-v0.2.0-win-x64.exe` ile kurun **veya** `ScreenTranslator-Portable-v0.2.0-win-x64.zip` dosyasını açıp `ScreenTranslator.exe` çalıştırın. Python gerekmez.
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
Betik: venv → bağımlılıklar → testler → PyInstaller (one-folder) → paketlenmiş exe `--self-test` → Portable zip → Inno Setup varsa Setup exe → `dist\SHA256SUMS.txt`.
CI için `.github/workflows/build-windows.yml` (elle veya `v*` etiketiyle).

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
- Hedef dilde olan metinler ve sayı/sürüm/yol/marka gibi çevrilmeyecek metinler yerelde elenir.
- **Automatic** mod ve **yedek motor** yalnızca sizin işaretlediğiniz sağlayıcıları kullanır; başka sağlayıcıya sessizce geçilmez.
- Geçici hatalarda en fazla 2 ek deneme (üstel geri çekilme); kalıcı hatalar (anahtar, model yok, kota) tekrarlanmaz.
- API anahtarı Windows Credential Manager'dadır; `config.json`'a yazılmaz. v0.1'den kalan düz metin anahtar doğrulanarak taşınır.
- Ayarlar: `%USERPROFILE%\.screen_translator\` (Portable: `.\data\`). Loglar `logs\` altında, 512 KB × 3 ile sınırlı; anahtar/ekran metni içermez.
- Çeviri önbelleği yalnızca bellekte tutulur.

## OCR dilleri (gerçek durum)
Varsayılan RapidOCR: **İngilizce + Çince** (Almanca/Fransızca/İspanyolca metin kullanıcı testinde çalıştı). Japonca, Korece, Kiril, Arapça için ya Tesseract (+ dil paketleri) ya da `requirements-optional.txt` içindeki `rapidocr` v3 (ilk kullanımda model indirir) gerekir; arayüz desteklenmeyen dilleri listelemez.

## Bilinen sınırlar
Exclusive Fullscreen oyunlarda katman görünmeyebilir; anti-cheat uyumluluğu garanti edilmez. Tüm liste: `FAZ_01_REPORT.md → Known Limitations`.

## Dosya yapısı
`main.py` denetleyici · `pipeline.py` OCR→çeviri akışı · `translation_service.py` + `providers/` motorlar · `textblocks.py` gruplama · `langdetect_local.py` dil filtresi · `overlay_layout.py` yerleşim · `overlay*.py`, `capture.py`, `ui/` Qt katmanı · `hotkey_core.py`, `hotkeys.py` kısayollar · `config.py`, `secrets_store.py` ayarlar · `packaging/`, `tools/`, `tests/`.
