import unittest

from review_moments import highlights


def frames(*rows):
    return [dict(time=i * 60, kills=k, deaths=d, assists=a)
            for i, (k, d, a) in enumerate(rows)]


class ReviewMomentsTest(unittest.TestCase):
    def test_uses_deltas_and_keeps_windows_separate(self):
        data = frames((0, 0, 0), (0, 1, 1), (0, 2, 3), (1, 3, 3),
                      (1, 3, 7), (1, 3, 11), (1, 3, 13))
        good, risk = highlights(data)
        self.assertEqual(good[0], "03:00 – 06:00   参与 10 次击杀")
        self.assertIn("0 次击杀、10 次助攻，期间没有阵亡", good[1])
        self.assertEqual(risk[0], "00:00 – 03:00   阵亡 3 次")
        self.assertIn("1 次击杀、3 次助攻", risk[1])

    def test_only_final_or_no_activity(self):
        for data in (None, [], frames((1, 1, 3)), frames((0, 0, 0), (0, 0, 0)),
                     [{"time": 0}, dict(time=60, kills=4, deaths=3, assists=5)]):
            self.assertEqual(highlights(data), [])

    def test_corrupt_counts_and_gaps(self):
        data = frames((0, 0, 0), (2, 1, 5), (3, 1, 5))
        for changes in (dict(kills=1), dict(deaths=-1), dict(time=190), dict(time=0),
                        dict(assists=None), dict(kills=True)):
            self.assertEqual(highlights([*data[:-1], dict(data[-1], **changes)]), [])

    def test_short_last_frame_and_no_duplicate_highlight(self):
        data = frames((0, 0, 0), (2, 1, 1), (2, 2, 3))
        data[-1]["time"] = 99
        (moment,) = highlights(data)
        self.assertEqual(moment[0], "00:00 – 01:39   参与 5 次击杀")
        self.assertIn("阵亡 2 次", moment[1])

    def test_low_participation_can_still_review_deaths(self):
        (moment,) = highlights(frames((0, 0, 0), (0, 1, 1), (0, 2, 1)))
        self.assertIn("阵亡 2 次", moment[0])
