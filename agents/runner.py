"""Orquestador de agentes con telemetría para el panel de monitoreo.

Cada agente es una etapa con nombre, rol y una función run(state). El
runner mide duración, registros y errores, y escribe en site/data/:

    status.json    estado de agentes, conectores, reglas y KPIs
    verdicts.json  veredictos de los próximos props
    events.json    feed de eventos (últimos 300)
    backtest.json  métricas del último walk-forward
    history.json   KPIs de corridas anteriores (se versiona en el repo)

Uso:
    python -m agents.runner                       # nba_api, con respaldo sintético
    python -m agents.runner --source synthetic
    python -m agents.runner --skip-backtest
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
import traceback
import urllib.request
from datetime import datetime, timedelta, timezone

from agents.teams import TEAMS

TEAM_NAMES = {v: k for k, v in TEAMS.items() if not k.startswith("LA ")}
from core.registry import CHECKS, CONNECTORS, FLAGS, autodiscover
from rules.engine import evaluate, load_config, validate_config

autodiscover("connectors")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DATA = os.path.join(ROOT, "site", "data")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(x):
    """Convierte NaN/inf y tipos numpy a JSON válido."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if hasattr(x, "item"):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


class Run:
    def __init__(self):
        self.events, self.agents, self.state = [], [], {}
        self.started = now()

    def log(self, agent: str, msg: str, level: str = "info", **data):
        self.events.append({"t": now(), "agent": agent, "level": level, "msg": msg, **data})
        print(f"[{level:5}] {agent:<11} {msg}")

    def step(self, name: str, role: str, fn, required: bool = True):
        t0 = time.time()
        rec = {"name": name, "role": role, "status": "running", "started": now()}
        try:
            out = fn(self) or {}
            rec.update(status=out.pop("status", "ok"), **out)
        except Exception as exc:
            rec.update(status="error", error=f"{type(exc).__name__}: {exc}")
            self.log(name, f"error: {exc}", "error", trace=traceback.format_exc()[-800:])
            if required:
                rec["duration_s"] = round(time.time() - t0, 2)
                self.agents.append(rec)
                raise
        rec["duration_s"] = round(time.time() - t0, 2)
        self.agents.append(rec)
        return rec


# ---------------------------------------------------------------- agentes

def agent_ingesta(run: Run):
    src = run.state["source"]
    try:
        conn = CONNECTORS.get(src)(seasons=run.state.get("seasons"))
        df, secs = conn.timed_fetch(seasons=run.state.get("seasons"))
        if df is None or len(df) == 0:
            raise RuntimeError("la fuente devolvió 0 filas")
        run.state.update(df=df, data_source=src, fallback=False)
        stats = getattr(conn, "last_fetch_stats", None)
        if stats:
            run.log("ingesta", f"{src}: {stats.get('games_new', 0)} partidos nuevos, "
                               f"{stats.get('games_cached', 0)} en caché"
                    + (f", {len(stats['errors'])} con error" if stats.get("errors") else ""),
                    "warn" if stats.get("errors") else "info")
        if hasattr(conn, "next_games"):
            try:
                run.state["schedule"] = conn.next_games()
                run.log("ingesta", f"calendario: próximo partido de {len(run.state['schedule'])} equipos")
            except Exception as exc:
                run.log("ingesta", f"no se pudo leer el calendario ({exc})", "warn")
    except Exception as exc:
        if src == "synthetic":
            raise
        run.log("ingesta", f"{src} falló ({type(exc).__name__}: {str(exc)[:120]})", "warn")
        df, used = None, None
        for alt in ("espn", "nba_cdn", "csv_cache", "synthetic"):
            if alt == src:
                continue
            try:
                df = CONNECTORS.get(alt)().fetch()
                used = alt
                break
            except Exception as exc2:
                run.log("ingesta", f"respaldo {alt} no disponible ({exc2})", "warn")
        run.log("ingesta", f"uso respaldo: {used}", "warn")
        run.state.update(df=df, data_source=used, fallback=True)
    df = run.state["df"]
    run.log("ingesta", f"{len(df)} filas de {df['PLAYER_ID'].nunique()} jugadores ({run.state['data_source']})")
    return {"status": "warn" if run.state["fallback"] else "ok", "records": int(len(df)),
            "detail": f"fuente {run.state['data_source']}" + (" (respaldo)" if run.state["fallback"] else "")}


def agent_lesiones(run: Run):
    conn = CONNECTORS.get("injuries_file")()
    rows = conn.fetch()
    run.state["injuries"] = {r["player_name"].lower(): r for r in rows if r.get("player_name")}
    if not rows:
        run.log("lesiones", "sin reporte de lesiones (conector injuries_file vacío)", "warn")
        return {"status": "idle", "records": 0, "detail": conn.health()["detail"]}
    out = sum(1 for r in rows if str(r.get("status", "")).lower() == "out")
    run.log("lesiones", f"{len(rows)} jugadores en el reporte, {out} fuera")
    return {"records": len(rows), "detail": f"{out} fuera"}


def agent_features(run: Run):
    from model.features import build_features, next_game_rows
    stat = run.state["stat"]
    df = run.state["df"]
    run.state["feats"] = build_features(df, stat)
    run.state["next"] = next_game_rows(df, stat)
    run.log("features", f"{len(run.state['feats'])} filas históricas, {len(run.state['next'])} próximos partidos")
    return {"records": int(len(run.state["next"])), "detail": "shift(1) antes de cada rolling"}


def agent_proyeccion(run: Run):
    import pandas as pd
    from model.projection import Projector, rules_base
    proj = Projector("reglas").fit(run.state["feats"])
    nxt = run.state["next"].assign(base=rules_base(run.state["next"]))
    df = run.state["df"]
    conceded = df.groupby(["GAME_ID", "GAME_DATE", "OPP"])[run.state["stat"]].sum().reset_index()
    league = conceded[run.state["stat"]].mean()
    team_def = (conceded.sort_values("GAME_DATE").groupby("OPP")[run.state["stat"]]
                .apply(lambda x: x.tail(10).mean() / league).clip(0.8, 1.2).to_dict())
    run.state.update(next=nxt, sd_ab=proj.sd_ab, team_def=team_def,
                     last_date=pd.Timestamp(df["GAME_DATE"].max()).date().isoformat())
    run.log("proyeccion", f"σ = {proj.sd_ab[0]:.2f} + {proj.sd_ab[1]:.2f}·√μ")
    return {"records": int(len(nxt)), "detail": f"σ = {proj.sd_ab[0]:.2f} + {proj.sd_ab[1]:.2f}·√μ"}


def agent_mercado(run: Run):
    stat = run.state["stat"]
    lines, kind = [], "proxy"
    for name in ("odds_api", "lines_csv"):
        conn = CONNECTORS.get(name)()
        if not conn.available():
            continue
        try:
            got = conn.fetch(stat=stat, max_events=run.state.get("max_events"))
        except Exception as exc:
            run.log("mercado", f"{name} falló: {exc}", "warn")
            continue
        if got:
            lines, kind = got, name
            break
    run.state.update(lines=lines, line_kind=kind)
    if kind == "proxy":
        run.log("mercado", "sin líneas reales: uso línea proxy (prom. 10 + 0.5) — solo demostración", "warn")
        return {"status": "warn", "records": 0, "detail": "línea proxy (sin ODDS_API_KEY ni LINES_CSV)"}
    run.log("mercado", f"{len(lines)} líneas de {kind}")
    return {"records": len(lines), "detail": f"fuente {kind}"}


def _prop_from_row(r, run: Run, line: float, over: float, under: float,
                   home=None, opp=None, injury=None, rest_days=None) -> dict:
    from model.factors import adjust, sd_from_mu
    opp_factor = float(run.state["team_def"].get(opp, 1.0)) if opp else 1.0
    rest = int(rest_days) if rest_days is not None else 2
    mu = adjust(float(r["base"]), b2b=rest <= 1, home=home, opp_factor=opp_factor)
    sd = sd_from_mu(mu, *run.state["sd_ab"])
    sd10 = r["s_sd10"] if r["s_sd10"] == r["s_sd10"] else sd
    prop = {
        "player": r["PLAYER_NAME"], "team": r["TEAM_ABBREVIATION"], "stat": run.state["stat"],
        "line": line, "over_odds": over, "under_odds": under,
        "projection": {"mean": round(mu, 2), "sd": round(sd, 2)},
        "recent": {"games": int(r["games"]), "stat_mean_l10": float(r["s_l10"]), "stat_sd_l10": float(sd10),
                   "min_mean_l5": float(r["min_l5"]), "min_mean_l10": float(r["min_l10"]),
                   "min_sd_l10": float(r["min_sd10"]) if r["min_sd10"] == r["min_sd10"] else 0.0},
        "context": {"home": home, "rest_days": rest, "opp_factor": round(opp_factor, 3), "opp": opp},
    }
    if injury:
        prop["injury"] = {"status": injury.get("status"), "note": injury.get("note")}
    return prop


def agent_reglas(run: Run):
    cfg = load_config()
    errs = validate_config(cfg)
    if errs:
        raise ValueError("; ".join(errs))
    nxt = run.state["next"]
    by_name = {n.lower(): r for n, r in zip(nxt["PLAYER_NAME"], nxt.to_dict("records"))}
    props = []
    if run.state["line_kind"] == "proxy":
        sched = run.state.get("schedule") or {}
        pool = nxt[nxt["min_l10"] >= run.state.get("min_minutes", 15)]
        if sched:
            # Solo jugadores cuyo equipo juega en la próxima fecha del calendario
            slate = min(v["date"] for v in sched.values())
            teams = {t for t, v in sched.items() if v["date"] == slate}
            pool = pool[pool["TEAM_ABBREVIATION"].isin(teams)]
            run.state["slate_date"] = slate
            run.log("reglas", f"jornada {slate}: {len(teams)} equipos, {len(pool)} jugadores con ≥{run.state.get('min_minutes', 15)} min")
        top = pool.sort_values("s_l10", ascending=False).head(run.state["max_props"])
        for r in top.to_dict("records"):
            g = sched.get(r["TEAM_ABBREVIATION"], {})
            props.append(_prop_from_row(r, run, math.floor(r["s_l10"]) + 0.5, -110, -110,
                                        home=g.get("home"), opp=g.get("opp"),
                                        injury=run.state["injuries"].get(r["PLAYER_NAME"].lower()),
                                        rest_days=g.get("rest_days")))
    else:
        seen = set()
        for ln in run.state["lines"]:
            key = (ln["player_name"].lower(), float(ln["line"]))
            r = by_name.get(key[0])
            if r is None or key in seen:
                continue
            seen.add(key)
            team = r["TEAM_ABBREVIATION"]
            home_t, away_t = TEAMS.get(ln.get("home_team", "")), TEAMS.get(ln.get("away_team", ""))
            home = True if team == home_t else False if team == away_t else None
            opp = away_t if home else home_t if home is False else None
            props.append(_prop_from_row(r, run, float(ln["line"]), float(ln["over_odds"]),
                                        float(ln["under_odds"]), home, opp,
                                        run.state["injuries"].get(key[0])))
    verdicts = []
    for p in props:
        res = evaluate(p, cfg)
        res.update(team=p["team"], opp=p["context"].get("opp"), projection=p["projection"],
                   line_source=run.state["line_kind"], odds={"over": p["over_odds"], "under": p["under_odds"]})
        verdicts.append(res)
    verdicts.sort(key=lambda v: (-{"FUERTE": 3, "VALOR": 2, "NEUTRO": 1, "EVITAR": 0}[v["verdict"]], -v["score"]))
    run.state["verdicts"] = verdicts
    for v in verdicts[:12]:
        lvl = {"FUERTE": "good", "VALOR": "good", "NEUTRO": "info", "EVITAR": "danger"}[v["verdict"]]
        run.log("reglas", f"{v['verdict']} {v['player']} {v['stat']} {v['side']} {v['line']} · score {v['score']}"
                + (f" · {', '.join(v['flags'])}" if v["flags"] else ""), lvl, verdict=v["verdict"])
    counts = {k: sum(v["verdict"] == k for v in verdicts) for k in ("FUERTE", "VALOR", "NEUTRO", "EVITAR")}
    return {"records": len(verdicts), "detail": " · ".join(f"{k} {n}" for k, n in counts.items())}


def agent_backtest(run: Run):
    if run.state.get("skip_backtest"):
        return {"status": "skipped", "records": 0, "detail": "omitido"}
    from backtest.walkforward import metrics, run as bt_run
    bt = bt_run(run.state["feats"], run.state["stat"], "reglas")
    m = metrics(bt)
    run.state["backtest"] = m
    run.log("backtest", f"MAE {m['mae_model']:.2f} vs prom.10 {m['mae_baseline_l10']:.2f} · Brier {m['brier']:.4f}")
    return {"records": m["n_games"], "detail": f"MAE {m['mae_model']:.2f} · Brier {m['brier']:.3f}"}


# ---------------------------------------------------------------- probabilidad de victoria

def agent_historial(run: Run):
    if run.state.get("skip_winprob"):
        return {"status": "skipped", "records": 0, "detail": "omitido"}
    if run.state.get("data_source") == "synthetic":
        from data.synthetic import games_from_players  # demo sin red
        games = games_from_players()
        run.log("historial", "sin fuente real: uso partidos sintéticos", "warn")
        run.state["games"] = games
        return {"status": "warn", "records": len(games), "detail": "partidos sintéticos"}
    conn = CONNECTORS.get("espn_games")()
    games = conn.fetch()
    st = conn.last_fetch_stats
    run.state["games"] = games
    seasons = sorted(int(x) for x in games["season"].dropna().unique())
    run.log("historial", f"{len(games)} partidos, temporadas {seasons}, {st['days_requested']} días consultados en paralelo"
            + (f", {len(st['errors'])} días con error" if st["errors"] else ""), "warn" if st["errors"] else "info")
    return {"records": int(len(games)), "detail": f"temporadas {seasons[0]}–{seasons[-1]}" if seasons else ""}


def agent_cuotas(run: Run):
    """Cuotas de las casas de apuestas: historial (ESPN: DraftKings / ESPN BET) para
    entrenar y comparar, y mercados en vivo (Kalshi, The Odds API) para la jornada."""
    if "games" not in run.state:
        return {"status": "skipped", "records": 0, "detail": "sin historial"}
    if run.state.get("data_source") == "synthetic":
        import numpy as np
        g = run.state["games"]
        rng = np.random.default_rng(1)
        odds = {}
        from model.winprob.features import build
        f, _, _ = build(g, with_sequences=False)
        for gid, p in zip(f["game_id"], f["elo_prob"]):
            q = float(np.clip(p + rng.normal(0, 0.04), 0.03, 0.97))
            odds[str(gid)] = {"p_home_close": q, "p_home_open": q, "provider": "sintético"}
        run.state["odds"] = odds
        run.log("cuotas", "sin fuente real: cuotas sintéticas derivadas del Elo", "warn")
        return {"status": "warn", "records": len(odds), "detail": "cuotas sintéticas"}
    conn = CONNECTORS.get("espn_odds")()
    odds = conn.fetch(games=run.state["games"], max_new=int(os.environ.get("ODDS_MAX_NEW", "4000")))
    st = conn.last_fetch_stats
    run.state["odds"] = odds
    with_p = sum(1 for o in odds.values() if o.get("p_home_close") not in (None, ""))
    provs = {}
    for o in odds.values():
        if o.get("provider"):
            provs[o["provider"]] = provs.get(o["provider"], 0) + 1
    run.log("cuotas", f"ESPN: {st['requested']} partidos consultados en paralelo, {with_p} con cuota en caché · "
            + ", ".join(f"{k} {v}" for k, v in sorted(provs.items(), key=lambda x: -x[1])),
            "warn" if st["errors"] else "info")
    live = {}
    for name in ("kalshi", "the_odds_api_h2h"):
        c = CONNECTORS.get(name)()
        if not c.available():
            continue
        try:
            live[name] = c.fetch()
            run.log("cuotas", f"{name}: {len(live[name])} precios en vivo")
        except Exception as exc:
            run.log("cuotas", f"{name} falló: {type(exc).__name__}: {str(exc)[:120]}", "warn")
    run.state["live_markets"] = live
    return {"records": with_p, "detail": f"{with_p} partidos con cuota · en vivo: {', '.join(live) or 'ninguno'}"}


def agent_modelos(run: Run):
    if "games" not in run.state:
        return {"status": "skipped", "records": 0, "detail": "sin historial"}
    from model.winprob.features import build
    from model.winprob.train import train_and_predict
    feats, team_state, seqs = build(run.state["games"], odds=run.state.get("odds"))
    run.state["team_state"] = team_state
    res = train_and_predict(feats, seqs)
    run.state["winprob"] = res
    card = res["card"]
    for n, m in card["models"].items():
        run.log("modelos", f"{n}: log-loss {m['logloss']:.3f} · acierto {m['accuracy']:.1%} · {m.get('val_s', 0)} s")
    e = card["ensamble"]
    mk = card["models"].get("mercado", {})
    run.log("modelos", f"ensamble: log-loss {e['logloss']:.3f} · acierto {e['accuracy']:.1%} · Elo {card['baselines']['elo']['logloss']:.3f}"
            + (f" · mercado {mk['logloss']:.3f}" if mk else "") + f" · cobertura de cuotas {card['market_coverage']['val']:.0%}",
            "good" if e["logloss"] <= min(card["baselines"]["elo"]["logloss"], mk.get("logloss", 9)) else "warn")
    if card["skipped"]:
        run.log("modelos", f"omitidos: {', '.join(card['skipped'])} (falta la librería)", "warn")
    for n, err in card.get("failed", {}).items():
        run.log("modelos", f"{n} falló: {err[:200]}", "error")
    return {"status": "warn" if card["skipped"] or card.get("failed") else "ok", "records": card["n_full"],
            "detail": f"{len(res['models'])} modelos en paralelo · ensamble log-loss {e['logloss']:.3f}"}


def agent_logica(run: Run):
    if "winprob" not in run.state:
        return {"status": "skipped", "records": 0, "detail": "sin modelos"}
    from logic.fol import apply_rules, load
    rules = load(os.path.join(ROOT, "logic", "rules.fol"))
    games = run.state["winprob"]["games"]
    # solo la próxima ventana de 3 días
    if games:
        first = min(g["date"] for g in games)
        last = (datetime.fromisoformat(first) + timedelta(days=2)).date().isoformat()
        games = [g for g in games if g["date"] <= last]
    injured = {}
    for r in run.state.get("injuries", {}).values():
        if str(r.get("status", "")).lower() == "out" and str(r.get("impact", "")).lower() in ("alta", "high"):
            injured[r.get("team")] = True
    live = run.state.get("live_markets", {})
    kal = {}                                   # evento -> {equipo: prob}
    for m in live.get("kalshi", []):
        kal.setdefault(m["event"], {})[m["team"]] = m["prob"]
    toa = {(m["home"], m["away"]): m for m in live.get("the_odds_api_h2h", [])}
    for g in games:
        g["injuries"] = {t: injured.get(t, False) for t in (g["home"], g["away"])}
        alt = {}
        # Kalshi: mismo partido (fecha en el ticker, p. ej. 26DEC02) y aún sin empezar;
        # en juego, su precio es en vivo y no es comparable con la cuota previa.
        d = datetime.fromisoformat(g["date"])
        code = f"{d:%y}{d.strftime('%b').upper()}{d:%d}"
        ev = next((v for k, v in kal.items() if code in str(k) and g["home"] in v and g["away"] in v), None)
        if ev and g.get("status", 1) == 1:
            s_ = ev[g["home"]] + ev[g["away"]]
            alt["kalshi"] = ev[g["home"]] / s_ if s_ > 0 else None
        if (g["home"], g["away"]) in toa:
            alt["the_odds_api"] = toa[(g["home"], g["away"])]["p_home"]
        g["alt_markets"] = alt
    apply_rules(rules, games)
    run.state["winprob_games"] = games
    run.state["fol_rules"] = [{"name": r.name, "text": r.text, "fired": r.fired} for r in rules]
    fired = sum(r.fired for r in rules)
    for g in games[:10]:
        fav = g["home"] if g["p_home"] >= 0.5 else g["away"]
        p = max(g["p_home"], 1 - g["p_home"])
        run.log("logica", f"{g['away']} @ {g['home']}: {fav} {p:.0%} · votos {g['votes_home']}-{g['votes_away']}"
                + (f" · {g.get('verdict')}" if g.get("verdict") else ""), "good" if p >= 0.65 else "info")
    if run.state.get("data_source") != "synthetic":
        n = log_predictions(run)
        run.log("logica", f"{n} predicciones previas guardadas para evaluarlas cuando terminen los partidos")
    return {"records": len(games), "detail": f"{len(rules)} reglas FOL · {fired} disparos"}


# ---------------------------------------------------------------- evaluación del día anterior

PRED_LOG = os.path.join(ROOT, "data", "predictions_log.csv")
PRED_FIELDS = ["game_id", "date", "logged_at", "home", "away", "p_home", "p_home_models", "market_p",
               "has_market", "models"]


def _read_pred_log():
    import csv
    if not os.path.exists(PRED_LOG):
        return []
    with open(PRED_LOG, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def agent_evaluacion(run: Run):
    """Compara las predicciones guardadas ANTES de cada partido con el resultado real.
    Toma la última predicción previa al inicio de cada partido ya terminado."""
    import numpy as np
    if "games" not in run.state:
        return {"status": "skipped", "records": 0, "detail": "sin historial"}
    log = _read_pred_log()
    if not log:
        run.state["track"] = None
        run.log("evaluacion", "todavía no hay predicciones guardadas para evaluar", "warn")
        return {"status": "idle", "records": 0, "detail": "sin predicciones previas"}
    g = run.state["games"]
    finals = {str(r.game_id): r for r in g[g["status"] == 3].itertuples(index=False)}
    last = {}
    for r in log:                                   # la última predicción previa gana
        if r["game_id"] in finals:
            if r["game_id"] not in last or r["logged_at"] > last[r["game_id"]]["logged_at"]:
                last[r["game_id"]] = r
    rows = []
    for gid, r in last.items():
        f = finals[gid]
        y = int(float(f.home_pts) > float(f.away_pts))
        models = json.loads(r["models"]) if r.get("models") else {}
        rows.append({"game_id": gid, "date": r["date"], "home": r["home"], "away": r["away"],
                     "home_pts": int(f.home_pts), "away_pts": int(f.away_pts), "home_win": y,
                     "p_home": float(r["p_home"]), "p_home_models": float(r["p_home_models"]),
                     "market_p": float(r["market_p"]) if r.get("market_p") not in (None, "") else None,
                     "has_market": r.get("has_market") in ("1", "True", "true"), "models": models})
    if not rows:
        run.state["track"] = None
        return {"status": "idle", "records": 0, "detail": "ningún partido predicho ha terminado"}

    def summary(rs):
        if not rs:
            return None
        y = np.array([r["home_win"] for r in rs])
        out = {"n": len(rs)}
        for key, getter in (("sistema", lambda r: r["p_home"]), ("ensamble", lambda r: r["p_home_models"])):
            p = np.clip(np.array([getter(r) for r in rs]), 1e-4, 1 - 1e-4)
            out[key] = {"accuracy": float(np.mean((p > 0.5) == (y == 1))),
                        "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
                        "brier": float(np.mean((p - y) ** 2))}
        mk = [r for r in rs if r["has_market"] and r["market_p"] is not None]
        if mk:
            ym = np.array([r["home_win"] for r in mk])
            pm = np.clip(np.array([r["market_p"] for r in mk]), 1e-4, 1 - 1e-4)
            ps = np.clip(np.array([r["p_home"] for r in mk]), 1e-4, 1 - 1e-4)
            out["mercado"] = {"n": len(mk), "accuracy": float(np.mean((pm > 0.5) == (ym == 1))),
                              "logloss": float(-np.mean(ym * np.log(pm) + (1 - ym) * np.log(1 - pm)))}
            out["sistema_en_partidos_con_cuota"] = {"logloss": float(-np.mean(ym * np.log(ps) + (1 - ym) * np.log(1 - ps)))}
        per = {}
        for r in rs:
            for m, p in r["models"].items():
                per.setdefault(m, []).append((p, r["home_win"]))
        out["modelos"] = {m: {"accuracy": float(np.mean([(p > 0.5) == (yy == 1) for p, yy in v])), "n": len(v)}
                          for m, v in per.items()}
        return out

    rows.sort(key=lambda r: (r["date"], r["game_id"]))
    yesterday = (datetime.now(timezone(timedelta(hours=-5))) - timedelta(days=1)).date().isoformat()
    last_day = max(r["date"] for r in rows)
    day = yesterday if any(r["date"] == yesterday for r in rows) else last_day
    day_rows = [r for r in rows if r["date"] == day]
    track = {"day": day, "dia": summary(day_rows), "acumulado": summary(rows),
             "desde": rows[0]["date"], "partidos": rows[-60:][::-1]}
    run.state["track"] = track
    d = track["dia"]
    run.log("evaluacion", f"{day}: el sistema acertó {round(d['sistema']['accuracy'] * d['n'])} de {d['n']} "
            f"({d['sistema']['accuracy']:.0%}) · log-loss {d['sistema']['logloss']:.3f}"
            + (f" · mercado {d['mercado']['accuracy']:.0%}" if d.get("mercado") else ""), "good" if d["sistema"]["accuracy"] >= 0.6 else "info")
    a = track["acumulado"]
    run.log("evaluacion", f"acumulado desde {track['desde']}: {a['sistema']['accuracy']:.1%} en {a['n']} partidos")
    return {"records": len(rows), "detail": f"{day}: {d['sistema']['accuracy']:.0%} de {d['n']} · acumulado {a['sistema']['accuracy']:.0%} de {a['n']}"}


def log_predictions(run: Run):
    """Guarda las predicciones de partidos que AÚN NO empiezan (para evaluarlas mañana)."""
    import csv
    games = [g for g in run.state.get("winprob_games", []) if g.get("status", 1) == 1]
    if not games:
        return 0
    exists = os.path.exists(PRED_LOG)
    os.makedirs(os.path.dirname(PRED_LOG), exist_ok=True)
    stamp = now()
    with open(PRED_LOG, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PRED_FIELDS)
        if not exists:
            w.writeheader()
        for g in games:
            ctx = g.get("context", {})
            w.writerow({"game_id": g["game_id"], "date": g["date"], "logged_at": stamp, "home": g["home"],
                        "away": g["away"], "p_home": round(g["p_home"], 5),
                        "p_home_models": round(g.get("p_home_models", g["p_home"]), 5),
                        "market_p": round(ctx["market_p"], 5) if ctx.get("has_market") else "",
                        "has_market": int(bool(ctx.get("has_market"))),
                        "models": json.dumps({k: round(v, 5) for k, v in g["models"].items()})})
    return len(games)


# ---------------------------------------------------------------- publicación

def load_history() -> list:
    url = os.environ.get("SITE_URL")
    local = os.path.join(SITE_DATA, "history.json")
    try:
        if url:
            with urllib.request.urlopen(url.rstrip("/") + "/data/history.json", timeout=15) as r:
                return json.loads(r.read().decode())
        if os.path.exists(local):
            with open(local, encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return []


def build_players(run: Run) -> list:
    """Todos los jugadores de la temporada actual con sus promedios."""
    df = run.state.get("df")
    if df is None or len(df) == 0:
        return []
    cur = df[df["SEASON"] == df["SEASON"].max()]
    agg = (cur.sort_values("GAME_DATE").groupby("PLAYER_ID")
           .agg(name=("PLAYER_NAME", "last"), team=("TEAM_ABBREVIATION", "last"), gp=("GAME_ID", "nunique"),
                min=("MIN", "mean"), pts=("PTS", "mean"), reb=("REB", "mean"), ast=("AST", "mean"),
                fg3m=("FG3M", "mean"), last=("GAME_DATE", "max")).reset_index())
    last5 = cur.sort_values("GAME_DATE").groupby("PLAYER_ID").tail(5).groupby("PLAYER_ID")["PTS"].mean()
    agg["pts_l5"] = agg["PLAYER_ID"].map(last5)
    props = {v["player"]: v for v in run.state.get("verdicts", [])}
    out = []
    for r in agg.sort_values("pts", ascending=False).to_dict("records"):
        v = props.get(r["name"])
        out.append({"id": int(r["PLAYER_ID"]), "name": r["name"], "team": r["team"], "gp": int(r["gp"]),
                    "min": round(r["min"], 1), "pts": round(r["pts"], 1), "reb": round(r["reb"], 1),
                    "ast": round(r["ast"], 1), "fg3m": round(r["fg3m"], 1), "pts_l5": round(r["pts_l5"], 1),
                    "last_game": str(pd_date(r["last"])),
                    "prop": {"line": v["line"], "side": v["side"], "score": v["score"], "verdict": v["verdict"]} if v else None})
    return out


def pd_date(x):
    try:
        return x.date()
    except AttributeError:
        return x


def build_teams(run: Run) -> list:
    """Los 30 equipos: récord, Elo, forma, racha, próximo partido y su probabilidad."""
    ts = run.state.get("team_state", {})
    sched = run.state.get("schedule", {})
    games = run.state.get("winprob_games", [])
    nextp = {}
    for g in games:
        for t, p in ((g["home"], g["p_home"]), (g["away"], 1 - g["p_home"])):
            if t not in nextp:
                nextp[t] = {"opp": g["away"] if t == g["home"] else g["home"], "home": t == g["home"],
                            "date": g["date"], "p_win": round(p, 4),
                            "votes": g["votes_home"] if t == g["home"] else g["votes_away"],
                            "n_models": g["n_models"], "verdict": g.get("verdict")}
    teams = sorted(set(ts) | set(sched) | set(TEAM_NAMES))
    out = []
    for t in teams:
        if t not in TEAM_NAMES:
            continue
        s = ts.get(t, {})
        nx = nextp.get(t) or ({"opp": sched[t]["opp"], "home": sched[t]["home"], "date": sched[t]["date"]} if t in sched else None)
        out.append({"team": t, "name": TEAM_NAMES.get(t, t), "wins": s.get("wins"), "losses": s.get("losses"),
                    "elo": round(s["elo"], 1) if "elo" in s else None, "win10": s.get("win10"),
                    "margin10": round(s["margin10"], 1) if "margin10" in s else None,
                    "streak": s.get("streak"), "form3": s.get("form3"), "form10": s.get("form10"), "next": nx})
    out.sort(key=lambda x: -(x["elo"] or 0))
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


def _season_label(y):
    try:
        y = int(y)
        return f"{y - 1}-{str(y)[-2:]}"
    except (TypeError, ValueError):
        return None


def _games_frame(run: Run):
    import pandas as pd
    g = run.state.get("games")
    if g is None:
        return None
    g = g.copy()
    for c, v in (("time_utc", None), ("season_type", 2)):
        if c not in g:
            g[c] = v
    g["date"] = pd.to_datetime(g["date"])
    g["time_utc"] = g["time_utc"].fillna("").astype(str)
    return g


def build_schedule(run: Run) -> dict:
    """Partidos de hoy (incluidos los en juego) y de los próximos 14 días."""
    import pandas as pd
    g = _games_frame(run)
    if g is None:
        return {"games": []}
    today = pd.Timestamp(datetime.now(timezone(timedelta(hours=-5))).date())
    cur = g[(g["date"] >= today - pd.Timedelta(days=1)) & (g["date"] <= today + pd.Timedelta(days=14))]
    preds = {x["game_id"]: x for x in run.state.get("winprob", {}).get("games", [])}
    preds.update({x["game_id"]: x for x in run.state.get("winprob_games", [])})
    odds = run.state.get("odds", {})
    out = []
    for r in cur.sort_values(["date", "time_utc"]).itertuples(index=False):
        gid = str(r.game_id)
        pr = preds.get(gid)
        o = odds.get(gid) or {}
        mp = o.get("p_home_close") or o.get("p_home_open")
        out.append({"game_id": gid, "date": str(r.date.date()), "time_utc": r.time_utc or None, "home": r.home, "away": r.away,
                    "status": int(r.status) if r.status == r.status else 1,
                    "home_pts": None if pd.isna(r.home_pts) else int(r.home_pts),
                    "away_pts": None if pd.isna(r.away_pts) else int(r.away_pts),
                    "p_home": round(pr["p_home"], 4) if pr else None,
                    "votes": [pr["votes_home"], pr["votes_away"]] if pr else None,
                    "verdict": pr.get("verdict") if pr else None,
                    "market_p": round(float(mp), 4) if mp not in (None, "") else None,
                    "provider": o.get("provider")})
    return {"generated_at": now(), "today": str(today.date()), "games": out, "team_names": TEAM_NAMES}


def build_games_history(run: Run) -> dict:
    """Todos los partidos terminados del historial con cuota de cierre y, si existe,
    la predicción guardada antes del partido."""
    import pandas as pd
    g = _games_frame(run)
    if g is None:
        return {"games": []}
    fin = g[g["status"] == 3].sort_values(["date", "time_utc"], ascending=False)
    odds = run.state.get("odds", {})
    pred = {}
    for r in _read_pred_log():
        if r["game_id"] not in pred or r["logged_at"] > pred[r["game_id"]]["logged_at"]:
            pred[r["game_id"]] = r
    rows = []
    for r in fin.itertuples(index=False):
        if pd.isna(r.home_pts) or pd.isna(r.away_pts):
            continue
        gid = str(r.game_id)
        o = odds.get(gid) or {}
        mp = o.get("p_home_close") or o.get("p_home_open")
        p = pred.get(gid)
        rows.append([gid, str(r.date.date()), _season_label(r.season), int(r.season_type) if r.season_type == r.season_type else 2,
                     r.home, r.away, int(r.home_pts), int(r.away_pts),
                     round(float(mp), 4) if mp not in (None, "") else None,
                     round(float(p["p_home"]), 4) if p else None])
    return {"generated_at": now(), "columns": ["game_id", "date", "season", "season_type", "home", "away",
                                                "home_pts", "away_pts", "market_p", "p_home"],
            "games": rows, "team_names": TEAM_NAMES}


def publish(run: Run):
    os.makedirs(SITE_DATA, exist_ok=True)
    cfg = load_config()
    verdicts = run.state.get("verdicts", [])
    flag_counts = {}
    for v in verdicts:
        for f in v["flags"]:
            flag_counts[f] = flag_counts.get(f, 0) + 1
    kpis = {
        "players": int(run.state["df"]["PLAYER_ID"].nunique()) if "df" in run.state else 0,
        "props_scored": len(verdicts),
        **{k.lower(): sum(v["verdict"] == k for v in verdicts) for k in ("FUERTE", "VALOR", "NEUTRO", "EVITAR")},
        "flags_triggered": sum(flag_counts.values()),
        "avg_score": round(sum(v["score"] for v in verdicts) / len(verdicts), 1) if verdicts else None,
        "agents_ok": sum(a["status"] in ("ok", "idle", "skipped") for a in run.agents),
        "agents_total": len(run.agents),
    }
    connectors = []
    for name in CONNECTORS.names():
        meta = CONNECTORS.meta(name)
        connectors.append({**meta, **CONNECTORS.get(name)().health(),
                           "active": name in (run.state.get("data_source"), run.state.get("line_kind"))})
    status = {
        "generated_at": now(), "started_at": run.started, "stat": run.state.get("stat"),
        "data_source": run.state.get("data_source"), "fallback": run.state.get("fallback", False),
        "line_kind": run.state.get("line_kind"), "last_game_date": run.state.get("last_date"),
        "slate_date": run.state.get("slate_date"),
        "rules_version": cfg.get("version"), "kpis": kpis, "flag_counts": flag_counts,
        "agents": run.agents, "connectors": connectors,
        "rules": {
            "checks": [{"name": n, "enabled": c["enabled"], "weight": c["weight"],
                        "description": CHECKS.meta(n).get("description", "")} for n, c in cfg["checks"].items()],
            "flags": [{"name": n, "enabled": f["enabled"], "action": f["action"], "verdict": f["verdict"],
                       "description": FLAGS.meta(n).get("description", "")} for n, f in cfg["flags"].items()],
            "verdicts": cfg["verdicts"],
        },
        "repo": os.environ.get("GITHUB_REPOSITORY"), "run_url": (
            f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            if os.environ.get("GITHUB_RUN_ID") else None),
    }
    history = (load_history() + [{"t": status["generated_at"], **kpis}])[-90:]
    files = {"status.json": status, "verdicts.json": verdicts, "events.json": run.events[-300:],
             "history.json": history}
    if "backtest" in run.state:
        files["backtest.json"] = run.state["backtest"]
    if run.state.get("track"):
        files["track_record.json"] = run.state["track"]
    files["players.json"] = build_players(run)
    if "games" in run.state:
        files["schedule.json"] = build_schedule(run)
        files["games_history.json"] = build_games_history(run)
    files["teams.json"] = build_teams(run)
    if "winprob" in run.state:
        files["winprob.json"] = {
            "generated_at": now(), "models": run.state["winprob"]["models"],
            "weights": run.state["winprob"]["weights"], "card": run.state["winprob"]["card"],
            "rules": run.state.get("fol_rules", []), "games": run.state.get("winprob_games", []),
            "team_names": TEAM_NAMES,
        }
    for name, obj in files.items():
        with open(os.path.join(SITE_DATA, name), "w", encoding="utf-8") as f:
            json.dump(clean(obj), f, ensure_ascii=False, default=str,
                      **({"separators": (",", ":")} if name == "games_history.json" else {"indent": 1}))
    print(f"Publicado en {SITE_DATA}: {', '.join(files)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.environ.get("STATS_SOURCE", "espn"))
    ap.add_argument("--seasons", nargs="+", default=os.environ.get("NBA_SEASONS", "2024-25 2025-26").split())
    ap.add_argument("--stat", default=os.environ.get("PROP_STAT", "PTS"))
    ap.add_argument("--max-props", type=int, default=int(os.environ.get("MAX_PROPS", "500")))
    ap.add_argument("--min-minutes", type=float, default=15)
    ap.add_argument("--skip-winprob", action="store_true")
    ap.add_argument("--max-events", type=int, default=int(os.environ.get("ODDS_MAX_EVENTS", "5")))
    ap.add_argument("--skip-backtest", action="store_true")
    a = ap.parse_args(argv)

    run = Run()
    run.state.update(source=a.source, seasons=a.seasons, stat=a.stat, max_props=a.max_props,
                     min_minutes=a.min_minutes, skip_winprob=a.skip_winprob,
                     max_events=a.max_events, skip_backtest=a.skip_backtest)
    run.log("runner", f"inicio · fuente {a.source} · stat {a.stat}")
    pipeline = [
        ("ingesta", "Descarga game logs (conector stats)", agent_ingesta, True),
        ("lesiones", "Lee el reporte de lesiones", agent_lesiones, False),
        ("features", "Calcula features sin fuga", agent_features, True),
        ("proyeccion", "Proyecta μ y σ por jugador", agent_proyeccion, True),
        ("mercado", "Trae líneas de props", agent_mercado, True),
        ("reglas", "Puntaje, veredicto y banderas", agent_reglas, True),
        ("historial", "Historial de partidos (ESPN, en paralelo)", agent_historial, False),
        ("evaluacion", "Compara las predicciones de ayer con los resultados", agent_evaluacion, False),
        ("cuotas", "Cuotas de casas de apuestas (historial y en vivo)", agent_cuotas, False),
        ("modelos", "Entrena Bayes, Markov, Árboles y Transformer en paralelo + mercado", agent_modelos, False),
        ("logica", "Ensamble con votación + reglas FOL", agent_logica, False),
        ("backtest", "Walk-forward y calibración", agent_backtest, False),
    ]
    code = 0
    try:
        for name, role, fn, required in pipeline:
            run.step(name, role, fn, required)
    except Exception:
        code = 1
    run.log("runner", "fin" if code == 0 else "fin con errores", "info" if code == 0 else "error")
    publish(run)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
