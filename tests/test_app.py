import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import COPILOT_PROVIDER, DeadlockCoachApp
from coach import Game, HeroReport, Recommendation


class ItemDescriptionTests(unittest.TestCase):
    def test_builds_polish_summary_from_meaningful_item_stats(self):
        item = {
            "properties": {
                "headshot": {
                    "label": "Head Shot Bonus Damage",
                    "value": 45,
                    "tooltip_is_important": True,
                },
                "health": {
                    "label": "Bonus Health",
                    "value": 30,
                    "tooltip_is_important": False,
                },
                "cooldown": {
                    "label": "Cooldown",
                    "value": 0,
                    "tooltip_is_important": True,
                },
            }
        }

        rows = DeadlockCoachApp._item_property_rows(item)

        self.assertEqual(
            rows,
            [
                ("Bonus za trafienie w głowę", "45"),
                ("Dodatkowe zdrowie", "30"),
            ],
        )

    def test_item_suggestion_compares_current_timing_with_meta_window(self):
        recommendation = Recommendation(
            7,
            "Test item",
            3000,
            1.0,
            0.5,
            1000,
            "8–12 min",
            "typowo w mecie",
            "8–12 min",
        )

        action = DeadlockCoachApp._recommendation_action(
            recommendation,
            [16 * 60],
        )

        self.assertIn("Przetestuj wcześniej", action)
        self.assertIn("16:00", action)
        self.assertIn("8–12 min", action)

    def test_item_suggestion_states_when_item_is_not_in_personal_build(self):
        recommendation = Recommendation(
            7,
            "Test item",
            3000,
            1.0,
            0.5,
            1000,
            "8–12 min",
            "typowo w mecie",
            "8–12 min",
        )

        action = DeadlockCoachApp._recommendation_action(recommendation, [])

        self.assertIn("Nie widzę itemu", action)
        self.assertIn("8–12 min", action)


class MatchExportTests(unittest.TestCase):
    def test_exports_match_statistics_without_account_or_match_ids(self):
        report = HeroReport(
            5,
            "Lash",
            [
                Game(
                    123456,
                    1_700_000_000,
                    5,
                    True,
                    1200,
                    8,
                    2,
                    6,
                    100,
                    12000,
                    1,
                    {},
                )
            ],
            [],
            [],
        )
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "games.csv"
            fake_app = SimpleNamespace(
                current_report=report,
                root=object(),
                status_label=Mock(),
            )
            with patch(
                "app.filedialog.asksaveasfilename",
                return_value=str(destination),
            ):
                DeadlockCoachApp._export_matches_csv(fake_app)

            with destination.open(encoding="utf-8-sig", newline="") as exported:
                rows = list(csv.reader(exported))

        self.assertEqual(rows[0][0:3], ["Data", "Bohater", "Wynik"])
        self.assertEqual(rows[1][1:6], ["Lash", "Wygrana", "8", "2", "6"])
        self.assertNotIn("match_id", rows[0])
        self.assertNotIn("account_id", rows[0])
        fake_app.status_label.configure.assert_called_once()


class CopilotProviderTests(unittest.TestCase):
    def test_copilot_does_not_send_stats_without_explicit_consent(self):
        fake_app = SimpleNamespace(
            current_report=object(),
            ai_share_stats_var=Mock(get=Mock(return_value=False)),
            _set_ai_result=Mock(),
        )

        with patch("app.request_copilot_coaching") as request:
            DeadlockCoachApp._analyze_with_ai(fake_app)

        request.assert_not_called()
        fake_app._set_ai_result.assert_called_once()

    def test_copilot_analysis_does_not_require_an_openrouter_key(self):
        fake_app = SimpleNamespace(
            current_report=object(),
            ai_share_stats_var=Mock(get=Mock(return_value=True)),
            ai_provider_var=Mock(get=Mock(return_value=COPILOT_PROVIDER)),
            dataset=SimpleNamespace(items={}),
            ai_request_generation=0,
            ai_is_loading=False,
            _set_ai_result=Mock(),
            _update_ai_button_state=Mock(),
            _request_ai_tips=Mock(),
        )

        with (
            patch("app.build_ai_coaching_context", return_value={}),
            patch("app.Thread") as worker,
        ):
            DeadlockCoachApp._analyze_with_ai(fake_app)

        worker.assert_called_once()
        self.assertEqual(worker.call_args.kwargs["args"][:2], (COPILOT_PROVIDER, None))
        self.assertTrue(worker.call_args.kwargs["daemon"])


if __name__ == "__main__":
    unittest.main()
