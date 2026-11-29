"""Chequeos incluidos. Cada chequeo recibe el contexto y sus parámetros y
devuelve (fracción 0..1, detalle). El motor multiplica por el peso de
rules/config.json y normaliza a 100.

Plantilla para un chequeo nuevo (en un archivo nuevo de esta carpeta):

    from core.registry import CHECKS

    @CHECKS.register("mi_chequeo", description="Qué mide")
    def mi_chequeo(ctx, params):
        valor = ctx["prop"].get("mi_dato", {}).get("x", 0)
        return min(1.0, valor / 10), f"x = {valor}"
"""
from __future__ import annotations

from core.registry import CHECKS


def lin(x: float, x0: float, x1: float) -> float:
    """x0 -> 0, x1 -> 1, acotado."""
    if x1 == x0:
        return 1.0 if x >= x1 else 0.0
    return max(0.0, min(1.0, (x - x0) / (x1 - x0)))


@CHECKS.register("ventaja", description="Probabilidad del modelo frente a la de equilibrio de la cuota")
def ventaja(ctx, p):
    return (lin(ctx["edge"], 0.0, p["full_pp"]),
            f"modelo {ctx['p_side']:.1%} vs equilibrio {ctx['p_breakeven']:.1%} ({ctx['edge']:+.1f} pp)")


@CHECKS.register("estabilidad", description="Coeficiente de variación del stat en 10 partidos")
def estabilidad(ctx, p):
    r = ctx["prop"].get("recent", {})
    m10 = float(r.get("stat_mean_l10", ctx["mu"])) or 1e-6
    sd10 = float(r.get("stat_sd_l10", ctx["sd"]))
    cv = sd10 / max(m10, 1e-6)
    return 1.0 - lin(cv, p["cv_good"], p["cv_bad"]), f"CV últimos 10 = {cv:.2f}"


@CHECKS.register("minutos", description="Estabilidad de los minutos (rol)")
def minutos(ctx, p):
    sd = float(ctx["prop"].get("recent", {}).get("min_sd_l10", 0.0))
    return 1.0 - lin(sd, p["sd_good"], p["sd_bad"]), f"desv. minutos últimos 10 = {sd:.1f}"


@CHECKS.register("rival", description="Lo que concede el rival en esa estadística")
def rival(ctx, p):
    opp = float(ctx["prop"].get("context", {}).get("opp_factor", 1.0))
    return lin(ctx["sign"] * (opp - 1.0), -p["range"], p["range"]), f"factor rival = {opp:.2f}"


@CHECKS.register("contexto", description="Descanso y localía")
def contexto(ctx, p):
    c = ctx["prop"].get("context", {})
    rest, home, s = int(c.get("rest_days", 2)), c.get("home"), ctx["sign"]
    f = 0.5
    if rest <= 1:
        f -= p["b2b_penalty"] * s
    elif rest >= 3:
        f += p["rest_bonus"] * s
    if home is True:
        f += p["home_bonus"] * s
    elif home is False:
        f -= p["home_bonus"] * s
    where = "local" if home else "visitante" if home is False else "localía ?"
    return max(0.0, min(1.0, f)), f"descanso {rest} d, {where}"


@CHECKS.register("lesiones", description="Compañeros fuera que liberan uso (requiere conector de lesiones)")
def lesiones(ctx, p):
    inj = ctx["prop"].get("injury", {})
    boost = float(inj.get("teammates_out_usage", 0.0))  # fracción de uso del equipo ausente
    f = 0.5 + ctx["sign"] * min(boost, p["teammate_boost_cap"]) / p["teammate_boost_cap"] * 0.5
    return max(0.0, min(1.0, f)), f"uso liberado por bajas = {boost:.0%}"
