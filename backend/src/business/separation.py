from itertools import permutations
import warnings

import numpy as np
from sklearn.decomposition import FastICA
from sklearn.exceptions import ConvergenceWarning

BRIDGES = tuple(f"bridge_{n}" for n in range(1, 5))
REFERENCES = ("left_ref", "right_ref")


def matrix(rows, keys):
    return np.asarray([[row[key] for key in keys] for row in rows], dtype=float)


def fit_unmixer(fit_rows, random_state=24, max_iter=500):
    """Fit two-component FastICA on reference beats and align to the pads.

    Returns (predict, aligned): predict(rows) estimates (left, right) pressure,
    aligned holds the absolute alignment correlation per region.
    """
    if any(row[key] is None for row in fit_rows for key in REFERENCES):
        raise ValueError("用于拟合的拍子必须包含左右独立压力垫读数。")
    x_fit = matrix(fit_rows, BRIDGES)
    refs = matrix(fit_rows, REFERENCES)
    if np.linalg.matrix_rank(x_fit - x_fit.mean(axis=0)) < 2 or (refs.std(axis=0) < 1e-6).any():
        raise ValueError("读数秩不足或参考垫缺少幅度变化。请重新采集两路独立脚步。")
    model = FastICA(n_components=2, whiten="unit-variance", random_state=random_state, max_iter=max_iter, tol=1e-4)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            sources = model.fit_transform(x_fit)
        except ConvergenceWarning as exc:
            raise ValueError("解混未收敛，请检查参考拍是否包含足够的单区变化。") from exc
    corr = np.corrcoef(sources.T, refs.T)[:2, 2:]
    order = max(permutations(range(2)), key=lambda idx: sum(abs(corr[i, j]) for j, i in enumerate(idx)))
    pairs = np.array([corr[i, j] for j, i in enumerate(order)])
    if (np.abs(pairs) < 0.65).any():
        raise ValueError("解混源与独立压力垫无法可靠对齐。")
    gains = np.array([np.linalg.lstsq(
        np.column_stack((sources[:, idx], np.ones(len(sources)))), refs[:, channel], rcond=None
    )[0] for channel, idx in enumerate(order)])

    def predict(samples):
        components = model.transform(matrix(samples, BRIDGES))[:, order]
        return components * gains[:, 0] + gains[:, 1]

    return predict, np.abs(pairs)


def separate(rows):
    fit = [row for row in rows if row["split"] == "参考"]
    holdout = [row for row in rows if row["split"] == "留出"]
    pending = [row for row in rows if row["split"] == "待处理"]
    if len(fit) < 40 or len(holdout) < 12 or not pending:
        raise ValueError("至少需要 40 个参考拍、12 个留出拍及一个待处理拍。")
    if any(row[key] is None for row in fit + holdout for key in REFERENCES):
        raise ValueError("参考拍和留出拍必须包含左右独立压力垫读数。")
    predict, aligned = fit_unmixer(fit)
    mae = np.abs(predict(holdout) - matrix(holdout, REFERENCES)).mean(axis=0)
    return pending, predict(pending), mae, aligned
