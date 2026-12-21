# -*- coding: utf-8 -*-
"""Floresta aleatória exportada do scikit-learn para um .npz e aplicada só com numpy.

O treino roda fora do QGIS (scikit-learn). O plugin só precisa de numpy para prever, então
o modelo viaja como um arquivo compacto (`modelo_radar.npz`).
"""
import json

import numpy as np


def pack_sklearn_forest(rf, feature_names, meta=None):
    """RandomForestRegressor ajustado -> dict de matrizes + metadados."""
    feat, thr, left, right, val, offs = [], [], [], [], [], [0]
    for est in rf.estimators_:
        t = est.tree_
        feat.append(t.feature.astype(np.int32))
        thr.append(t.threshold.astype(np.float32))
        left.append(t.children_left.astype(np.int32))
        right.append(t.children_right.astype(np.int32))
        val.append(t.value[:, 0, 0].astype(np.float32))
        offs.append(offs[-1] + t.node_count)
    m = dict(meta or {})
    m["features"] = list(feature_names)
    m["n_trees"] = len(rf.estimators_)
    return {"feat": np.concatenate(feat), "thr": np.concatenate(thr),
            "left": np.concatenate(left), "right": np.concatenate(right),
            "val": np.concatenate(val), "offs": np.asarray(offs, np.int64), "meta": m}


def save_model(path, packed):
    np.savez_compressed(path, feat=packed["feat"], thr=packed["thr"], left=packed["left"],
                        right=packed["right"], val=packed["val"], offs=packed["offs"],
                        meta=np.asarray(json.dumps(packed["meta"], ensure_ascii=False)))


def load_model(path):
    z = np.load(path, allow_pickle=False)
    d = {k: z[k] for k in ("feat", "thr", "left", "right", "val", "offs")}
    d["meta"] = json.loads(str(z["meta"]))
    return d


def predict(model, X):
    """X: (n, n_features) na ordem de meta['features']. Linhas com NaN/inf devolvem NaN."""
    X = np.asarray(X, np.float32)
    n = X.shape[0]
    out = np.full(n, np.nan, np.float32)
    ok = np.isfinite(X).all(axis=1)
    if not ok.any():
        return out
    Xo = X[ok]
    m = Xo.shape[0]
    feat, thr, left, right, val, offs = (model[k] for k in
                                         ("feat", "thr", "left", "right", "val", "offs"))
    acc = np.zeros(m, np.float64)
    nt = len(offs) - 1
    for t in range(nt):
        base = int(offs[t])
        node = np.zeros(m, np.int64)
        while True:
            g = base + node
            f = feat[g]
            act = np.nonzero(f >= 0)[0]
            if act.size == 0:
                break
            ga = g[act]
            go_left = Xo[act, f[act]] <= thr[ga]
            node[act] = np.where(go_left, left[ga], right[ga])
        acc += val[base + node]
    out[ok] = (acc / nt).astype(np.float32)
    return out
