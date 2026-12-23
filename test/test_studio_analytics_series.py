"""Analytics series keep their dates (for the chart's date labels) and never invent any."""
import unittest

from studio import analytics


class SeriesDatesTest(unittest.TestCase):
    def test_dates_are_passed_through_when_every_point_has_one(self):
        block = {"reach": 120, "reach_timeseries": [{"date": "2026-12-01", "value": 4}, {"date": "2026-12-02", "value": 9},
                                                      {"date": "2026-12-03", "value": 7}]}
        tiles, series = analytics.flatten(block)
        self.assertEqual([t["key"] for t in tiles], ["reach"])
        self.assertEqual(series[0]["values"], [4, 9, 7])
        self.assertEqual(series[0]["dates"], ["2026-12-01", "2026-12-02", "2026-12-03"])

    def test_no_dates_key_when_a_point_has_no_date(self):
        _, series = analytics.flatten({"views_timeseries": [{"date": "2026-12-01", "value": 1}, {"value": 2}, {"date": "x", "value": 3}]})
        self.assertEqual(series[0]["values"], [1, 2, 3])
        self.assertNotIn("dates", series[0])

    def test_plain_number_series_has_no_dates(self):
        _, series = analytics.flatten({"reach_series": [1, 2, 3]})
        self.assertEqual(series[0]["values"], [1, 2, 3])
        self.assertNotIn("dates", series[0])

    def test_dates_are_trimmed_with_values(self):
        pts = [{"date": f"2026-10-{(i % 28) + 1:02d}", "value": i} for i in range(70)]
        _, series = analytics.flatten({"reach_timeseries": pts})
        self.assertEqual(len(series[0]["values"]), 60)
        self.assertEqual(len(series[0]["dates"]), 60)
        self.assertEqual(series[0]["values"][-1], 69)


if __name__ == "__main__":
    unittest.main()
