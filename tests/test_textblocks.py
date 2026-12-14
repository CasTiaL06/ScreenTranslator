import unittest

from textblocks import GroupMode, Kind, Line, clean_lines, group, single_blocks


def L(text, x, y, w, h, c=0.95):
    return Line(text, x, y, w, h, c)


class GroupingTests(unittest.TestCase):
    def test_regression_split_sentence_stays_one_block(self):
        """FAZ01 §7: 'All game files ... experience.' wrapped over two OCR lines must be ONE block."""
        lines = [L("All game files have been verified successfully. You can now launch the", 100, 100, 520, 22),
                 L("game and enjoy an improved gaming experience.", 100, 126, 340, 22)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual(len(blocks), 1)
        self.assertIn("launch the game and enjoy", blocks[0].text)

    def test_regression_height_jitter_between_wrapped_lines(self):
        """OCR boxes of two wrapped lines often differ in height (ascenders/descenders)."""
        lines = [L("All game files have been verified successfully. You can now launch the", 100, 100, 520, 24),
                 L("game and enjoy an improved gaming experience.", 100, 128, 340, 17)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual(len(blocks), 1)

    def test_regression_inputs_that_broke_v01(self):
        """Measured against the v0.1 grouping: it split these into 2 blocks (jitter > 40 %, gap >= 1 line)."""
        wide_jitter = [L("All game files have been verified successfully. You can now launch the", 100, 100, 520, 26),
                       L("game and enjoy an improved gaming experience.", 100, 130, 340, 15)]
        loose = [L("You can now launch the", 100, 100, 300, 22), L("game and enjoy it.", 100, 144, 200, 22)]
        indented = [L("All game files have been verified successfully. You can now launch the", 100, 100, 520, 22),
                    L("game and enjoy an improved gaming experience.", 190, 126, 340, 22)]
        for lines in (wide_jitter, loose, indented):
            self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 1)

    def test_continuation_with_larger_gap_still_joined(self):
        lines = [L("You can now launch the", 100, 100, 300, 22), L("game and enjoy it.", 100, 138, 200, 22)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 1)

    def test_heading_separated_from_paragraph(self):
        lines = [L("Installation Complete", 100, 40, 320, 36),
                 L("The game has been installed and is ready to play on your computer.", 100, 90, 560, 22),
                 L("You may close this window now.", 100, 116, 330, 22)]
        blocks = group(clean_lines(lines), GroupMode.SMART, (1280, 720))
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0].kind, Kind.HEADING)
        self.assertEqual(blocks[1].n_lines, 2)

    def test_same_size_title_not_merged_into_paragraph(self):
        lines = [L("Quick Start", 100, 40, 140, 22),
                 L("Press the button below to begin the guided setup of your device.", 100, 68, 560, 22)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 2)

    def test_bullets_stay_separate_and_keep_markers(self):
        lines = [L("• First item here", 100, 180, 200, 22), L("• Second item that wraps", 100, 206, 260, 22),
                 L("onto another line", 118, 232, 150, 22), L("• Third", 100, 258, 80, 22)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual([b.kind for b in blocks], [Kind.BULLET] * 3)
        self.assertEqual(blocks[1].text, "• Second item that wraps onto another line")
        self.assertTrue(all(b.text.startswith("•") for b in blocks))

    def test_stray_bullet_glyph_attached_to_text(self):
        lines = [L("•", 100, 100, 10, 20), L("Enable shadows", 118, 100, 160, 22)]
        cleaned = clean_lines(lines)
        self.assertEqual(len(cleaned), 1)
        self.assertTrue(cleaned[0].text.startswith("• Enable"))

    def test_numbered_list_items_separate(self):
        lines = [L("1. Download the file", 100, 100, 200, 22), L("2. Run the installer", 100, 126, 200, 22)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual([b.kind for b in blocks], [Kind.NUMBERED, Kind.NUMBERED])

    def test_multi_column_not_merged(self):
        lines = [L("Left column first line of text", 50, 100, 300, 22), L("Right column first line of text", 700, 100, 320, 22),
                 L("Left column second line here", 50, 126, 290, 22), L("Right column second line here", 700, 126, 310, 22)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual(len(blocks), 2)
        for b in blocks:
            self.assertEqual(b.n_lines, 2)
            self.assertFalse("Left" in b.text and "Right" in b.text)

    def test_menu_items_independent(self):
        lines = [L("Play", 700, 100, 60, 24), L("Options", 700, 140, 90, 24), L("Quit", 700, 180, 50, 24)]
        blocks = group(clean_lines(lines), GroupMode.SMART)
        self.assertEqual(len(blocks), 3)
        self.assertTrue(all(b.kind is Kind.MENU for b in blocks))

    def test_label_value_not_merged(self):
        lines = [L("Resolution:", 100, 100, 110, 22), L("1920 x 1080 pixels at sixty hertz", 100, 126, 300, 22)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 2)

    def test_modes(self):
        lines = [L("Two line paragraph text goes on and", 100, 100, 340, 22), L("continues on the next line.", 100, 126, 250, 22)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.LINE)), 2)
        self.assertEqual(len(group(clean_lines(lines), GroupMode.PARAGRAPH)), 1)
        self.assertEqual(len(single_blocks(clean_lines(lines))), 2)

    def test_unique_block_ids_and_line_ids(self):
        lines = [L(f"Line number {i} of text", 100, 100 + 60 * i, 200, 22) for i in range(8)]
        cleaned = clean_lines(lines)
        blocks = group(cleaned, GroupMode.LINE)
        self.assertEqual(len({b.id for b in blocks}), len(blocks))
        self.assertEqual(len({l.id for l in cleaned}), len(cleaned))

    def test_cleaning_filters_noise_and_duplicates(self):
        lines = [L("Hello world", 10, 10, 100, 20, 0.95), L("Hello world", 11, 10, 100, 20, 0.80),
                 L("|||", 10, 40, 20, 20, 0.9), L("x", 10, 70, 8, 20, 0.2), L("Real text", 10, 100, 80, 20, 0.3)]
        out = clean_lines(lines, min_conf=0.5)
        self.assertEqual([l.text for l in out], ["Hello world"])

    def test_coordinates_preserved(self):
        lines = [L("Hello there", 123.5, 77.25, 99.0, 21.0)]
        b = group(clean_lines(lines), GroupMode.SMART)[0]
        self.assertEqual((b.x, b.y, b.w, b.h), (123.5, 77.25, 99.0, 21.0))

    def test_technical_text_kept_separate(self):
        lines = [L("C:\\Games\\Steam\\game.exe", 100, 100, 260, 22), L("The game could not be started.", 100, 126, 280, 22)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 2)


if __name__ == "__main__":
    unittest.main()
