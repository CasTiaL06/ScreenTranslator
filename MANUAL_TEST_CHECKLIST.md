# MANUAL TEST CHECKLIST — v0.2.1 (yalnızca değişen alanlar + kritik regresyonlar)

Önceki sürümün tam listesi: `docs/MANUAL_TEST_CHECKLIST_v0.2.0.md` (yeniden yapmanız gerekmez). Hiçbiri bu ortamda çalıştırılmadı.

## A. Paketleme (önce bunu yapın)
- [ ] 1. GitHub → Actions → *build-windows* → **Run workflow**, sonra `git tag v0.2.1 && git push origin v0.2.1`. **Beklenen:** iş yeşil biter; Release v0.2.1 altında `ScreenTranslator-v0.2.1-win-x64-Setup.exe`, `…-Portable.zip`, `SHA256SUMS.txt` bulunur. (Setup yoksa iş KIRMIZI olmalı.)
- [ ] 2. İndirdiklerinizin SHA256'sını `SHA256SUMS.txt` ile karşılaştırın. **Beklenen:** eşleşir.
- [ ] 3. Setup'ı kurun (yönetici istemeden), Başlat menüsünden açın, kaldırın. **Beklenen:** sorunsuz; kaldırırken ayarları silme sorusu gelir.
- [ ] 4. Portable zip'i temiz bir klasörde açın. **Beklenen:** çalışır, ayarlar `data\` altında.

## B. Eksik çeviri (P0)
- [ ] 5. Başlık listesi olan bir ekranı F10 ile çevirin (Download Complete, Performance Settings, Connection Status, Display Settings, System Information, PLAY, EXIT). **Beklenen:** hepsi Türkçe; Diagnostics → *Blocks* satırı "sent" ile "translated" farkını gösterir.
- [ ] 6. Uzun lisans metni/paragraf çevirin, 3 kez tekrarlayın. **Beklenen:** her seferinde tam ve aynı çeviri; "Partial result…" çıkarsa hangi sayılarla çıktığını Diagnostics'ten not edin.
- [ ] 7. Aynı ekranı iki kez çevirin. **Beklenen:** ikinci çeviri anlık (cache hit artar).
- [ ] 8. Diagnostics → *Result* / *Blocks* / *API*: değerleri not edin. **Beklenen:** sayılar tutarlı (satır → blok → atlanan → gönderilen → çevrilen → gösterilen).
- [ ] 9. Bilingual modunda boşluksuz okunan bir metin deneyin. **Beklenen:** kaynak metin boşluklu görünür (yalnızca Gemini).

## C. Hız / iptal (P0)
- [ ] 10. Kısa bir sosyal medya gönderisini çevirin ve süreyi ölçün; **30 sn'yi aşarsa** Diagnostics → *API* satırını (ms, deneme, düşünme belirteci) bana iletin.
- [ ] 11. Çeviri sürerken `Ctrl+Shift+F11`. **Beklenen:** "Translation cancelled."; hemen yeni çeviri başlatılabilir ("still translating" uyarısı yok); iptal edilen sonuç sonradan çıkmaz.
- [ ] 12. Ağı kesip çevirin. **Beklenen:** "No internet connection." ve kilit yok.
- [ ] 13. Geçersiz model adıyla çevirin. **Beklenen:** "Selected model is unavailable…", ham JSON yok.

## D. Overlay yaşam döngüsü (P0)
- [ ] 14. Oyunda çevirin → Alt+Tab ile tarayıcıya geçin. **Beklenen:** oyun çevirisi kapanır, tarayıcının üstünde kalmaz.
- [ ] 15. Çevirdikten sonra kaynak pencereyi küçültün/kapatın. **Beklenen:** overlay kapanır.
- [ ] 16. Çeviri sürerken Alt+Tab. **Beklenen:** iş iptal edilir, sonuç sonradan gelmez.
- [ ] 17. Etkileşimli overlay açıkken fare tekerleği. **Beklenen:** overlay kapanır.
- [ ] 18. Click-through açıkken `Ctrl+Shift+F11`. **Beklenen:** kapanır; Alt+Tab davranışı aynı.
- [ ] 19. Ekran çözünürlüğünü/ikinci monitörü değiştirin. **Beklenen:** açık overlay kapanır.

## E. Overlay modları
- [ ] 20. Aynı ekranı 4 modda çevirin. **Beklenen:** Smart Replace'te orijinal görünmez; Floating'de arkadaki İngilizce okunabilirliği bozmaz; Below, sonraki başlıkları/paragrafları kapatmaz; Bilingual'da iki metin çizgiyle ayrılır; kutular çakışmaz, metin kesilmez.
- [ ] 21. Ortalanmış çok satırlı başlık. **Beklenen:** hiza ve boyut korunur.

## F. Oyun ve ekranlar
- [ ] 22. CS2 1280×960 (4:3), önce *Fullscreen Windowed*, sonra *Fullscreen*: `Ctrl+Shift+F9/F10`. **Beklenen:** oyun masaüstüne düşmemeli; düşerse Diagnostics → *Capture* satırı ve oyun modunu not edin.
- [ ] 23. Jurassic World Evolution 3 yoğun metin ekranı. **Beklenen:** tam çeviri, kasma yok.
- [ ] 24. Küçük ikinci monitörde çevirin; Diagnostics → *Capture* ve süreleri not edin.

## G. Diagnostics ve regresyon
- [ ] 25. Diagnostics → *Memory (this process)*. **Beklenen:** MB değeri (n/a ise parantezdeki nedeni iletin).
- [ ] 26. Başarısız bir çeviriden sonra Diagnostics. **Beklenen:** *Result* hata türünü gösterir.
- [ ] 27. Boşta RAM/CPU ve 5 çeviri sonrası RAM (önceki: 124,2 MB / %0 / 112 MB). **Beklenen:** belirgin artış yok.
- [ ] 28. Kısayollar, panoya kopyalama, sağ tık kapatma, Credential Manager, ayarlar menüsü. **Beklenen:** önceki gibi çalışır.
