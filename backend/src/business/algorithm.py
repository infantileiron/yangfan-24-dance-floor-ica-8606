from .handoff import classify
from .separation import separate


def analyze(rows, parameter):
    pending, pressures, mae, correlation = separate(rows)
    result = [classify(row["sample_id"], left, right, parameter)
              for row, (left, right) in zip(pending, pressures)]
    return {
        "rows": result,
        "summary": f"{len(result)} 条 cue 已按去串扰后的两区压力分派。",
        "metrics": [{"label": f"{side}留出 MAE", "value": round(float(value), 5)}
                    for side, value in zip(("左区", "右区"), mae)] +
                   [{"label": f"{side}对齐绝对相关", "value": round(float(value), 5)}
                    for side, value in zip(("左区", "右区"), correlation)],
        "notes": ["接线变更后需重新采集参考拍。", "压力为去零后估计，微小负值保留以便核对偏置。"],
    }
