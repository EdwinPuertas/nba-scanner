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


def _job(args):
    """Corre en un proceso aparte: entrena un modelo y predice los conjuntos pedidos."""
    name, X_tr, y_tr, seq_tr, preds_for = args
    t0 = time.time()
    m = MODELS[name]()
    m.fit(X_tr, y_tr, seqs=seq_tr)
    out = {k: m.predict(X, seqs=s) for k, (X, s) in preds_for.items()}
    return name, m, out, round(time.time() - t0, 2)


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
    upcoming = feats.index[(feats["status"] != 3) & feats["home_win"].isna()].to_numpy()
    if len(done) < 200:
        raise RuntimeError(f"pocos partidos terminados para entrenar ({len(done)})")
    cut = int(len(done) * 0.8)
    tr, va = done[:cut], done[cut:]
    y = feats["home_win"].to_numpy()
    workers = workers or min(len(names), os.cpu_count() or 2)

    # --- fase 1: validación temporal, un proceso por modelo
    jobs = [(n, feats.loc[tr], y[tr].astype(int), _subset(seqs, tr),
             {"val": (feats.loc[va], _subset(seqs, va))}) for n in names]
    val_pred, timings = {}, {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, _, out, secs in ex.map(_job, jobs):
            val_pred[name] = out["val"]
            timings[name] = {"val_s": secs}
    yv = y[va].astype(int)
    metrics = {n: {"logloss": log_loss(yv, p), "brier": brier(yv, p), "accuracy": accuracy(yv, p)}
               for n, p in val_pred.items()}
    weights = ensemble_weights({n: m["logloss"] for n, m in metrics.items()})
    ens_val = np.array([ensemble({n: val_pred[n][i] for n in names}, weights)["p_home"] for i in range(len(va))])
    vote_val = np.array([sum(val_pred[n][i] > 0.5 for n in names) > len(names) / 2 for i in range(len(va))])
    metrics["ensamble"] = {"logloss": log_loss(yv, ens_val), "brier": brier(yv, ens_val),
                           "accuracy": accuracy(yv, ens_val),
                           "accuracy_voto_duro": float(np.mean(vote_val == (yv == 1)))}
    base_elo = feats.loc[va, "elo_prob"].to_numpy()
    metrics["base_elo"] = {"logloss": log_loss(yv, base_elo), "brier": brier(yv, base_elo),
                           "accuracy": accuracy(yv, base_elo)}
    metrics["base_local"] = {"accuracy": float(np.mean(yv == 1)), "logloss": log_loss(yv, np.full(len(yv), yv.mean())),
                             "brier": brier(yv, np.full(len(yv), yv.mean()))}

    # --- fase 2: reentrenar con todo y predecir la jornada, en paralelo
    jobs = [(n, feats.loc[done], y[done].astype(int), _subset(seqs, done),
             {"next": (feats.loc[upcoming], _subset(seqs, upcoming))}) for n in names]
    next_pred, fitted = {}, {}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, m, out, secs in ex.map(_job, jobs):
            next_pred[name] = out["next"]
            fitted[name] = m
            timings[name]["full_s"] = secs

    # --- artefactos en logic/models/
    d = model_dir()
    for name, m in fitted.items():
        if name == "transformer":
            m.save(os.path.join(d, "transformer.pt"))
        else:
            with open(os.path.join(d, f"{name}.pkl"), "wb") as f:
                pickle.dump(m, f)
        if name == "markov":
            save_card(os.path.join(d, "markov_transitions.json"), m.to_json())
    card = {
        "trained_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
        "n_train_val": int(len(tr)), "n_val": int(len(va)), "n_full": int(len(done)),
        "val_from": str(feats.loc[va[0], "date"].date()) if len(va) else None,
        "models": {n: {"description": MODELS[n].description, **metrics[n], **timings.get(n, {})} for n in names},
        "ensamble": {**metrics["ensamble"], "weights": weights},
        "baselines": {"elo": metrics["base_elo"], "siempre_local": metrics["base_local"]},
        "skipped": [n for n in (include or list(MODELS)) if n not in names],
    }
    save_card(os.path.join(d, "model_card.json"), card)

    games = []
    for j, i in enumerate(upcoming):
        r = feats.loc[i]
        probs = {n: float(next_pred[n][j]) for n in names}
        games.append({"game_id": str(r["game_id"]), "date": str(r["date"].date()), "home": str(r["home"]),
                      "away": str(r["away"]),
                      "models": probs, **ensemble(probs, weights),
                      "context": {k: (float(r[k]) if isinstance(r[k], (int, float, np.floating, np.integer)) else r[k])
                                  for k in ("home_elo", "away_elo", "elo_diff", "home_rest", "away_rest",
                                            "home_b2b", "away_b2b", "home_win10", "away_win10",
                                            "home_streak", "away_streak", "home_form3", "away_form3")}})
    return {"card": card, "games": games, "weights": weights, "models": names}
