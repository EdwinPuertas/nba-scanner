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
from datetime import datetime, timezone

from agents.teams import TEAMS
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
        pool = nxt[nxt["min_l10"] >= 20]
        if sched:
            # Solo jugadores cuyo equipo juega en la próxima fecha del calendario
            slate = min(v["date"] for v in sched.values())
            teams = {t for t, v in sched.items() if v["date"] == slate}
            pool = pool[pool["TEAM_ABBREVIATION"].isin(teams)]
            run.state["slate_date"] = slate
            run.log("reglas", f"jornada {slate}: {len(teams)} equipos, {len(pool)} jugadores con ≥20 min")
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
    for name, obj in files.items():
        with open(os.path.join(SITE_DATA, name), "w", encoding="utf-8") as f:
            json.dump(clean(obj), f, ensure_ascii=False, indent=1, default=str)
    print(f"Publicado en {SITE_DATA}: {', '.join(files)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.environ.get("STATS_SOURCE", "espn"))
    ap.add_argument("--seasons", nargs="+", default=os.environ.get("NBA_SEASONS", "2024-25 2025-26").split())
    ap.add_argument("--stat", default=os.environ.get("PROP_STAT", "PTS"))
    ap.add_argument("--max-props", type=int, default=60)
    ap.add_argument("--max-events", type=int, default=int(os.environ.get("ODDS_MAX_EVENTS", "5")))
    ap.add_argument("--skip-backtest", action="store_true")
    a = ap.parse_args(argv)

    run = Run()
    run.state.update(source=a.source, seasons=a.seasons, stat=a.stat, max_props=a.max_props,
                     max_events=a.max_events, skip_backtest=a.skip_backtest)
    run.log("runner", f"inicio · fuente {a.source} · stat {a.stat}")
    pipeline = [
        ("ingesta", "Descarga game logs (conector stats)", agent_ingesta, True),
        ("lesiones", "Lee el reporte de lesiones", agent_lesiones, False),
        ("features", "Calcula features sin fuga", agent_features, True),
        ("proyeccion", "Proyecta μ y σ por jugador", agent_proyeccion, True),
        ("mercado", "Trae líneas de props", agent_mercado, True),
        ("reglas", "Puntaje, veredicto y banderas", agent_reglas, True),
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
