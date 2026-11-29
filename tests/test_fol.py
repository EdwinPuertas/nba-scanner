"""Capa lógica FOL: parser, vocabulario y aplicación de reglas (sin dependencias)."""
import copy
import os
import unittest

from logic.fol import FolError, apply_rules, load, parse, vocabulary

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GAME = {"home": "BOS", "away": "LAL", "p_home": 0.60,
        "models": {"bayes": 0.62, "markov": 0.55, "arboles": 0.63, "transformer": 0.40},
        "votes_home": 3, "votes_away": 1, "n_models": 4, "disagreement": 0.23,
        "context": {"home_b2b": 0, "away_b2b": 1, "home_streak": 2, "away_streak": -4,
                    "home_elo": 1580, "away_elo": 1520, "home_rest": 2, "away_rest": 1,
                    "home_win10": 0.6, "away_win10": 0.3}, "injuries": {}}


def run(src, game=None):
    return apply_rules(parse(src), [copy.deepcopy(game or GAME)])[0]


class TestParser(unittest.TestCase):
    def test_repo_rules_parse(self):
        rules = load(os.path.join(ROOT, "logic", "rules.fol"))
        self.assertGreaterEqual(len(rules), 5)

    def test_ascii_and_spanish_synonyms(self):
        a = run('regla r: forall p, e: Local(e, p) & Prob(e, p) >= 0.6 -> veredicto(p, "A")')
        b = run('regla r: para_todo p, e: Local(e, p) y Prob(e, p) ≥ 0.6 → veredicto(p, "A")')
        self.assertEqual(a["verdict"], "A")
        self.assertEqual(b["verdict"], "A")

    def test_unknown_predicate_is_clear_error(self):
        with self.assertRaises(FolError) as cm:
            run('regla r: ∀ p, e: Inventado(e, p) → bandera(p, "X")')
        self.assertIn("Inventado", str(cm.exception))

    def test_bad_variable(self):
        with self.assertRaises(FolError):
            parse('regla r: ∀ x: Desacuerdo(x) > 0.1 → bandera(x, "X")')

    def test_unknown_action(self):
        with self.assertRaises(FolError):
            parse('regla r: ∀ p: Desacuerdo(p) > 0.1 → borrar(p)')

    def test_duplicate_names(self):
        with self.assertRaises(FolError):
            parse('regla a: ∀ p: Desacuerdo(p) > 0 → bandera(p, "X")\n'
                  'regla a: ∀ p: Desacuerdo(p) > 0 → bandera(p, "Y")')


class TestSemantics(unittest.TestCase):
    def test_adjust_moves_both_sides(self):
        g = run('regla r: ∀ p, e: Visitante(e, p) ∧ BackToBack(e, p) → ajustar(e, p, -0.05)')
        self.assertAlmostEqual(g["p_home"], 0.65)          # restar al visitante = sumar al local
        self.assertEqual(g["adjustments"][0]["team"], "LAL")
        self.assertAlmostEqual(g["p_home_models"], 0.60)   # se conserva el valor del ensamble

    def test_adjust_is_clipped(self):
        g = run('regla r: ∀ p, e: Local(e, p) → ajustar(e, p, 0.9)')
        self.assertEqual(g["p_home"], 0.98)

    def test_negation_or_parentheses(self):
        g = run('regla r: ∀ p, e: Local(e, p) ∧ (¬BackToBack(e, p) ∨ Prob(e, p) > 0.9) → bandera(p, "OK")')
        self.assertIn("OK", g["flags"])

    def test_game_level_rule_fires_once(self):
        g = run('regla r: ∀ p: Desacuerdo(p) > 0.2 → bandera(p, "D")')
        self.assertEqual(g["fired"], ["r"])

    def test_model_specific_probability(self):
        g = run('regla r: ∀ p, e: Local(e, p) ∧ ProbModelo(e, p, transformer) < 0.5 → bandera(p, "TRANSFORMER DISIENTE")')
        self.assertIn("TRANSFORMER DISIENTE", g["flags"])

    def test_rules_apply_in_order(self):
        src = ('regla sube: ∀ p, e: Local(e, p) → ajustar(e, p, 0.10)\n'
               'regla mira: ∀ p, e: Local(e, p) ∧ Prob(e, p) ≥ 0.70 → veredicto(p, "VIO EL AJUSTE")')
        self.assertEqual(run(src)["verdict"], "VIO EL AJUSTE")

    def test_rival_function(self):
        g = run('regla r: ∀ p, e: Local(e, p) ∧ Forma(e, p) > Forma(Rival(e, p), p) → bandera(p, "MEJOR FORMA")')
        self.assertIn("MEJOR FORMA", g["flags"])

    def test_vocabulary_documented(self):
        v = vocabulary()
        self.assertIn("Prob", v["funciones"])
        self.assertIn("Local", v["predicados"])


if __name__ == "__main__":
    unittest.main()
