import random
import unittest

from geometry import (Rect, clamp_rect, local_to_global, logical_to_pixel, pixel_to_local, scale_factors)
from overlay_layout import (LayoutItem, LayoutSettings, Mode, approx_measure, check_layout, layout, px_ladder)

SCREEN = Rect(0, 0, 1280, 720)
LONG = "Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilir ve daha iyi bir oyun deneyiminin keyfini çıkarabilirsiniz."


def item(i, x, y, w, h, text=LONG, **kw):
    return LayoutItem(f"B{i}", Rect(x, y, w, h), text, line_h=h, **kw)


class CollisionTests(unittest.TestCase):
    def test_regression_two_tight_blocks_do_not_overlap(self):
        items = [item(1, 100, 100, 300, 22), item(2, 100, 130, 200, 22, "Başka bir metin kutusu burada"),
                 item(3, 450, 100, 80, 22, "Oynat")]
        for mode in Mode:
            res = layout(items, SCREEN, LayoutSettings(mode=mode))
            self.assertEqual(check_layout(res, SCREEN), [], mode)
            self.assertEqual({p.id for p in res.placed + res.panel}, {"B1", "B2", "B3"})

    def test_randomised_stress_all_modes(self):
        rnd = random.Random(7)
        for trial in range(25):
            items = []
            for i in range(rnd.randint(5, 30)):
                w, h = rnd.randint(40, 380), rnd.choice([16, 20, 24, 32])
                items.append(item(i, rnd.randint(0, 1280 - w), rnd.randint(0, 720 - h), w, h,
                                  "Çeviri metni " * rnd.randint(1, 12)))
            # remove items whose ORIGINALS already overlap (OCR does not produce overlapping blocks)
            clean = []
            for it in items:
                if not any(it.rect.intersects(o.rect) for o in clean):
                    clean.append(it)
            for mode in Mode:
                res = layout(clean, SCREEN, LayoutSettings(mode=mode))
                self.assertEqual(check_layout(res, SCREEN), [], f"trial {trial} mode {mode}")
                self.assertEqual({p.id for p in res.placed + res.panel}, {c.id for c in clean},
                                 "no item may be lost")

    def test_impossible_layout_falls_back_to_panel_without_loss_or_clipping(self):
        tiny = Rect(0, 0, 700, 300)
        items = [item(i, 10 + (i % 6) * 110, 10 + (i // 6) * 30, 100, 24, LONG) for i in range(18)]
        res = layout(items, tiny, LayoutSettings())
        self.assertTrue(res.panel, "panel expected when nothing fits in context")
        self.assertEqual(check_layout(res, tiny), [])
        self.assertEqual({p.id for p in res.placed + res.panel}, {i.id for i in items})

    def test_dense_screen_stays_valid(self):
        dense = [item(i, 20 + (i % 8) * 230, 20 + (i // 8) * 36, 200, 24, "Çok uzun bir çeviri metni burada yer alıyor " * 3)
                 for i in range(96)]
        for mode in (Mode.REPLACE, Mode.BELOW):
            res = layout(dense, Rect(0, 0, 1920, 1080), LayoutSettings(mode=mode))
            self.assertEqual(check_layout(res, Rect(0, 0, 1920, 1080)), [], mode)
            self.assertEqual(len(res.placed) + len(res.panel), len(dense))

    def test_screen_boundaries_respected(self):
        items = [item(1, 1270, 710, 10, 10, "Kenar"), item(2, 0, 0, 20, 14, "Sol üst köşe metni burada")]
        res = layout(items, SCREEN, LayoutSettings())
        self.assertEqual(check_layout(res, SCREEN), [])
        for p in res.placed:
            self.assertTrue(SCREEN.contains(p.rect, eps=0.6))

    def test_text_never_smaller_than_original_estimate_when_room_exists(self):
        res = layout([item(1, 100, 100, 600, 24, "Merhaba dünya")], SCREEN, LayoutSettings())
        self.assertGreaterEqual(res.placed[0].font_px, round(24 * 0.84))

    def test_never_below_minimum_font(self):
        res = layout([item(i, 10, 10 + i * 26, 90, 22) for i in range(25)], Rect(0, 0, 400, 700), LayoutSettings(min_font_px=10))
        for p in res.placed + res.panel:
            self.assertGreaterEqual(p.font_px, 10)

    def test_replace_mode_covers_original_when_it_fits(self):
        res = layout([item(1, 100, 100, 300, 24, "Merhaba")], SCREEN, LayoutSettings(mode=Mode.REPLACE))
        p = res.placed[0]
        self.assertEqual(p.placement, "replace")
        self.assertTrue(p.covers_original)
        self.assertTrue(p.rect.contains(Rect(100, 100, 300, 24)))

    def test_below_mode_keeps_original_visible(self):
        res = layout([item(1, 100, 100, 300, 24, "Merhaba dünya")], SCREEN, LayoutSettings(mode=Mode.BELOW))
        p = res.placed[0]
        self.assertGreaterEqual(p.rect.y, 124)
        self.assertFalse(p.covers_original)

    def test_bilingual_reserves_room_for_both_texts(self):
        it = LayoutItem("B1", Rect(100, 100, 300, 22), "Merhaba dünya", orig_text="Hello world", line_h=22)
        res = layout([it], SCREEN, LayoutSettings(mode=Mode.BILINGUAL))
        self.assertEqual(check_layout(res, SCREEN), [])
        self.assertEqual(res.placed[0].orig_text, "Hello world")

    def test_font_scale_setting(self):
        small = layout([item(1, 100, 100, 600, 24, "Merhaba")], SCREEN, LayoutSettings(font_scale=0.8)).placed[0].font_px
        big = layout([item(1, 100, 100, 600, 24, "Merhaba")], SCREEN, LayoutSettings(font_scale=1.4)).placed[0].font_px
        self.assertLess(small, big)

    def test_px_ladder(self):
        lad = px_ladder(24, 10)
        self.assertEqual(lad[0], 24)
        self.assertEqual(lad[-1], 10)
        self.assertEqual(lad, sorted(set(lad), reverse=True))

    def test_measure_matches_for_placed_text(self):
        res = layout([item(1, 100, 100, 200, 22)], SCREEN, LayoutSettings())
        p = res.placed[0]
        _, h = approx_measure(p.text, p.font_px, p.rect.w - 8, False)
        self.assertLessEqual(h + 8, p.rect.h + 0.6)


class GeometryTests(unittest.TestCase):
    def test_dpi_round_trip_200_percent(self):
        sx, sy = scale_factors(3840, 2160, 1920, 1080)
        self.assertEqual((sx, sy), (2.0, 2.0))
        sel = Rect(100.5, 50.25, 400, 200)
        px = logical_to_pixel(sel, sx, sy, 3840, 2160)
        back = pixel_to_local(px, (sel.x - sel.x, sel.y - sel.y), sx, sy)
        self.assertAlmostEqual(back.w, sel.w, delta=1 / sx)

    def test_fractional_scale_125_and_150_percent(self):
        for pix, geo in (((1920, 1080), (1536, 864)), ((2880, 1800), (1920, 1200))):
            sx, sy = scale_factors(*pix, *geo)
            full = logical_to_pixel(Rect(0, 0, geo[0], geo[1]), sx, sy, *pix)
            self.assertEqual((full.w, full.h), pix)                  # no drift at the far edge
            r = logical_to_pixel(Rect(333, 111, 555, 222), sx, sy, *pix)
            loc = pixel_to_local(r, (333, 111), sx, sy)
            self.assertAlmostEqual(loc.w, 555, delta=1.5 / sx)

    def test_ocr_box_to_overlay_coordinates(self):
        loc = pixel_to_local(Rect(200, 100, 400, 40), (100, 50), 2.0, 2.0)
        self.assertEqual((loc.x, loc.y, loc.w, loc.h), (200, 100, 200, 20))

    def test_negative_monitor_origin(self):
        self.assertEqual(local_to_global(10, 20, (-1920, 0)), (-1910, 20))
        self.assertEqual(local_to_global(10, 20, (0, -1080)), (10, -1060))

    def test_aspect_ratios_scale_independently(self):
        for pix, geo in (((3440, 1440), (3440, 1440)), ((1600, 1000), (1600, 1000)), ((1024, 768), (1024, 768))):
            sx, sy = scale_factors(*pix, *geo)
            self.assertEqual((sx, sy), (1.0, 1.0))

    def test_clamp(self):
        r = clamp_rect(Rect(-5, 700, 100, 50), SCREEN)
        self.assertTrue(SCREEN.contains(r))


if __name__ == "__main__":
    unittest.main()
