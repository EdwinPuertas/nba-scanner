"""Banderas incluidas. Una bandera devuelve True si se activa; el motor
aplica la acción definida en rules/config.json ("force" o "cap").

Plantilla:

    from core.registry import FLAGS

    @FLAGS.register("MI_BANDERA", description="Cuándo se activa")
    def mi_bandera(ctx, params):
        return ctx["prop"].get("algo") is True
"""
from __future__ import annotations

from core.registry import FLAGS


@FLAGS.register("MUESTRA_INSUFICIENTE", description="Pocos partidos previos en la temporada")
def muestra(ctx, p):
    return int(ctx["prop"].get("recent", {}).get("games", 99)) < p["min_games"]


@FLAGS.register("SIN_VENTAJA", description="El modelo no supera la probabilidad de equilibrio")
def sin_ventaja(ctx, p):
    return ctx["edge"] <= 0


@FLAGS.register("ROL_CAMBIANTE", description="Caída fuerte de minutos recientes")
def rol(ctx, p):
    r = ctx["prop"].get("recent", {})
    l5, l10 = r.get("min_mean_l5"), r.get("min_mean_l10")
    return l5 is not None and bool(l10) and float(l5) < p["drop"] * float(l10)


@FLAGS.register("EDGE_SOSPECHOSO", description="Ventaja tan grande que probablemente falta información")
def edge_sospechoso(ctx, p):
    return ctx["edge"] > p["max_pp"]


@FLAGS.register("LINEA_EN_CONTRA", description="La línea se movió en contra (solo en vivo)")
def linea(ctx, p):
    m = ctx["prop"].get("market", {})
    if "open_line" not in m or "close_line" not in m:
        return False
    return (float(m["close_line"]) - float(m["open_line"])) * ctx["sign"] <= -p["move"]


@FLAGS.register("JUGADOR_DUDOSO", description="El jugador aparece en el reporte de lesiones")
def dudoso(ctx, p):
    status = str(ctx["prop"].get("injury", {}).get("status", "")).lower()
    return status in p["statuses"]
