# MANUAL TEST CHECKLIST — v0.2.0 (Windows 10/11 x64)

Hiçbir madde bu ortamda çalıştırılmadı. Her testin sonucunu işaretleyin; başarısızları FAZ_01_REPORT.md'ye not edin.
Kısaltma: **UI** = ayarlar penceresi, **Tray** = sistem tepsisi simgesi.

## A. Kurulum ve başlangıç
- [ ] 1. `packaging\build_windows.ps1` çalıştır. **Beklenen:** testler geçer, `dist\ScreenTranslator-Portable-v0.2.0-win-x64.zip` ve (Inno Setup kuruluysa) `ScreenTranslator-Setup-v0.2.0-win-x64.exe` oluşur; `SHA256SUMS.txt` yazılır.
- [ ] 2. Build çıktısındaki self-test satırlarını oku. **Beklenen:** `RESULT: OK`, `ocr ok ...` satırı; `WARNING: expected text not recognised` yok.
- [ ] 3. Python kurulu OLMAYAN temiz bir makinede Portable zip'i aç, `ScreenTranslator.exe` çalıştır. **Beklenen:** hata yok, tepside mavi "T" simgesi, ilk çalıştırmada ayarlar penceresi açılır.
- [ ] 4. Setup exe'yi çalıştır (yönetici istemeden). **Beklenen:** Başlat menüsü kısayolu; masaüstü ve "Start with Windows" seçenekleri işaretsiz gelir.
- [ ] 5. Uygulamayı kapat/aç, 5 kez. **Beklenen:** tek örnek çalışır (ikinci başlatma sessizce çıkar).
- [ ] 6. UI → *Diagnostics*: "Startup time" değerini not et. **Beklenen:** bir değer görünür (ms).

## B. Ayarlar ve arayüz
- [ ] 7. 7 sayfanın hepsini gez (Overview … Diagnostics). **Beklenen:** hiçbir sayfa kesilmez/taşmaz; 800×600 pencerede dikey kaydırma çalışır.
- [ ] 8. Pencereyi küçült (en az 720×480). **Beklenen:** içerik kaydırılabilir, düğmeler erişilebilir.
- [ ] 9. General → Theme: Light seç, Save. **Beklenen:** tüm pencere açık temaya geçer; simgeler okunur.
- [ ] 10. Pencereyi kapat (X). **Beklenen:** uygulama tepside çalışmaya devam eder; Tray → Open ile geri gelir.
- [ ] 11. Tray → Quit. **Beklenen:** simge kaybolur; Görev Yöneticisi'nde `ScreenTranslator.exe` kalmaz.

## C. Gemini ve çeviri motoru
- [ ] 12. Translation → API key gir, **Test API Connection**. **Beklenen:** ✓ API key, ✓ Model, ✓ Test translation ("Hello" → "Merhaba" benzeri).
- [ ] 13. **Refresh Models**. **Beklenen:** liste dolar; embedding/resim/ses modelleri yok; "Automatic" ilk sırada.
- [ ] 14. Model = Automatic bırak, bir çeviri yap. **Beklenen:** çalışır; Diagnostics → Engine/model gerçek model adını gösterir.
- [ ] 15. Manual model alanına `gemini-2.5-flash` (veya olmayan bir ad) yaz, çevir. **Beklenen:** ham JSON yok; "Selected model is unavailable. Choose another model…" bildirimi; yeniden deneme yapılmaz (log'da retry yok).
- [ ] 16. Geçersiz API anahtarı ile çevir. **Beklenen:** "The API key is missing, invalid, or lacks permission…" bildirimi.
- [ ] 17. Ağı kapat (uçak modu) ve çevir. **Beklenen:** "No internet connection."
- [ ] 18. Ağı aç; (mümkünse) 503 anında çevir. **Beklenen:** "Translation service is temporarily busy. Retrying..." görünür, en fazla 2 ek deneme, sonra anlaşılır hata.
- [ ] 19. Engine = Google Translate: 15 satırlık bir ekran çevir. **Beklenen:** çalışır veya anlaşılır "limiting requests" mesajı; istekler paralel değil (log: tek tek).
- [ ] 20. Engine = Gemini, Fallback hiçbiri işaretsiz; Gemini'yi bozup çevir. **Beklenen:** başka sağlayıcıya GİTMEZ, hata gösterilir.
- [ ] 21. Fallback = Google işaretle, Gemini'yi bozup çevir. **Beklenen:** Google ile çeviri tamamlanır; Diagnostics "(fallback)" der.
- [ ] 22. Çeviri sürerken *dismiss* kısayoluna bas. **Beklenen:** "Translation cancelled." bildirimi, overlay yok.

## D. Kısayollar
- [ ] 23. Varsayılanlar: Select area `Ctrl+Shift+F9`, Whole screen `Ctrl+Shift+F10`, dismiss `Ctrl+Shift+F11`. **Beklenen:** Overview'da üçü de "✓ active".
- [ ] 24. Shortcuts sayfasında bir alana tıkla, yeni kombinasyona bas, Save. **Beklenen:** yeni kısayol çalışır, eskisi çalışmaz.
- [ ] 25. İki eyleme aynı kombinasyonu ver, Save. **Beklenen:** "already used for …" uyarısı, kayıt yapılmaz.
- [ ] 26. Başka bir programın kullandığı bir global kısayolu ata (ör. başka uygulamada kayıtlı olan). **Beklenen:** "Not active: already used by another application" + tepsi bildirimi.
- [ ] 27. Kısayola basılı tut. **Beklenen:** tek işlem başlar (tekrarlayan basış yok sayılır).
- [ ] 28. Çeviri sürerken seçim kısayoluna bas. **Beklenen:** "Still translating… press … to cancel."
- [ ] 29. Eski ayarla (v0.1, `Ctrl+Alt+T`) güncelle. **Beklenen:** kısayollar `Ctrl+Shift+F9/F10`'a taşınır; özelleştirilmiş kısayol korunur.

## E. Yakalama, OCR, gruplama
- [ ] 30. Bir tarayıcı sayfasında alan seç ve çevir. **Beklenen:** seçim ekranı donuk görüntü gösterir; Enter tüm ekranı alır; Esc iptal eder.
- [ ] 31. Aşağıdaki cümleyi ekranda göster ve çevir: *All game files have been verified successfully. You can now launch the game and enjoy an improved gaming experience.* **Beklenen:** TEK kutu, tam cümle: "Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilir ve daha iyi bir oyun deneyiminin keyfini çıkarabilirsiniz." (benzeri), çakışma yok.
- [ ] 32. Başlık + paragraf içeren bir sayfa. **Beklenen:** başlık ayrı kutu, paragraf ayrı kutu.
- [ ] 33. Madde işaretli ve numaralı liste. **Beklenen:** her madde ayrı kutu, işaretler/numaralar korunur.
- [ ] 34. İki sütunlu sayfa. **Beklenen:** sütunlar birleşmez.
- [ ] 35. Oyun menüsü (Play / Options / Quit). **Beklenen:** her öğe bağımsız kutu.
- [ ] 36. Zaten Türkçe olan metin. **Beklenen:** kutu çıkmaz; log'da gönderilen blok sayısı düşer; hepsi Türkçeyse "No text requiring translation was found."
- [ ] 37. Yalnızca sayı/sürüm/marka içeren ekran. **Beklenen:** çevrilmez, kapatılmaz.
- [ ] 38. Türkçe + İngilizce karışık blok. **Beklenen:** Türkçe kısım bozulmaz.
- [ ] 39. Group modları: Smart / Paragraph / Line by Line. **Beklenen:** her biri tarif edildiği gibi davranır.
- [ ] 40. Japonca/Korece metin, varsayılan OCR profili. **Beklenen:** profil listesinde Japonca/Korece YOK (gerçek destek yok); Tesseract + dil paketi ile çalışır (kuruluysa).

## F. Overlay
- [ ] 41. Mode = Smart Replace, düz arka planlı arayüz. **Beklenen:** orijinal metin görünmez, yazı rengi/arka plan uyumlu, kenarlık yok.
- [ ] 42. Smart Replace, karmaşık/hareketli arka plan (oyun). **Beklenen:** okunabilir opak kutu.
- [ ] 43. Çeviri kutusu yazısı orijinalden belirgin küçük mü? **Beklenen:** hayır (Overlay → Font size ile ayarlanabilir).
- [ ] 44. Floating Box, Below Original, Bilingual modları. **Beklenen:** her biri tarif edildiği gibi; Below'da yer yoksa üst/yan alternatif.
- [ ] 45. Çok yoğun bir ekranda çevir. **Beklenen:** kutular üst üste binmez; sığmayanlar sağ üstte yan panelde; hiçbir çeviri kesilmez.
- [ ] 46. Ekranın en kenarındaki metni çevir. **Beklenen:** kutu ekran dışına taşmaz.
- [ ] 47. Kutuya tıkla. **Beklenen:** panoya kopyalanır ("Copied to clipboard").
- [ ] 48. Esc / sağ tık / boşluğa tık / dismiss kısayolu. **Beklenen:** overlay kapanır.
- [ ] 49. Overlay kapandıktan sonra yazı yazmayı dene. **Beklenen:** odak önceki uygulamaya döner.
- [ ] 50. Click-through aç. **Beklenen:** overlay fare/klavye almaz, altındaki uygulama kullanılabilir; dismiss kısayolu kapatır; Auto-hide çalışır.
- [ ] 51. Overlay sayfasındaki canlı önizleme. **Beklenen:** ayarlar değişince anında güncellenir ve gerçek overlay ile benzer görünür.

## G. Ekran düzenleri ve oyunlar
- [ ] 52. İkinci monitörde çevir (sol/üst konumda olsun → negatif koordinat). **Beklenen:** kutular doğru yerde.
- [ ] 53. Ölçek %100, %125, %150, %200. **Beklenen:** her birinde kutular orijinal metinle hizalı.
- [ ] 54. 16:9, 16:10, 21:9 (ultrawide) çözünürlük. **Beklenen:** hizalama bozulmaz.
- [ ] 55. Borderless Windowed oyun. **Beklenen:** overlay görünür, oyun girişleri overlay kapalıyken engellenmez.
- [ ] 56. Exclusive Fullscreen oyun. **Beklenen:** (bilinen sınırlama) overlay görünmeyebilir; README'deki uyarı doğru mu?

## H. Güvenlik ve gizlilik
- [ ] 57. Anahtarı kaydet; `~/.screen_translator\config.json` dosyasını aç. **Beklenen:** dosyada API anahtarı YOK.
- [ ] 58. Windows Credential Manager → Windows Credentials. **Beklenen:** `ScreenTranslator/gemini_api_key` kaydı var.
- [ ] 59. v0.1 config'i (içinde düz anahtar) ile başlat. **Beklenen:** anahtar Credential Manager'a taşınır, JSON'dan silinir, çeviri çalışır.
- [ ] 60. `logs\screen_translator.log` içinde anahtar, çevrilen/OCR metni ara. **Beklenen:** yok (yalnızca sayılar/süreler/hata türleri).
- [ ] 61. Log klasörünü uzun süre kullan. **Beklenen:** en fazla ~2 MB (512 KB × 4 dosya).
- [ ] 62. Disk'te ekran görüntüsü/önbellek dosyası ara. **Beklenen:** yok (Gemini model listesi önbelleği hariç, o gizli değildir).

## I. Performans ve kaynak
- [ ] 63. `tools\measure_windows.ps1` çalıştır. **Beklenen:** boşta çalışma kümesi (MB), boşta CPU (≈%0), çıkış sonrası kalan işlem 0 — değerleri rapora yaz.
- [ ] 64. 20 ardışık çeviri yap; Diagnostics → Memory'yi önce/sonra not et. **Beklenen:** sürekli artan bellek yok.
- [ ] 65. Aynı ekranı iki kez çevir. **Beklenen:** ikincisi önbellekten (Diagnostics hit sayısı artar, ağ isteği yok).
- [ ] 66. *Free OCR model after* = 1 dk; 2 dk bekle. **Beklenen:** Diagnostics "OCR model: not loaded"; sonraki çeviri çalışır (ilk seferde daha yavaş).
- [ ] 67. Cold start ve warm start süresini ölç (ilk açılış / tekrar). **Beklenen:** değerleri rapora yaz.

## J. Genel
- [ ] 68. General → Start with Windows (kurulu sürüm). **Beklenen:** oturum açınca simge tepside belirir, pencere açılmaz.
- [ ] 69. Portable: klasörü taşı. **Beklenen:** ayarlar `data\` klasöründe kalır; API anahtarı Credential Manager'da olduğu için yeni makinede yeniden girilir.
- [ ] 70. Kaldır (Setup). **Beklenen:** ayarları/anahtarı silme sorusu; Evet → `~/.screen_translator` ve kayıt silinir.
