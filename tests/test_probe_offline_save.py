from pathlib import Path
from dataclasses import dataclass
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.probe_offline_save import sample_players


class ProbeOfflineSaveTests(unittest.TestCase):
    def test_composed_results_still_sample_distinct_roles(self):
        @dataclass
        class Row:
            unique_id: int
            name: str
            club_name: str
            natural_positions: list
            attributes: dict

        players = [Row(index, '开发人物', '开发球队', [position],
                       {'vision': 16, 'passing': 16, 'first_touch': 15})
                   for index, position in enumerate(('GK', 'DC', 'MC', 'STC'), 1)]
        samples, coverage = sample_players(players)
        self.assertEqual(len(samples), 4)
        self.assertEqual(set(coverage['role_examples']), {'keeper', 'defender', 'midfielder', 'forward'})
        self.assertEqual(coverage['selected_counts'], {'composed': 4})
        self.assertEqual(coverage['fragment_counts'], {'outlet': 4})
        selected, selected_coverage = sample_players(players, (3, 999))
        self.assertEqual(selected[0]['unique_id'], 3)
        self.assertEqual(len(selected), 4)
        self.assertEqual(selected_coverage['target_moments'], {3: 'composed'})

    def test_rejects_output_outside_offline_directory_before_reading_a_save(self):
        script = Path(__file__).resolve().parents[1] / 'tools' / 'scripts/probe_offline_save.py'
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'state.json'
            output.write_bytes(b'previous result')
            result = subprocess.run([sys.executable, str(script), '--save', str(Path(folder) / 'missing.fm'),
                                     '--output', str(output)], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'local/offline_data', result.stderr)
            self.assertEqual(output.read_bytes(), b'previous result')
