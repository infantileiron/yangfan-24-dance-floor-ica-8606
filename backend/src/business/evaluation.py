"""Blind evaluation of unmixing models: batch assembly, scoring, decision."""
import numpy as np

from src.business.profile import PROFILE
from src.business.separation import REFERENCES, matrix

EVAL = PROFILE["evaluation"]
ROLES = tuple(EVAL["roles"])
TRAIN, BLIND = ROLES
REGIONS = (("left", "左区"), ("right", "右区"))
TOLERANCE = 1e-9


def assemble(uploads):
    """Merge uploaded pieces into a segment plan.

    Beats of one sampling segment must all land on the same side
    (train or blind), even when the segment arrives in several uploads.
    """
    segments = {}
    seen = {}
    for upload in uploads:
        for row in upload.rows:
            segment = segments.setdefault(
                row["segment_id"], {"key": row["segment_id"], "role": row["role"], "rows": []}
            )
            if row["role"] != segment["role"]:
                raise ValueError(f"采样段「{row['segment_id']}」的拍子被分到了训练和盲测两边。")
            key = (row["segment_id"], row["sample_id"])
            if key in seen:
                if seen[key] != row:
                    raise ValueError(f"拍 {row['sample_id']} 在多个上传中内容不一致。")
                continue
            seen[key] = row
            segment["rows"].append(row)
    plan = list(segments.values())
    train_beats = sum(len(segment["rows"]) for segment in plan if segment["role"] == TRAIN)
    blind = [segment for segment in plan if segment["role"] == BLIND]
    if train_beats < EVAL["min_train_beats"]:
        raise ValueError(f"训练拍不足 {EVAL['min_train_beats']} 条，无法拟合解混模型。")
    if not blind:
        raise ValueError("至少需要一个盲测采样段。")
    if len(blind) > EVAL["max_blind_segments"]:
        raise ValueError(f"每批盲测最多 {EVAL['max_blind_segments']} 个采样段。")
    for segment in blind:
        if len(segment["rows"]) < EVAL["min_segment_beats"]:
            raise ValueError(
                f"盲测段「{segment['key']}」只有 {len(segment['rows'])} 拍，"
                f"不足 {EVAL['min_segment_beats']} 拍。"
            )
    return plan


def score_segment(incumbent, candidate, rows):
    """Mean absolute error per region for both models on one blind segment."""
    refs = matrix(rows, REFERENCES)
    scores = {}
    for name, predict in (("incumbent", incumbent), ("candidate", candidate)):
        errors = np.abs(predict(rows) - refs).mean(axis=0)
        scores[name] = {region: round(float(errors[index]), 6) for index, (region, _) in enumerate(REGIONS)}
    return scores


def decide(segment_results):
    """Switch only if no per-segment per-region MAE rises and at least one falls."""
    cells = []
    for key, result in segment_results:
        for region, label in REGIONS:
            inc = result["incumbent"][region]
            cand = result["candidate"][region]
            cells.append({
                "segment": key, "region": region, "region_label": label,
                "incumbent": inc, "candidate": cand, "delta": round(cand - inc, 6),
            })
    regressed = [cell for cell in cells if cell["candidate"] > cell["incumbent"] + TOLERANCE]
    improved = [cell for cell in cells if cell["candidate"] < cell["incumbent"] - TOLERANCE]
    adopt = not regressed and bool(improved)
    if adopt:
        reason = f"候选模型在全部 {len(cells)} 项逐段逐区 MAE 上均未上升，其中 {len(improved)} 项下降，符合换版条件。"
    elif regressed:
        reason = f"候选模型在 {len(regressed)} 项逐段逐区 MAE 上上升，保留在用模型。"
    else:
        reason = "候选模型没有任何一项逐段逐区 MAE 下降，保留在用模型。"
    return {"decision": "adopt" if adopt else "keep", "reason": reason, "cells": cells}
