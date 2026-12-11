import unittest

from tiri_parrot.pcm_inventory import summarize


class PcmInventoryTests(unittest.TestCase):
    def test_counts_devices_without_exporting_names(self):
        report = summarize("00-00: private-name : playback 2 : capture 1\n"
                           "00-01: another : playback 1\n00-02: input : capture 1")
        self.assertEqual(report, {"source": "saved_proc_asound_pcm", "all_rows_recognized": True,
                                  "playback_devices_observed": 2, "capture_devices_observed": 2})

    def test_empty_partial_and_duplicate_listings(self):
        for text in ("", "unavailable", "00-00: some device", "00-00: name : playback 1\n?"):
            with self.subTest(text=text):
                self.assertFalse(summarize(text)["all_rows_recognized"])
        repeated = summarize("00-00: dev : playback 1\n00-00: dev : playback 1")
        self.assertFalse(repeated["all_rows_recognized"])
        self.assertEqual(repeated["playback_devices_observed"], 1)

    def test_conflicting_stream_counts_exclude_the_row(self):
        report = summarize("00-00: dev : playback 2 : playback 0\n00-01: mic : capture 1")
        self.assertFalse(report["all_rows_recognized"])
        self.assertEqual(report["playback_devices_observed"], 0)
        self.assertEqual(report["capture_devices_observed"], 1)

    def test_capture_only_does_not_imply_playback(self):
        report = summarize("00-00: playback 2 : capture 1")
        self.assertTrue(report["all_rows_recognized"])
        self.assertEqual(report["playback_devices_observed"], 0)
