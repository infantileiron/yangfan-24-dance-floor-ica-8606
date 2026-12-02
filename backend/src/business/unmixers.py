"""Registered unmixing models compared in blind evaluations.

Each entry fixes a builder: (params, train_rows) -> predict(rows).
A batch pins both model specs before computation, so builders must be
deterministic for a given spec and train set.
"""
import numpy as np

from src.business.separation import BRIDGES, REFERENCES, fit_unmixer, matrix


def build_fastica(params, train_rows):
    predict, _ = fit_unmixer(train_rows, random_state=params["random_state"], max_iter=params["max_iter"])
    return predict


def build_ridge(params, train_rows):
    if any(row[key] is None for row in train_rows for key in REFERENCES):
        raise ValueError("用于拟合的拍子必须包含左右独立压力垫读数。")
    design = np.column_stack((matrix(train_rows, BRIDGES), np.ones(len(train_rows))))
    refs = matrix(train_rows, REFERENCES)
    system = design.T @ design + params["alpha"] * np.eye(design.shape[1])
    weights = np.linalg.solve(system, design.T @ refs)

    def predict(samples):
        return np.column_stack((matrix(samples, BRIDGES), np.ones(len(samples)))) @ weights

    return predict


MODELS = {
    "fastica-ref": {
        "label": "FastICA 两源分离与参考对齐",
        "params": {
            "random_state": {"label": "随机种子", "kind": "int", "default": 24, "min": 0, "max": 9999},
            "max_iter": {"label": "最大迭代", "kind": "int", "default": 500, "min": 200, "max": 2000},
        },
        "build": build_fastica,
    },
    "ridge-direct": {
        "label": "岭回归直接映射",
        "params": {
            "alpha": {"label": "正则强度", "kind": "number", "default": 0.01, "min": 1e-6, "max": 100.0},
        },
        "build": build_ridge,
    },
}


def catalog():
    return [
        {
            "name": name,
            "label": entry["label"],
            "params": [{"key": key, **field} for key, field in entry["params"].items()],
        }
        for name, entry in MODELS.items()
    ]


def normalize(spec):
    """Fill defaults and validate a pinned model spec; raise ValueError if invalid."""
    name = spec.name
    if name not in MODELS:
        raise ValueError(f"未知解混模型「{name}」，可选：{'、'.join(MODELS)}。")
    given = dict(spec.params)
    params = {}
    for key, field in MODELS[name]["params"].items():
        value = given.pop(key, field["default"])
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"模型参数「{field['label']}」应为数字。")
        if field["kind"] == "int" and not float(value).is_integer():
            raise ValueError(f"模型参数「{field['label']}」应为整数。")
        if not field["min"] <= value <= field["max"]:
            raise ValueError(f"模型参数「{field['label']}」超出允许范围。")
        params[key] = int(value) if field["kind"] == "int" else float(value)
    if given:
        raise ValueError(f"模型「{name}」不支持参数：{'、'.join(sorted(given))}。")
    return {"name": name, "params": params}


def build(spec, train_rows):
    return MODELS[spec["name"]]["build"](spec["params"], train_rows)
