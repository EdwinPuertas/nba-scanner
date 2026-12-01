"""Entrenamiento EN PARALELO de los modelos de victoria y predicción de la jornada.

1. Divide en el tiempo: entrena con el 80 % más antiguo de los partidos terminados
   y valida con el 20 % más reciente (sin mezclar el futuro con el pasado).
2. Entrena cada modelo en un proceso distinto (ProcessPoolExecutor).
3. Calcula log-loss, Brier y acierto por modelo y del ensamble; fija los pesos.
4. Reentrena con todos los partidos terminados (también en paralelo), guarda los
   artefactos en logic/models/ y predice los partidos próximos.
"""
from __future__ import annotations

import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from model.winprob.models import (MODELS, accuracy, brier, ensemble, ensemble_weights, log_loss,
                                  model_dir, save_card, torch_available)


def save_artifact(name, m, d):
    if name == "transformer":
        m.save(os.path.join(d, "transformer.pt"))
    else:
        with open(os.path.join(d, f"{name}.pkl"), "wb") as f:
            pickle.dump(m, f)
    if name == "markov":
        save_card(os.path.join(d, "markov_transitions.json"), m.to_json())


def _job(args):
    """Corre en un proceso aparte: entrena un modelo, predice y (si se pide) guarda
    el artefacto ahí mismo. No devuelve el objeto: algunos (PyTorch) no se pueden
    serializar entre procesos."""
    name, X_tr, y_tr, seq_tr, preds_for, save_dir = args
    t0 = time.time()
    try:
        m = MODELS[name]()
        m.fit(X_tr, y_tr, seqs=seq_tr)
        out = {k: np.asarray(m.predict(X, seqs=s), dtype=float) for k, (X, s) in preds_for.items()}
        if save_dir:
            save_artifact(name, m, save_dir)
        return name, out, round(time.time() - t0, 2), None
    except Exception as exc:  # un modelo que falla no tumba a los demás
        return name, None, round(time.time() - t0, 2), f"{type(exc).__name__}: {exc}"


def _subset(seqs, idx):
    if seqs is None or seqs[0] is None:
        return None
    return seqs[0][idx], seqs[1][idx]


def available_models(include=None):
    names = include or list(MODELS)
    return [n for n in names if n != "transformer" or torch_available()]


def train_and_predict(feats: pd.DataFrame, seqs, workers: int | None = None, include=None) -> dict:
    names = available_models(include)
    done = feats.index[feats["home_win"].notna()].to_numpy()
    # Próximos = no terminados y con fecha de hoy en adelante (hora del Este de EE. UU.).
    # ESPN deja algunos partidos aplazados de temporadas pasadas sin cerrar: se ignoran.
    today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()
    upcoming = feats.index[(feats["status"] != 3) & feats["home_win"].isna() & (feats["date"] >= today)].to_numpy()
    if len(done) < 200:
        raise RuntimeError(f"pocos partidos terminados para entrenar ({len(done)})")
    cut = int(len(done) * 0.8)
    tr, va = done[:cut], done[cut:]
    y = feats["home_win"].to_numpy()
    workers = workers or min(len(names), os.cpu_count() or 2)

    # --- fase 1: validación temporal, un proceso por modelo
    jobs = [(n, feats.loc[tr], y[tr].astype(int), _subset(seqs, tr),
             {"val": (feats.loc[va], _subset(seqs, va))}, None) for n in names]
    val_pred, timings, failed = {}, {}, {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, out, secs, err in ex.map(_job, jobs):
            if err:
                failed[name] = err
                continue
            val_pred[name] = out["val"]
            timings[name] = {"val_s": secs}
    names = [n for n in names if n in val_pred]
    if not names:
        raise RuntimeError(f"todos los modelos fallaron: {failed}")
    yv = y[va].astype(int)
    metrics = {n: {"logloss": log_loss(yv, p), "brier": brier(yv, p), "accuracy": accuracy(yv, p)}
               for n, p in val_pred.items()}
    weights = ensemble_weights({n: metrics[n]["logloss"] for n in names})
    ens_val = np.array([ensemble({n: val_pred[n][i] for n in names}, weights)["p_home"] for i in range(len(va))])
    vote_val = np.array([sum(val_pred[n][i] > 0.5 for n in names) > len(names) / 2 for i in range(len(va))])
    metrics["ensamble"] = {"logloss": log_loss(yv, ens_val), "brier": brier(yv, ens_val),
                           "accuracy": accuracy(yv, ens_val),
                           "accuracy_voto_duro": float(np.mean(vote_val == (yv == 1)))}
    # acierto mensual en validación: ensamble frente a la casa (para la vista Backtest)
    vdf = pd.DataFrame({"month": feats.loc[va, "date"].dt.to_period("M").astype(str).to_numpy(), "y": yv,
                        "ens": ens_val, "mk": feats.loc[va, "market_p"].to_numpy(),
                        "has": feats.loc[va, "has_market"].to_numpy()})
    monthly = []
    for mth, d in vdf.groupby("month"):
        dm = d[d["has"] == 1]
        monthly.append({"month": mth, "n": int(len(d)),
                        "ens_acc": float(np.mean((d["ens"] > 0.5) == (d["y"] == 1))),
                        "market_acc": float(np.mean((dm["mk"] > 0.5) == (dm["y"] == 1))) if len(dm) else None})
    metrics["monthly"] = monthly
    base_elo = feats.loc[va, "elo_prob"].to_numpy()
    metrics["base_elo"] = {"logloss": log_loss(yv, base_elo), "brier": brier(yv, base_elo),
                           "accuracy": accuracy(yv, base_elo)}
    has_m = feats.loc[va, "has_market"].to_numpy() == 1
    metrics["market_coverage"] = {"val": float(has_m.mean()) if len(has_m) else 0.0,
                                  "all": float((feats.loc[done, "has_market"] == 1).mean())}
    if has_m.sum() >= 50:
        # comparación justa: solo partidos con cuota real
        sub = {n: val_pred[n][has_m] for n in names}
        ens_sub = ens_val[has_m]
        metrics["solo_con_cuota"] = {
            "n": int(has_m.sum()),
            **{n: {"logloss": log_loss(yv[has_m], p), "accuracy": accuracy(yv[has_m], p)} for n, p in sub.items()},
            "ensamble": {"logloss": log_loss(yv[has_m], ens_sub), "accuracy": accuracy(yv[has_m], ens_sub)}}
    metrics["base_local"] = {"accuracy": float(np.mean(yv == 1)), "logloss": log_loss(yv, np.full(len(yv), yv.mean())),
                             "brier": brier(yv, np.full(len(yv), yv.mean()))}

    # --- fase 2: reentrenar con todo y predecir la jornada, en paralelo
    # cada proceso guarda su modelo en logic/models/
    d = model_dir()
    jobs = [(n, feats.loc[done], y[done].astype(int), _subset(seqs, done),
             {"next": (feats.loc[upcoming], _subset(seqs, upcoming))}, d) for n in names]
    next_pred = {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, out, secs, err in ex.map(_job, jobs):
            if err:
                failed[name] = err
                continue
            next_pred[name] = out["next"]
            timings[name]["full_s"] = secs
    names = [n for n in names if n in next_pred]
    card = {
        "trained_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
        "n_train_val": int(len(tr)), "n_val": int(len(va)), "n_full": int(len(done)),
        "val_from": str(feats.loc[va[0], "date"].date()) if len(va) else None,
        "models": {n: {"description": MODELS[n].description, **metrics[n], **timings.get(n, {})} for n in names},
        "ensamble": {**metrics["ensamble"], "weights": weights},
        "baselines": {"elo": metrics["base_elo"], "siempre_local": metrics["base_local"]},
        "market_coverage": metrics["market_coverage"],
        "monthly": metrics["monthly"],
        "solo_con_cuota": metrics.get("solo_con_cuota"),
        "skipped": [n for n in (include or list(MODELS)) if n not in names and n not in failed],
        "failed": failed,
    }
    save_card(os.path.join(d, "model_card.json"), card)

    games = []
    for j, i in enumerate(upcoming):
        r = feats.loc[i]
        probs = {n: float(next_pred[n][j]) for n in names}
        games.append({"game_id": str(r["game_id"]), "date": str(r["date"].date()), "status": int(r["status"]),
                      "home": str(r["home"]),
                      "away": str(r["away"]),
                      "models": probs, **ensemble(probs, weights),
                      "context": {k: (float(r[k]) if isinstance(r[k], (int, float, np.floating, np.integer)) else r[k])
                                  for k in ("home_elo", "away_elo", "elo_diff", "home_rest", "away_rest",
                                            "home_b2b", "away_b2b", "home_win10", "away_win10",
                                            "home_streak", "away_streak", "home_form3", "away_form3",
                                            "has_market", "market_p", "market_spread")},
                      "market_provider": r.get("market_provider"),
                      "market_p_open": None if pd.isna(r.get("market_p_open")) else float(r.get("market_p_open"))})
    return {"card": card, "games": games, "weights": weights, "models": names}
