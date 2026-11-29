"""Parser de ESPN con datos de ejemplo (sin red)."""
import unittest

from connectors.espn import next_games_from, parse_scoreboard, parse_summary

SB = {"events": [
    {"id": "401", "date": "2026-11-29T00:30Z", "season": {"year": 2027, "type": 2},
     "status": {"type": {"completed": True, "state": "post"}},
     "competitions": [{"competitors": [{"homeAway": "home", "team": {"abbreviation": "GS"}},
                                       {"homeAway": "away", "team": {"abbreviation": "NY"}}]}]},
    {"id": "402", "date": "2026-11-30T01:00Z", "season": {"year": 2027, "type": 2},
     "status": {"type": {"completed": False, "state": "pre"}},
     "competitions": [{"competitors": [{"homeAway": "home", "team": {"abbreviation": "LAL"}},
                                       {"homeAway": "away", "team": {"abbreviation": "GS"}}]}]},
    {"id": "399", "date": "2026-10-05T00:00Z", "season": {"year": 2027, "type": 1},
     "status": {"type": {"completed": True}}, "competitions": [{"competitors": []}]},
]}
SUMM = {"boxscore": {"players": [
    {"team": {"abbreviation": "GS"}, "statistics": [{
        "labels": ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO"],
        "athletes": [
            {"athlete": {"id": "3975", "displayName": "Stephen Curry"},
             "stats": ["34", "31", "10-21", "6-13", "5-5", "4", "7", "2"]},
            {"athlete": {"id": "1", "displayName": "Suplente"}, "didNotPlay": True, "stats": []}]}]},
    {"team": {"abbreviation": "NY"}, "statistics": [{
        "labels": ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO"],
        "athletes": [{"athlete": {"id": "2", "displayName": "Jalen Brunson"},
                      "stats": ["37", "28", "11-22", "2-6", "4-5", "3", "8", "3"]}]}]}]}}


class TestEspn(unittest.TestCase):
    def test_scoreboard(self):
        g = parse_scoreboard(SB)
        self.assertEqual([x["game_id"] for x in g], ["401", "402"])        # sin pretemporada
        self.assertEqual((g[0]["home"], g[0]["away"], g[0]["date"], g[0]["status"]),
                         ("GSW", "NYK", "2026-11-28", 3))                   # fecha en hora del Este

    def test_summary(self):
        game = parse_scoreboard(SB)[0]
        rows = parse_summary(SUMM, game, "22026")
        self.assertEqual(len(rows), 2)
        c = rows[0]
        self.assertEqual((c["PLAYER_NAME"], c["MATCHUP"], c["PTS"], c["FGA"], c["FTA"], c["FG3M"], c["MIN"]),
                         ("Stephen Curry", "GSW vs. NYK", 31.0, 21, 5, 6, 34.0))
        self.assertEqual(rows[1]["MATCHUP"], "NYK @ GSW")

    def test_next_games(self):
        nxt = next_games_from(parse_scoreboard(SB), "2026-11-29")
        self.assertEqual(nxt["GSW"], {"opp": "LAL", "home": False, "date": "2026-11-29",
                                      "game_id": "402", "rest_days": 1})


if __name__ == "__main__":
    unittest.main()
