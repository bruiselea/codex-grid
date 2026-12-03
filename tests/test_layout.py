import unittest

from codex_grid.layout import Rect, columns_for_preset, slots_for_preset, split_grid


class LayoutTests(unittest.TestCase):
    def test_six_column_layout_uses_whole_area(self):
        cells = split_grid(Rect(0, 0, 1919, 1040), 6, 6)
        self.assertEqual(6, len(cells))
        self.assertEqual(0, cells[0].left)
        self.assertEqual(1919, cells[-1].left + cells[-1].width)
        self.assertTrue(all(cell.height == 1040 for cell in cells))

    def test_twelve_grid_is_four_by_three(self):
        self.assertEqual(4, columns_for_preset("grid-12", 12))
        cells = split_grid(Rect(-1920, 0, 1920, 1080), 12, 4)
        self.assertEqual((-1920, 0, 480, 360), tuple(cells[0].__dict__.values()))
        self.assertEqual((-480, 720, 480, 360), tuple(cells[-1].__dict__.values()))

    def test_eight_grid_stays_four_by_two(self):
        for windows in (1, 8, 10):
            slots = slots_for_preset("grid-8", windows)
            columns = columns_for_preset("grid-8", windows)
            cells = split_grid(Rect(0, 0, 2560, 1368), slots, columns)
            self.assertEqual(8, len(cells))
            self.assertEqual(Rect(1920, 0, 640, 684), cells[3])
            self.assertEqual(Rect(0, 684, 640, 684), cells[4])

    def test_empty_layout(self):
        self.assertEqual([], split_grid(Rect(0, 0, 100, 100), 0, 3))

    def test_fixed_preset_keeps_empty_slots(self):
        self.assertEqual(6, slots_for_preset("columns-6", 3))
        self.assertEqual(12, slots_for_preset("grid-12", 4))
        self.assertEqual(14, slots_for_preset("grid-12", 14))

    def test_six_columns_by_two_rows(self):
        area = Rect(0, 0, 1200, 1200)
        cells = split_grid(area, 12, 6)
        self.assertEqual(Rect(0, 0, 200, 600), cells[0])
        self.assertEqual(Rect(1000, 0, 200, 600), cells[5])
        self.assertEqual(Rect(0, 600, 200, 600), cells[6])
        self.assertEqual(Rect(1000, 600, 200, 600), cells[11])
        self.assertEqual(6, columns_for_preset("vertical-6x2", 12))
        self.assertEqual(12, slots_for_preset("vertical-6x2", 3))


if __name__ == "__main__":
    unittest.main()
