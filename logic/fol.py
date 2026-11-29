"""Motor de reglas en lógica de primer orden (FOL) para la capa de victoria.

Las reglas viven en logic/rules.fol y se pueden leer y editar sin programar.
Sintaxis (ver logic/README.md):

    regla <nombre>:
        ∀ p, e: <fórmula> → <acción>, <acción>

Variables: p recorre los partidos de la jornada; e recorre los dos equipos
de p (local y visitante). Si solo se cuantifica p, la regla se evalúa una vez
por partido.

Conectivos: ∧ & y and · ∨ | o or · ¬ ! no not · paréntesis
Comparación: > >= ≥ < <= ≤ = == != ≠
Acciones:   ajustar(e, p, ±x)  ·  bandera(p, "TEXTO")  ·  veredicto(p, "TEXTO")

Las reglas se aplican en el orden del archivo; cada una ve el estado que
dejaron las anteriores (por ejemplo, la probabilidad ya ajustada).

Solo librería estándar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------ léxico
TOKEN = re.compile(r"""
    (?P<ws>\s+) |
    (?P<comment>\#[^\n]*) |
    (?P<num>[+-]?\d+(?:\.\d+)?) |
    (?P<str>"[^"]*") |
    (?P<arrow>→|->|=>) |
    (?P<cmp>>=|<=|≥|≤|!=|≠|==|=|>|<) |
    (?P<forall>∀) |
    (?P<and>∧|&) |
    (?P<or>∨|\|) |
    (?P<not>¬|!) |
    (?P<name>[A-Za-zÁÉÍÓÚáéíóúÑñ_][A-Za-z0-9ÁÉÍÓÚáéíóúÑñ_]*) |
    (?P<punct>[(),:])
""", re.VERBOSE)
KW = {"y": "and", "and": "and", "o": "or", "or": "or", "no": "not", "not": "not",
      "forall": "forall", "para_todo": "forall", "paratodo": "forall", "regla": "regla"}
ACTIONS = {"ajustar", "bandera", "veredicto"}


class FolError(ValueError):
    pass


def tokenize(src: str):
    out, pos, line = [], 0, 1
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m:
            raise FolError(f"línea {line}: símbolo no reconocido {src[pos]!r}")
        kind, val = m.lastgroup, m.group()
        line += val.count("\n")
        pos = m.end()
        if kind in ("ws", "comment"):
            continue
        if kind == "name" and val.lower() in KW:
            kind = KW[val.lower()]
        elif kind == "str":
            val = val[1:-1]
        elif kind == "num":
            val = float(val)
        out.append((kind, val, line))
    return out


# ------------------------------------------------------------------ AST
@dataclass
class Rule:
    name: str
    vars: list
    cond: tuple
    actions: list
    line: int
    text: str = ""
    fired: int = field(default=0)


class Parser:
    def __init__(self, tokens):
        self.t, self.i = tokens, 0

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else ("eof", None, -1)

    def take(self, kind=None, val=None):
        tok = self.peek()
        if (kind and tok[0] != kind) or (val is not None and tok[1] != val):
            raise FolError(f"línea {tok[2]}: se esperaba {val or kind}, llegó {tok[1]!r}")
        self.i += 1
        return tok

    def rules(self):
        out = []
        while self.peek()[0] != "eof":
            out.append(self.rule())
        return out

    def rule(self):
        line = self.take("regla")[2]
        name = self.take("name")[1]
        self.take("punct", ":")
        vars_ = []
        if self.peek()[0] in ("forall",):
            self.take()
            vars_.append(self.take("name")[1])
            while self.peek()[1] == ",":
                self.take("punct", ",")
                vars_.append(self.take("name")[1])
            self.take("punct", ":")
        cond = self.formula()
        self.take("arrow")
        actions = [self.action()]
        while self.peek()[1] == ",":
            self.take("punct", ",")
            actions.append(self.action())
        bad = [v for v in vars_ if v not in ("p", "e")]
        if bad:
            raise FolError(f"línea {line}: variables permitidas p (partido) y e (equipo); llegó {bad}")
        return Rule(name, vars_, cond, actions, line)

    def formula(self):
        node = self.conj()
        while self.peek()[0] == "or":
            self.take()
            node = ("or", node, self.conj())
        return node

    def conj(self):
        node = self.neg()
        while self.peek()[0] == "and":
            self.take()
            node = ("and", node, self.neg())
        return node

    def neg(self):
        if self.peek()[0] == "not":
            self.take()
            return ("not", self.neg())
        return self.atom()

    def atom(self):
        if self.peek()[1] == "(":
            self.take("punct", "(")
            node = self.formula()
            self.take("punct", ")")
            return node
        left = self.term()
        if self.peek()[0] == "cmp":
            op = self.take()[1]
            return ("cmp", {"≥": ">=", "≤": "<=", "≠": "!=", "=": "=="}.get(op, op), left, self.term())
        return ("truth", left)

    def term(self):
        kind, val, line = self.peek()
        if kind in ("num", "str"):
            self.take()
            return ("const", val)
        if kind == "name":
            self.take()
            if self.peek()[1] == "(":
                self.take("punct", "(")
                args = []
                if self.peek()[1] != ")":
                    args.append(self.term())
                    while self.peek()[1] == ",":
                        self.take("punct", ",")
                        args.append(self.term())
                self.take("punct", ")")
                return ("call", val, args, line)
            return ("var", val)
        raise FolError(f"línea {line}: término inesperado {val!r}")

    def action(self):
        kind, name, line = self.take("name")
        if name not in ACTIONS:
            raise FolError(f"línea {line}: acción desconocida '{name}'. Usa {sorted(ACTIONS)}")
        self.take("punct", "(")
        args = [self.term()]
        while self.peek()[1] == ",":
            self.take("punct", ",")
            args.append(self.term())
        self.take("punct", ")")
        return (name, args, line)


def parse(src: str) -> list[Rule]:
    rules = Parser(tokenize(src)).rules()
    # guarda el texto original de cada regla para mostrarlo en el panel
    lines = src.splitlines()
    starts = [r.line for r in rules] + [len(lines) + 1]
    for r, a, b in zip(rules, starts, starts[1:]):
        r.text = "\n".join(l for l in lines[a - 1:b - 1] if l.strip() and not l.strip().startswith("#")).strip()
    names = [r.name for r in rules]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise FolError(f"reglas repetidas: {sorted(dup)}")
    return rules


# ------------------------------------------------------------------ vocabulario
def _side(game, team):
    return "home" if team == game["home"] else "away"


def _other(game, team):
    return game["away"] if team == game["home"] else game["home"]


def prob(game, team):
    return game["p_home"] if team == game["home"] else 1 - game["p_home"]


PREDICATES = {
    # booleanos
    "Local": (lambda g, e: e == g["home"], "e es el equipo local de p"),
    "Visitante": (lambda g, e: e == g["away"], "e es el visitante de p"),
    "BackToBack": (lambda g, e: bool(g["context"].get(f"{_side(g, e)}_b2b")), "e jugó ayer"),
    "Favorito": (lambda g, e: prob(g, e) > 0.5, "el ensamble le da más de 50 % a e"),
    "EnRacha": (lambda g, e: g["context"].get(f"{_side(g, e)}_streak", 0) >= 3, "e lleva 3+ victorias seguidas"),
    "EnCaida": (lambda g, e: g["context"].get(f"{_side(g, e)}_streak", 0) <= -3, "e lleva 3+ derrotas seguidas"),
    "Lesionado": (lambda g, e: bool(g.get("injuries", {}).get(e)), "e tiene una baja importante en el reporte"),
    "ConCuota": (lambda g, e=None: bool(g["context"].get("has_market")), "p tiene cuota de una casa de apuestas"),
}
FUNCTIONS = {
    "Prob": (lambda g, e: prob(g, e), "probabilidad del ensamble (ya ajustada) de que gane e"),
    "ProbModelo": (lambda g, e, m: (g["models"].get(m) if e == g["home"] else 1 - g["models"].get(m))
                   if g["models"].get(m) is not None else 0.5, "probabilidad que da el modelo m a e"),
    "Votos": (lambda g, e: g["votes_home"] if e == g["home"] else g["votes_away"], "modelos que eligen a e"),
    "Modelos": (lambda g: g["n_models"], "modelos que votaron en p"),
    "Desacuerdo": (lambda g: g["disagreement"], "máximo − mínimo de P(local) entre modelos"),
    "Elo": (lambda g, e: g["context"].get(f"{_side(g, e)}_elo"), "Elo previo al partido"),
    "DifElo": (lambda g, e: g["context"].get(f"{_side(g, e)}_elo", 0) - g["context"].get(f"{'away' if _side(g, e) == 'home' else 'home'}_elo", 0),
               "Elo de e menos Elo del rival (sin localía)"),
    "Descanso": (lambda g, e: g["context"].get(f"{_side(g, e)}_rest"), "días desde su último partido"),
    "Racha": (lambda g, e: g["context"].get(f"{_side(g, e)}_streak"), "racha actual (+victorias / −derrotas)"),
    "Forma": (lambda g, e: g["context"].get(f"{_side(g, e)}_win10"), "% de victorias en sus últimos 10"),
    "Rival": (lambda g, e: _other(g, e), "el otro equipo de p"),
    "Mercado": (lambda g, e: (g["context"].get("market_p") if e == g["home"] else 1 - g["context"].get("market_p"))
                if g["context"].get("has_market") else None, "probabilidad sin margen de la casa de apuestas para e"),
    "DifMercado": (lambda g, e: (prob(g, e) - (g["context"]["market_p"] if e == g["home"] else 1 - g["context"]["market_p"]))
                   if g["context"].get("has_market") else None, "Prob(e, p) menos la del mercado (positivo = el sistema ve más que la casa)"),
}


def vocabulary() -> dict:
    return {"predicados": {k: v[1] for k, v in PREDICATES.items()},
            "funciones": {k: v[1] for k, v in FUNCTIONS.items()},
            "acciones": {"ajustar(e, p, x)": "suma x a la probabilidad de e (y resta al rival); se recorta a [0.02, 0.98]",
                         "bandera(p, \"TEXTO\")": "agrega una bandera visible al partido",
                         "veredicto(p, \"TEXTO\")": "fija la etiqueta del partido (la última regla que dispara gana)"}}


# ------------------------------------------------------------------ evaluación
def _eval_term(node, g, env):
    kind = node[0]
    if kind == "const":
        return node[1]
    if kind == "var":
        if node[1] in env:
            return env[node[1]]
        return node[1]                       # nombre suelto: p. ej. un modelo, bayes
    if kind == "call":
        _, name, args, line = node
        vals = [_eval_term(a, g, env) for a in args]
        if name in PREDICATES:
            fn = PREDICATES[name][0]
        elif name in FUNCTIONS:
            fn = FUNCTIONS[name][0]
        else:
            raise FolError(f"línea {line}: '{name}' no existe. Ver logic/README.md")
        # el primer argumento p se omite: las funciones reciben el partido g
        call_args = [v for v, a in zip(vals, args) if not (a[0] == "var" and a[1] == "p")]
        try:
            return fn(g, *call_args)
        except TypeError as exc:
            raise FolError(f"línea {line}: argumentos inválidos para {name}") from exc
    raise FolError(f"término inválido {node}")


def _eval(node, g, env) -> bool:
    k = node[0]
    if k == "and":
        return _eval(node[1], g, env) and _eval(node[2], g, env)
    if k == "or":
        return _eval(node[1], g, env) or _eval(node[2], g, env)
    if k == "not":
        return not _eval(node[1], g, env)
    if k == "truth":
        return bool(_eval_term(node[1], g, env))
    if k == "cmp":
        _, op, a, b = node
        x, y = _eval_term(a, g, env), _eval_term(b, g, env)
        if x is None or y is None:
            return False
        return {">": x > y, ">=": x >= y, "<": x < y, "<=": x <= y, "==": x == y, "!=": x != y}[op]
    raise FolError(f"nodo inválido {k}")


def _apply(action, g, env, rule):
    name, args, line = action
    vals = [_eval_term(a, g, env) for a in args]
    if name == "ajustar":
        team, delta = vals[0], float(vals[-1])
        if team not in (g["home"], g["away"]):
            raise FolError(f"línea {line}: ajustar necesita un equipo (e)")
        d = delta if team == g["home"] else -delta
        g["p_home"] = min(0.98, max(0.02, g["p_home"] + d))
        g.setdefault("adjustments", []).append({"rule": rule.name, "team": team, "delta": delta})
    elif name == "bandera":
        g.setdefault("flags", [])
        if vals[-1] not in g["flags"]:
            g["flags"].append(str(vals[-1]))
    elif name == "veredicto":
        g["verdict"] = str(vals[-1])
        g["verdict_rule"] = rule.name


def apply_rules(rules: list[Rule], games: list[dict]) -> list[dict]:
    for g in games:
        g["p_home_models"] = g["p_home"]
        g.setdefault("flags", [])
        g.setdefault("fired", [])
        for r in rules:
            teams = [g["home"], g["away"]] if "e" in r.vars else [None]
            for e in teams:
                env = {"p": g} if e is None else {"p": g, "e": e}
                if _eval(r.cond, g, env):
                    for a in r.actions:
                        _apply(a, g, env, r)
                    r.fired += 1
                    g["fired"].append(r.name if e is None else f"{r.name}({e})")
    return games


def load(path: str) -> list[Rule]:
    with open(path, encoding="utf-8") as f:
        return parse(f.read())
