"""Cuatro modelos de probabilidad de victoria del local + ensamble con votación.

- bayes:       Naive Bayes gaussiano sobre features estandarizadas.
- markov:      cadena de Markov de orden 3 sobre la forma (últimos 3 resultados W/L)
               de cada equipo, con suavizado de Laplace; combina ambos equipos con log5.
- arboles:     gradient boosting de árboles (HistGradientBoostingClassifier).
- transformer: encoder Transformer (PyTorch) sobre los últimos 10 partidos de cada
               equipo + diferencia de Elo. Opcional: si no hay PyTorch, se omite.

Todos devuelven P(gana el local). El ensamble combina por voto suave ponderado
(pesos según log-loss de validación) y reporta el voto duro (cuántos modelos
eligen a cada equipo).
"""
from __future__ import annotations

import json
import math
import os
from collections import defaultdict

import numpy as np

from model.winprob.features import FEATURES, SEQ_DIM, SEQ_LEN

EPS = 1e-4


def clip(p):
    return np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)


def log_loss(y, p):
    p = clip(p)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y, p):
    return float(np.mean((clip(p) - np.asarray(y, dtype=float)) ** 2))


def accuracy(y, p):
    return float(np.mean((np.asarray(p) > 0.5) == (np.asarray(y) == 1)))


# ------------------------------------------------------------------ Bayes
class BayesModel:
    """Naive Bayes gaussiano con calibración sigmoide.

    Naive Bayes supone features independientes; por eso usa solo 6 poco
    correlacionadas y se calibra (sin calibrar es demasiado confiado)."""
    name = "bayes"
    description = "Naive Bayes gaussiano calibrado sobre 7 features (incluye la cuota del mercado)"
    FEATS = ["elo_diff", "win10_diff", "margin10_diff", "rest_diff", "home_b2b", "away_b2b", "market_logit"]

    def _X(self, X):
        Z = X.assign(rest_diff=X["home_rest"] - X["away_rest"])
        return Z[self.FEATS].to_numpy(float)

    def fit(self, X, y, **kw):
        from sklearn.calibration import CalibratedClassifierCV
        from sklearn.naive_bayes import GaussianNB
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        base = make_pipeline(StandardScaler(), GaussianNB())
        self.m = CalibratedClassifierCV(base, method="sigmoid", cv=5).fit(self._X(X), y)
        return self

    def predict(self, X, **kw):
        return self.m.predict_proba(self._X(X))[:, 1]


# ------------------------------------------------------------------ Markov
class MarkovModel:
    """P(ganar | forma de los últimos 3 partidos, localía). Orden 3, Laplace."""
    name = "markov"
    description = "Cadena de Markov de orden 3 sobre la forma W/L, combinada con log5"

    def fit(self, X, y, **kw):
        counts = defaultdict(lambda: [1.0, 2.0])            # [victorias+1, partidos+2]
        for fh, fa, yy in zip(X["home_form3"], X["away_form3"], y):
            counts[(str(fh), 1)][0] += yy
            counts[(str(fh), 1)][1] += 1
            counts[(str(fa), 0)][0] += 1 - yy
            counts[(str(fa), 0)][1] += 1
        self.table = {f"{k[0] or '-'}|{'local' if k[1] else 'visita'}": v[0] / v[1] for k, v in counts.items()}
        return self

    def _p(self, form, home):
        key = f"{form or '-'}|{'local' if home else 'visita'}"
        if key in self.table:
            return self.table[key]
        return 0.55 if home else 0.45

    def predict(self, X, **kw):
        out = []
        for fh, fa in zip(X["home_form3"], X["away_form3"]):
            ph, pa = self._p(str(fh) if isinstance(fh, str) else "", True), self._p(str(fa) if isinstance(fa, str) else "", False)
            num = ph * (1 - pa)
            out.append(num / (num + pa * (1 - ph)))
        return np.array(out)

    def to_json(self):
        return {"order": 3, "transitions": dict(sorted(self.table.items()))}


# ------------------------------------------------------------------ Mercado
class MarketModel:
    """Las casas de apuestas como un votante más: su probabilidad sin margen.

    No se entrena: su peso en el ensamble sale de qué tan bien acertó en la
    validación (log-loss), igual que los demás modelos."""
    name = "mercado"
    description = "Cuota de cierre sin margen (DraftKings / ESPN BET vía ESPN); si falta, el Elo"

    def fit(self, X, y, **kw):
        return self

    def predict(self, X, **kw):
        return X["market_p"].to_numpy(float)


# ------------------------------------------------------------------ Árboles
class TreesModel:
    name = "arboles"
    description = "Gradient boosting de árboles (HistGradientBoosting), con la cuota del mercado como feature"

    def fit(self, X, y, **kw):
        from sklearn.ensemble import HistGradientBoostingClassifier
        self.m = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.04, max_leaf_nodes=15,
                                                l2_regularization=1.0, min_samples_leaf=40,
                                                random_state=0).fit(X[FEATURES].to_numpy(float), y)
        return self

    def predict(self, X, **kw):
        return self.m.predict_proba(X[FEATURES].to_numpy(float))[:, 1]


# ------------------------------------------------------------------ Transformer
def torch_available() -> bool:
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


class TransformerModel:
    name = "transformer"
    description = "Encoder Transformer (2 capas, 4 cabezas) sobre los últimos 10 partidos + Elo y cuota"

    def __init__(self, d_model=32, epochs=25, lr=2e-3, seed=0):
        self.d_model, self.epochs, self.lr, self.seed = d_model, epochs, lr, seed

    def _net(self):
        import torch
        from torch import nn

        d = self.d_model

        class Net(nn.Module):
            def __init__(self):
                super().__init__()
                self.inp = nn.Linear(SEQ_DIM, d)
                self.pos = nn.Parameter(torch.zeros(1, SEQ_LEN, d))
                layer = nn.TransformerEncoderLayer(d_model=d, nhead=4, dim_feedforward=2 * d,
                                                   dropout=0.1, batch_first=True)
                self.enc = nn.TransformerEncoder(layer, num_layers=2)
                self.head = nn.Sequential(nn.Linear(3 * d + 2, d), nn.ReLU(), nn.Linear(d, 1))

            def encode(self, s):
                return self.enc(self.inp(s) + self.pos).mean(dim=1)

            def forward(self, sh, sa, elo):
                hh, ha = self.encode(sh), self.encode(sa)
                return self.head(torch.cat([hh, ha, hh - ha, elo], dim=1)).squeeze(1)

        return Net()

    def _tensors(self, X, seqs):
        import torch
        sh, sa = seqs
        ctx = np.column_stack([X["elo_diff"].to_numpy(np.float32) / 100.0,
                               X["market_logit"].to_numpy(np.float32)]).astype(np.float32)
        return torch.tensor(sh), torch.tensor(sa), torch.tensor(ctx)

    def fit(self, X, y, seqs=None, **kw):
        import torch
        torch.manual_seed(self.seed)
        torch.set_num_threads(1)
        self.net = self._net()
        sh, sa, elo = self._tensors(X, seqs)
        yt = torch.tensor(np.asarray(y, dtype=np.float32))
        opt = torch.optim.AdamW(self.net.parameters(), lr=self.lr, weight_decay=1e-3)
        lossf = torch.nn.BCEWithLogitsLoss()
        n, bs = len(yt), 128
        self.net.train()
        for _ in range(self.epochs):
            perm = torch.randperm(n)
            for i in range(0, n, bs):
                idx = perm[i:i + bs]
                opt.zero_grad()
                loss = lossf(self.net(sh[idx], sa[idx], elo[idx]), yt[idx])
                loss.backward()
                opt.step()
        return self

    def predict(self, X, seqs=None, **kw):
        import torch
        self.net.eval()
        sh, sa, elo = self._tensors(X, seqs)
        with torch.no_grad():
            return torch.sigmoid(self.net(sh, sa, elo)).numpy().astype(float)

    def save(self, path):
        import torch
        torch.save(self.net.state_dict(), path)


MODELS = {"bayes": BayesModel, "markov": MarkovModel, "arboles": TreesModel, "transformer": TransformerModel,
          "mercado": MarketModel}


# ------------------------------------------------------------------ Ensamble
def ensemble_weights(val_logloss: dict) -> dict:
    """Peso ∝ exp(-k·(logloss - mejor)): los mejores modelos pesan más."""
    if not val_logloss:
        return {}
    best = min(val_logloss.values())
    raw = {m: math.exp(-25.0 * (ll - best)) for m, ll in val_logloss.items()}
    s = sum(raw.values())
    return {m: round(v / s, 4) for m, v in raw.items()}


def ensemble(probs: dict, weights: dict) -> dict:
    """probs: {modelo: P(local)} para UN partido."""
    used = {m: p for m, p in probs.items() if m in weights and p is not None and not math.isnan(p)}
    if not used:
        return {"p_home": 0.5, "votes_home": 0, "votes_away": 0, "n_models": 0, "disagreement": 0.0}
    wsum = sum(weights[m] for m in used)
    p = sum(weights[m] * used[m] for m in used) / wsum
    votes_home = sum(1 for v in used.values() if v > 0.5)
    return {"p_home": float(p), "votes_home": votes_home, "votes_away": len(used) - votes_home,
            "n_models": len(used), "disagreement": float(max(used.values()) - min(used.values()))}


def save_card(path, card):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(card, f, ensure_ascii=False, indent=1)
    return path


def model_dir():
    d = os.environ.get("LOGIC_MODELS_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "logic", "models"))
    os.makedirs(d, exist_ok=True)
    return os.path.abspath(d)
