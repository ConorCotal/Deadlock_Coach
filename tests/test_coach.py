import unittest
import json
import tempfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from copilot import JsonRpcError
from copilot.session_events import AssistantMessageData

from coach import (
    CoachError,
    Game,
    HeroReport,
    ProcessExitedError,
    Recommendation,
    _build_games,
    build_ai_coaching_context,
    _load_local_json_games,
    _meta_purchase_window,
    _median_winning_purchase,
    _recommendation_purchase_seconds,
    compare_recent_form,
    coaching_insights,
    detect_steam_id64,
    load_dataset,
    normalize_account_id,
    request_copilot_coaching,
    request_openrouter_coaching,
)


class SteamIdTests(unittest.TestCase):
    def test_accepts_steam_id_32_and_64(self):
        account_id = 123456789
        self.assertEqual(normalize_account_id(str(account_id)), account_id)
        self.assertEqual(
            normalize_account_id(str(76561197960265728 + account_id)),
            account_id,
        )

    def test_accepts_numeric_steam_profile_url(self):
        self.assertEqual(
            normalize_account_id("https://steamcommunity.com/profiles/76561198083722517"),
            123456789,
        )

    def test_rejects_vanity_url_without_numeric_id(self):
        with self.assertRaises(ValueError):
            normalize_account_id("https://steamcommunity.com/id/example")

    def test_detects_steam_id64_from_active_account_id(self):
        with patch("coach._read_active_steam_account_id", return_value=123456789):
            self.assertEqual(detect_steam_id64(), "76561198083722517")

    def test_rejects_missing_active_steam_account(self):
        with patch(
            "coach._read_active_steam_account_id",
            side_effect=CoachError("No active account"),
        ):
            with self.assertRaises(CoachError):
                detect_steam_id64()


class PurchaseTimingTests(unittest.TestCase):
    def test_empty_local_folder_reports_that_no_json_files_were_found(self):
        with tempfile.TemporaryDirectory() as directory:
            games, warnings = _load_local_json_games(directory, 123, {})
        self.assertEqual(games, [])
        self.assertIn("nie zawiera plików JSON", warnings[0])

    def test_match_parser_uses_shop_items_and_first_purchase_time(self):
        history = [
            {
                "match_id": 99,
                "start_time": 1000,
                "hero_id": 5,
                "player_match_outcome": 1,
                "match_duration_s": 1200,
                "player_kills": 5,
                "player_deaths": 2,
                "player_assists": 7,
                "last_hits": 80,
                "net_worth": 10000,
            }
        ]
        metadata = [
            {
                "match_id": 99,
                "players": [
                    {
                        "account_id": 123,
                        "hero_id": 5,
                        "items": [
                            {"item_id": 1, "game_time_s": 30},
                            {"item_id": 2, "game_time_s": 200},
                            {"item_id": 2, "game_time_s": 400},
                        ],
                        "death_details": [{"game_time_s": 500}, {"game_time_s": 900}],
                    }
                ],
            }
        ]
        catalog = {
            1: {"type": "ability", "name": "Ability"},
            2: {"type": "upgrade", "name": "Item"},
        }

        games, missing = _build_games(history, metadata, catalog, 123)

        self.assertEqual(missing, [])
        self.assertEqual(games[0].purchase_times, {2: 200})
        self.assertEqual(games[0].early_deaths, 1)

    def test_full_history_keeps_all_matches_but_limits_deep_metadata(self):
        history = [
            {
                "match_id": match_id,
                "start_time": 2_000_000_000 - match_id,
                "hero_id": 5,
                "player_match_outcome": 1 if match_id % 2 else 2,
                "match_duration_s": 1200,
                "player_kills": 4,
                "player_deaths": 3,
                "player_assists": 5,
                "last_hits": 80,
                "net_worth": 10000,
            }
            for match_id in range(125, 0, -1)
        ]
        with (
            patch("coach._load_recent_history", return_value=history),
            patch("coach._load_assets", return_value=({5: "Test Hero"}, {})),
            patch("coach._load_match_metadata", return_value=[]) as metadata_loader,
            patch("coach._load_local_json_games", return_value=([], [])),
        ):
            dataset = load_dataset("123", None)

        self.assertEqual(len(dataset.games), 125)
        self.assertEqual(len(metadata_loader.call_args.args[1]), 100)
        self.assertIsNone(dataset.games[-1].early_deaths)
        self.assertTrue(any("125 meczów" in warning for warning in dataset.warnings))

    def test_loads_only_matching_player_from_selected_json_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            match_file = Path(directory) / "match.json"
            match_file.write_text(
                json.dumps(
                    {
                        "match_id": 77,
                        "start_time": 1_700_000_000,
                        "duration_s": 1200,
                        "winning_team": "Team0",
                        "players": [
                            {
                                "account_id": 123,
                                "team": "Team0",
                                "hero_id": 5,
                                "kills": 4,
                                "deaths": 2,
                                "assists": 6,
                                "last_hits": 90,
                                "net_worth": 11000,
                                "items": [{"item_id": 2, "game_time_s": 240}],
                                "death_details": [{"game_time_s": 500}],
                            },
                            {
                                "account_id": 456,
                                "team": "Team1",
                                "hero_id": 6,
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            games, warnings = _load_local_json_games(
                directory,
                123,
                {2: {"type": "upgrade", "name": "Test item"}},
            )

        self.assertEqual(warnings, [])
        self.assertEqual(len(games), 1)
        self.assertTrue(games[0].won)
        self.assertEqual(games[0].hero_id, 5)
        self.assertEqual(games[0].purchase_times, {2: 240})
        self.assertEqual(games[0].early_deaths, 1)

    def test_meta_window_uses_weighted_median_purchase_bucket(self):
        rows = [
            {"item_id": 7, "bucket": 0, "purchases": 30},
            {"item_id": 7, "bucket": 10, "purchases": 50},
            {"item_id": 7, "bucket": 20, "purchases": 20},
        ]
        self.assertEqual(_meta_purchase_window(rows, 7), (10, 20))

    def test_recommendation_time_uses_meta_window_then_personal_target(self):
        meta_timed = Recommendation(
            7, "Item", 3000, 1.0, 0.5, 1000, "~12:30", "Twoje wygrane", "8–12 min"
        )
        personal_only = Recommendation(
            8, "Item 2", 3000, 1.0, 0.5, 1000, "~14:15", "Twoje wygrane", "brak danych"
        )

        self.assertEqual(_recommendation_purchase_seconds(meta_timed), 480)
        self.assertEqual(_recommendation_purchase_seconds(personal_only), 855)

    def test_personal_target_uses_median_of_winning_games(self):
        games = [
            Game(1, 1, 5, True, 1000, 1, 1, 1, 20, 1000, 0, {7: 400}),
            Game(2, 2, 5, True, 1000, 1, 1, 1, 20, 1000, 0, {7: 600}),
            Game(3, 3, 5, False, 1000, 1, 1, 1, 20, 1000, 0, {7: 900}),
        ]
        self.assertEqual(_median_winning_purchase(games, 7), 500)
        self.assertIsNone(_median_winning_purchase(games[:1], 7))


class CoachingTests(unittest.TestCase):
    def test_finds_repeatable_early_death_and_farming_patterns(self):
        games = [
            Game(1, 1, 5, True, 1200, 8, 2, 8, 100, 12000, 0, {}),
            Game(2, 2, 5, True, 1200, 7, 2, 7, 98, 11000, 0, {}),
            Game(3, 3, 5, False, 1200, 3, 7, 4, 70, 8000, 2, {}),
            Game(4, 4, 5, False, 1200, 2, 8, 3, 72, 7900, 2, {}),
        ]
        insights = coaching_insights(games, {})
        self.assertTrue(any("PRZED 10:00" in insight for insight in insights))
        self.assertTrue(
            any("Cel na następną grę: zejdź do około 2 zgonów" in line for line in insights)
        )
        self.assertTrue(any("minionów na 10 min" in insight for insight in insights))

    def test_does_not_claim_a_pattern_without_enough_games(self):
        games = [
            Game(1, 1, 5, True, 1200, 8, 2, 8, 100, 12000, 0, {}),
            Game(2, 2, 5, False, 1200, 2, 8, 3, 72, 7900, 2, {}),
        ]
        insights = coaching_insights(games, {})
        self.assertIn("Za mało danych do porównania", insights[0])

    def test_ignores_games_without_detailed_early_death_data(self):
        games = [
            Game(1, 1, 5, True, 1200, 8, 2, 8, 100, 12000, None, {}),
            Game(2, 2, 5, True, 1200, 7, 2, 7, 98, 11000, None, {}),
            Game(3, 3, 5, False, 1200, 3, 7, 4, 70, 8000, None, {}),
            Game(4, 4, 5, False, 1200, 2, 8, 3, 72, 7900, None, {}),
        ]

        insights = coaching_insights(games, {})

        self.assertFalse(any("PRZED 10:00" in insight for insight in insights))
        self.assertTrue(any("ZGONY:" in insight for insight in insights))
        self.assertTrue(any("FARMA:" in insight for insight in insights))

    def test_provides_specific_targets_when_win_loss_differences_are_small(self):
        games = [
            Game(1, 1, 5, True, 1200, 6, 4, 8, 70, 9000, None, {}),
            Game(2, 2, 5, True, 1200, 5, 4, 7, 72, 9200, None, {}),
            Game(3, 3, 5, False, 1200, 6, 4, 8, 71, 9100, None, {}),
            Game(4, 4, 5, False, 1200, 5, 4, 7, 73, 9300, None, {}),
        ]

        insights = coaching_insights(games, {})

        self.assertTrue(any("ZGONY: 4.0 w wygranych" in line for line in insights))
        self.assertTrue(any("FARMA: 35.5/10 min w wygranych" in line for line in insights))

    def test_recent_form_compares_latest_five_with_previous_five(self):
        games = [
            Game(
                index,
                index,
                5,
                index >= 6,
                1200,
                5,
                2 if index >= 6 else 4,
                3,
                100 if index >= 6 else 60,
                10000,
                None,
                {},
            )
            for index in reversed(range(1, 11))
        ]

        comparison = compare_recent_form(games)

        self.assertIsNotNone(comparison)
        assert comparison is not None
        self.assertEqual(comparison.recent_win_rate, 100)
        self.assertEqual(comparison.previous_win_rate, 0)
        self.assertEqual(comparison.recent_deaths, 2)
        self.assertEqual(comparison.previous_deaths, 4)
        self.assertEqual(comparison.recent_farm_per_10, 50)
        self.assertEqual(comparison.previous_farm_per_10, 30)

    def test_recent_form_requires_two_complete_windows(self):
        games = [
            Game(index, index, 5, True, 1200, 1, 1, 1, 20, 1000, None, {})
            for index in range(9)
        ]

        self.assertIsNone(compare_recent_form(games))
        with self.assertRaises(ValueError):
            compare_recent_form(games, window=0)


class AICoachingTests(unittest.TestCase):
    def setUp(self):
        games = [
            Game(901, 104, 5, True, 1200, 8, 2, 8, 100, 12000, 0, {7: 240}),
            Game(902, 103, 5, True, 1200, 7, 2, 7, 98, 11000, 0, {7: 360}),
            Game(903, 102, 5, False, 1200, 3, 7, 4, 70, 8000, 2, {7: 600}),
            Game(904, 101, 5, False, 1200, 2, 8, 3, 72, 7900, 2, {7: 720}),
        ]
        self.report = HeroReport(5, "Lash", games, [], [])
        self.context = build_ai_coaching_context(
            self.report,
            {7: {"name": "Test item"}},
        )

    def test_ai_context_contains_aggregate_style_and_build_data_only(self):
        self.assertEqual(self.context["sample"]["matches"], 4)
        self.assertEqual(self.context["medians_by_result"]["wins"]["kills_median"], 7.5)
        self.assertEqual(
            self.context["medians_by_result"]["losses"]["last_hits_per_10_min_median"],
            35.5,
        )
        self.assertEqual(
            self.context["item_purchase_timings"][0]["median_purchase_minute"], 8.0
        )
        serialized = json.dumps(self.context)
        for private_field in ("match_id", "account_id", "start_time", "steam_id"):
            self.assertNotIn(private_field, serialized)

    def test_ai_context_uses_only_the_fifty_most_recent_matches(self):
        games = [
            Game(index, index, 5, True, 1200, index, 1, 1, 50, 5000, None, {})
            for index in range(51)
        ]
        report = HeroReport(5, "Lash", games, [], [])

        context = build_ai_coaching_context(report, {})

        self.assertEqual(context["sample"]["matches"], 50)
        self.assertEqual(context["medians_by_result"]["wins"]["kills_median"], 25.5)

    def test_openrouter_request_uses_free_zdr_router_and_only_aggregate_context(self):
        response_body = json.dumps(
            {"choices": [{"message": {"content": "Zwiększ farmę przed rotacją."}}]}
        ).encode("utf-8")

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _limit):
                return response_body

        with patch("coach.urlopen", return_value=FakeResponse()) as open_url:
            result = request_openrouter_coaching("test-key", self.context)

        self.assertIn("Zwiększ farmę", result)
        request = open_url.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://openrouter.ai/api/v1/chat/completions",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        sent_body = json.loads(request.data)
        self.assertEqual(sent_body["model"], "openrouter/free")
        self.assertEqual(
            sent_body["provider"],
            {
                "data_collection": "deny",
                "zdr": True,
                "allow_fallbacks": False,
                "require_parameters": True,
            },
        )
        user_content = sent_body["messages"][1]["content"]
        self.assertNotIn("match_id", user_content)
        self.assertNotIn("account_id", user_content)
        self.assertNotIn("test-key", user_content)

    def test_openrouter_rate_limit_is_reported_without_retry(self):
        error = HTTPError(
            "https://openrouter.ai/api/v1/chat/completions",
            429,
            "Too Many Requests",
            {},
            BytesIO(b""),
        )
        with patch("coach.urlopen", side_effect=error) as open_url:
            with self.assertRaisesRegex(CoachError, "limit zapytań"):
                request_openrouter_coaching("test-key", self.context)
        open_url.assert_called_once()

    def test_openrouter_does_not_fall_back_when_no_zdr_free_model_is_available(self):
        error = HTTPError(
            "https://openrouter.ai/api/v1/chat/completions",
            404,
            "No eligible endpoint",
            {},
            BytesIO(b""),
        )
        with patch("coach.urlopen", side_effect=error) as open_url:
            with self.assertRaisesRegex(CoachError, "Brak dostępnego darmowego modelu"):
                request_openrouter_coaching("test-key", self.context)
        open_url.assert_called_once()

    def test_copilot_request_disables_tools_and_sends_aggregate_context(self):
        instances = {}

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def send_and_wait(self, prompt, timeout):
                instances["prompt"] = prompt
                instances["timeout"] = timeout
                return type(
                    "Response",
                    (),
                    {
                        "data": AssistantMessageData(
                            message_id="test-message",
                            content="Sprawdź farmę przed pierwszą rotacją."
                        )
                    },
                )()

        class FakeClient:
            def __init__(self, **options):
                instances["client_options"] = options

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def create_session(self, **options):
                instances["session_options"] = options
                return FakeSession()

        with (
            patch("coach.CopilotClient", FakeClient),
            patch(
                "coach.RuntimeConnection.for_inprocess",
                return_value="fake-runtime",
            ) as runtime,
        ):
            result = request_copilot_coaching(self.context)

        self.assertEqual(result, "Sprawdź farmę przed pierwszą rotacją.")
        self.assertEqual(instances["client_options"]["mode"], "coding-agent")
        self.assertEqual(
            instances["client_options"]["github"],
            {"use_logged_in_user": True},
        )
        self.assertEqual(
            instances["session_options"]["tools"],
            {"available_tools": []},
        )
        self.assertEqual(
            instances["session_options"]["github"],
            {"capi": {"enabled": True}, "telemetry_enabled": False},
        )
        self.assertEqual(
            instances["session_options"]["instructions"],
            {"skip_custom_instructions": True},
        )
        self.assertEqual(
            instances["session_options"]["plugins"],
            {"directories": []},
        )
        self.assertFalse(instances["session_options"]["enable_config_discovery"])
        self.assertEqual(
            instances["session_options"]["extensions"],
            {"enabled": False},
        )
        self.assertEqual(
            instances["session_options"]["mcp"],
            {"servers": {}, "enable_apps": False},
        )
        self.assertEqual(
            instances["session_options"]["extension_sources"],
            {
                "user": False,
                "project": False,
                "plugins": False,
                "session": False,
            },
        )
        self.assertFalse(instances["session_options"]["skills"]["enabled"])
        self.assertEqual(instances["timeout"], 120)
        self.assertNotIn("match_id", instances["prompt"])
        self.assertNotIn("account_id", instances["prompt"])
        runtime.assert_called_once_with(
            base_directory=str(Path.home() / ".copilot")
        )

    def test_copilot_runtime_errors_are_reported_to_the_caller(self):
        class FailingClient:
            def __init__(self, **_options):
                pass

            async def __aenter__(self):
                raise RuntimeError("runtime unavailable")

            async def __aexit__(self, *_args):
                return None

        with (
            patch("coach.CopilotClient", FailingClient),
            patch("coach.RuntimeConnection.for_inprocess", return_value="runtime"),
        ):
            with self.assertRaisesRegex(CoachError, "runtime unavailable"):
                request_copilot_coaching(self.context)

    def test_copilot_process_exit_is_reported_to_the_caller(self):
        class ExitedClient:
            def __init__(self, **_options):
                pass

            async def __aenter__(self):
                raise ProcessExitedError("runtime process exited")

            async def __aexit__(self, *_args):
                return None

        with (
            patch("coach.CopilotClient", ExitedClient),
            patch("coach.RuntimeConnection.for_inprocess", return_value="runtime"),
        ):
            with self.assertRaisesRegex(CoachError, "runtime process exited"):
                request_copilot_coaching(self.context)

    def test_copilot_authentication_error_explains_how_to_fix_it(self):
        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def send_and_wait(self, _prompt, timeout):
                raise JsonRpcError(
                    -32603,
                    "Session was not created with authentication info or custom provider.",
                )

        class FakeClient:
            def __init__(self, **_options):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def create_session(self, **_options):
                return FakeSession()

        with (
            patch("coach.CopilotClient", FakeClient),
            patch("coach.RuntimeConnection.for_inprocess", return_value="runtime"),
        ):
            with self.assertRaisesRegex(CoachError, "nie przekazał danych logowania"):
                request_copilot_coaching(self.context)


if __name__ == "__main__":
    unittest.main()
