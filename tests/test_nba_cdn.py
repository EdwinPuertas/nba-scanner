"""Parser del CDN de nba.com con datos de ejemplo (sin red)."""
import unittest

from connectors.nba_cdn import next_games_from, parse_boxscore, parse_minutes, parse_schedule

SCHED = {"leagueSchedule": {"seasonYear": "2025-26", "gameDates": [
    {"gameDate": "11/28/2025 00:00:00", "games": [
        {"gameId": "0022500300", "gameDateEst": "2025-11-28T00:00:00Z", "gameStatus": 3,
         "homeTeam": {"teamTricode": "LAL"}, "awayTeam": {"teamTricode": "BOS"}}]},
    {"gameDate": "11/29/2025 00:00:00", "games": [
        {"gameId": "0022500310", "gameDateEst": "2025-11-29T00:00:00Z", "gameStatus": 1,
         "gameDateTimeUTC": "2025-11-30T00:30:00Z",
         "homeTeam": {"teamTricode": "DEN"}, "awayTeam": {"teamTricode": "LAL"}},
        {"gameId": "0012500001", "gameDateEst": "2025-11-29T00:00:00Z", "gameStatus": 1,
         "homeTeam": {"teamTricode": "X"}, "awayTeam": {"teamTricode": "Y"}}]},
    {"gameDate": "12/01/2025 00:00:00", "games": [
        {"gameId": "0022500320", "gameDateEst": "2025-12-01T00:00:00Z", "gameStatus": 1,
         "homeTeam": {"teamTricode": "BOS"}, "awayTeam": {"teamTricode": "MIA"}}]},
]}}

BOX = {"game": {"gameId": "0022500300",
    "homeTeam": {"teamTricode": "LAL", "players": [
        {"personId": 2544, "name": "LeBron James", "played": "1",
         "statistics": {"minutes": "PT35M30.00S", "points": 28, "reboundsTotal": 8, "assists": 9,
                        "fieldGoalsAttempted": 20, "freeThrowsAttempted": 6, "threePointersMade": 2}},
        {"personId": 1, "name": "Banca", "played": "0", "statistics": {"minutes": "", "points": 0}}]},
    "awayTeam": {"teamTricode": "BOS", "players": [
        {"personId": 1628369, "firstName": "Jayson", "familyName": "Tatum", "played": "1",
         "statistics": {"minutes": "PT38M00.00S", "points": 31, "reboundsTotal": 10, "assists": 5,
                        "fieldGoalsAttempted": 22, "freeThrowsAttempted": 8, "threePointersMade": 4}}]}}}


class TestNbaCdn(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(parse_minutes("PT35M30.00S"), 35.5)
        self.assertEqual(parse_minutes("34:12"), 34.2)
        self.assertEqual(parse_minutes(""), 0.0)

    def test_schedule_filters_preseason(self):
        sid, games = parse_schedule(SCHED)
        self.assertEqual(sid, "22025")
        self.assertEqual([g["game_id"] for g in games], ["0022500300", "0022500310", "0022500320"])
        self.assertEqual(games[0]["date"], "2025-11-28")

    def test_boxscore(self):
        rows = parse_boxscore(BOX, "22025", "2025-11-28")
        self.assertEqual(len(rows), 2)  # el que no jugó se excluye
        lbj = rows[0]
        self.assertEqual((lbj["PLAYER_NAME"], lbj["MATCHUP"], lbj["PTS"], lbj["MIN"]),
                         ("LeBron James", "LAL vs. BOS", 28, 35.5))
        self.assertEqual(rows[1]["PLAYER_NAME"], "Jayson Tatum")
        self.assertEqual(rows[1]["MATCHUP"], "BOS @ LAL")

    def test_next_games_and_rest(self):
        _, games = parse_schedule(SCHED)
        nxt = next_games_from(games, today="2025-11-29")
        self.assertEqual(nxt["LAL"], {"opp": "DEN", "home": False, "date": "2025-11-29",
                                      "game_id": "0022500310", "rest_days": 1})
        self.assertEqual(nxt["BOS"]["rest_days"], 3)
        self.assertTrue(nxt["DEN"]["home"])


if __name__ == "__main__":
    unittest.main()
