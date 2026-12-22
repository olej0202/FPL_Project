import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from GenerateDataset5 import calculate_ground_bps, historical_penalties
from Generate_StatFullSimulator import event_and_fantasy


class GroundBPSTest(unittest.TestCase):
    def test_keeper_history_removes_events_before_calculating_variance(self):
        # Base 8 in both games. The first has a clean sheet and a yellow,
        # the second has two conceded and a red.
        history = pd.DataFrame({
            "position": ["GK", "GKP"], "minutes": [60, 90], "bps": [27.6, 12.2],
            "goals_scored": 0, "assists": 0, "clean_sheets": [1, 0],
            "saves": [2, 4], "goals_conceded": [0, 2],
            "yellow_cards": [1, 0], "red_cards": [0, 1],
            "kickoff_time": ["2026-08-20", "2026-08-27"], "defcon": 0,
        })
        history["Adjusted_BPS"] = calculate_ground_bps(history, np.zeros(2))
        np.testing.assert_allclose(history.Adjusted_BPS, [8, 8])
        self.assertAlmostEqual(history.Adjusted_BPS.std(), 0)

    def test_simulated_events_reverse_for_all_positions(self):
        rows = pd.DataFrame({
            "position": ["GKP", "DEF", "MID", "FWD"], "minutes": [90, 90, 1, 59],
            "goals_scored": [0, 0, 1, 2], "assists": [0, 1, 0, 0],
            "clean_sheets": [0, 1, 0, 0], "saves": [5, 0, 0, 0],
            "goals_conceded": [3, 0, 1, 1], "yellow_cards": [1, 0, 0, 0],
            "red_cards": 0, "kickoff_time": "2026-09-01", "defcon": 0,
        })
        penalties = np.array([0, 0, 0, 1])
        weights = {"L0": np.ones(4), "L60": np.array([1, 1, 0, 0]), "f80": np.ones(4)}
        event, total, fantasy, _, _ = event_and_fantasy(
            rows, weights, rows.goals_scored.to_numpy() - penalties, penalties,
            rows.assists.to_numpy(), rows.clean_sheets.to_numpy(), rows.goals_conceded.to_numpy(),
            rows.defcon.to_numpy(), rows.yellow_cards.to_numpy(), rows.saves.to_numpy(),
            np.zeros(4), np.full(4, 7),
        )
        np.testing.assert_allclose(event, [2.5, 27, 21, 39])
        self.assertEqual(fantasy[0], 0)  # 2 appearance, -1 card, -1 conceded
        rows["bps"] = total
        np.testing.assert_allclose(calculate_ground_bps(rows, penalties), 7)

    def test_penalty_match_uses_season_id_date_and_ignores_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Raw_Data_26"
            folder.mkdir()
            (folder / "current_players.csv").write_text("code,id\n100,5\n")
            (folder / "Understat_data_with_element.csv").write_text(
                "season,element,date,goals,npg\n" + "2026,100,2026-09-01,2,1\n" * 2
            )
            rows = pd.DataFrame({
                "season": 27, "element": [5, 6, 5], "goals_scored": 2,
                "kickoff_time": ["2026-09-01T15:00Z", "2026-09-01", "2026-09-02"],
            })
            np.testing.assert_array_equal(historical_penalties(rows, tmp), [1, 0, 0])
