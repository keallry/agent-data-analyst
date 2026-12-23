"""在 offball.py 同目录运行 python -m unittest -v test_offball。"""
import io
import json
import tempfile
import unittest
from pathlib import Path

from offball import analyze_csv, summary, build_documents, render_html, create_app, export

HEADER = ("player_id,half,elapsed_seconds,interval_seconds,interval_distance_m,"
          "position_x_m,position_y_m,speed_kmh,sprint_flag\n")
SAMPLE = HEADER + "A,1,5,10,12,3,1,,1\nA,1,0,5,3,0,1,2.16,1\nA,2,0,5,6,1,2,4.32,1\n"


class CoreTests(unittest.TestCase):
    def test_group_order_weights_and_missing(self):
        r = analyze_csv(io.StringIO(SAMPLE))
        self.assertEqual([v['t'] for v in r['tracks'][0]['1']], [0, 5])
        p = r['players'][0]
        self.assertEqual(p['distance_m'], 21)
        self.assertEqual(p['distance_change_pct'], -60)
        a, b = p['halves']
        self.assertEqual(a['avg_kmh'], 3.6)
        self.assertEqual(a['peak_kmh'], 2.16)
        self.assertEqual(a['center_m'], [2., 1.])
        self.assertEqual(a['missing_speed'], 1)
        self.assertEqual(a['sprint_bouts'], 1)
        self.assertEqual(b['sprint_bouts'], 1)
        self.assertNotIn('tracks', summary(r))
        self.assertEqual(len(build_documents(r)), 2)
        self.assertEqual(r['tracks'][0]['2'][0]['before'], 0)

    def test_gap_stops_bout(self):
        changed = SAMPLE.replace("A,1,5,10", "A,1,8,10")
        h = analyze_csv(changed.encode())['players'][0]['halves'][0]
        self.assertEqual((h['gaps'], h['sprint_bouts'], h['duration_s']), (1, 2, 15))

    def test_one_half_zero_distance_and_missing(self):
        r = analyze_csv((HEADER + "B,2,0,5,0,0,0,,\n").encode())
        p = r['players'][0]
        self.assertIsNone(p['distance_change_pct'])
        self.assertIsNone(p['halves'][0]['peak_kmh'])
        self.assertIsNone(p['halves'][0]['sprint_bouts'])
        self.assertEqual(p['avg_kmh'], 0)
        json.dumps(r, allow_nan=False)

    def test_input_validation(self):
        for bad in (HEADER, "wrong,columns\n1,2", SAMPLE + "A,1,0,5,2,2,3,4,1\n",
                    SAMPLE.replace('A,1,5,10', 'A,1,4,10'),
                    HEADER + "A,1,0,0,2,2,3,4,1\n", HEADER + "A,1,0,5,2,41,3,4,1\n",
                    HEADER + "A,1,0,5,2,2,nan,4,1\n", HEADER + "A,3,0,5,2,2,3,4,1\n",
                    HEADER + "A,1,0,5,-2,2,3,4,1\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                analyze_csv(bad.encode())

    def test_multiple_matches_rejected(self):
        sample = "match_id," + HEADER + "one,A,1,0,5,0,1,1,0,0\ntwo,A,1,5,5,0,1,1,0,0\n"
        with self.assertRaisesRegex(ValueError,"多场"):
            analyze_csv(sample.encode())

    def test_optional_columns_and_pitch(self):
        sample = HEADER.split(",speed_kmh")[0] + "\nB,2,0,2,1,105,68\n"
        r = analyze_csv(sample.encode(), 105, 68)
        self.assertEqual(r['players'][0]['avg_kmh'], 1.8)

    def test_embedded_csv_text_remains_data(self):
        r = analyze_csv(SAMPLE.replace("A,", "</script><h1>test</h1>,").encode())
        html = render_html(r)
        self.assertNotIn("</script><h1>test", html)
        self.assertIn("\\u003c/script>", html)

    def test_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'game.csv'
            path.write_text(SAMPLE, encoding="utf-8-sig")
            r = analyze_csv(path)
            export(r, tmp)
            self.assertEqual(json.loads((Path(tmp)/'analysis.json').read_text(encoding='utf-8')), summary(r))
            self.assertEqual(len((Path(tmp)/'documents.jsonl').read_text(encoding='utf-8').splitlines()), 2)
            self.assertNotIn("__OFFBALL_DATA__", (Path(tmp)/'report.html').read_text(encoding='utf-8'))

    def test_api_if_installed(self):
        try:
            from fastapi.testclient import TestClient
            app = create_app()
        except (ImportError, RuntimeError) as exc:
            self.skipTest(str(exc))
        with TestClient(app) as client:
            self.assertEqual(client.get("/").status_code, 200)
            files = {"file": ("match.csv", SAMPLE.encode(), "text/csv")}
            reply = client.post("/analyze", files=files)
            self.assertEqual(reply.json(), summary(analyze_csv(SAMPLE.encode())))
            self.assertIn("球员跑动分析", client.post("/report", files=files).text)
            self.assertEqual(client.post("/analyze", files={"file": ("bad.csv",b"bad")}).status_code, 400)
            self.assertEqual(client.post("/report", files={"file": ("bad.csv",b"\xff")}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
