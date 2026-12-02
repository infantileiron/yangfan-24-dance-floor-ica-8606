from random import Random

from src.utils.csv_data import render_csv

KEYS = ["segment_id", "sample_id", "role", "bridge_1", "bridge_2", "bridge_3", "bridge_4", "left_ref", "right_ref"]
MIXING = ((1.2, 0.55), (0.7, 1.35), (-0.65, 0.5), (0.3, -0.75))


def beat(rng, segment, sample, role, left=None, right=None, flat=False):
    if left is None:
        left = rng.choice((-1, 1)) * min(7, rng.expovariate(0.65))
    if right is None:
        right = rng.choice((-1, 1)) * min(7, rng.expovariate(0.85))
    row = {"segment_id": segment, "sample_id": sample, "role": role, "left_ref": left, "right_ref": right}
    for channel, (a, b) in enumerate(MIXING, 1):
        row[f"bridge_{channel}"] = 1.0 if flat else round(a * left + b * right + rng.gauss(0, 0.025), 4)
    return row


def make_rows(seed, prefix, train_segments=("TR",), blind_segments=("BL1", "BL2", "BL3"),
              train_beats=240, blind_beats=8, flat=False):
    """Segment ids are namespaced by prefix so tests never share blind segments."""
    rng = Random(seed)
    rows = []
    for segment in train_segments:
        segment_id = f"{prefix}-{segment}"
        for index in range(train_beats):
            rows.append(beat(rng, segment_id, f"{segment_id}-{index + 1:03d}", "训练", flat=flat))
    for segment in blind_segments:
        segment_id = f"{prefix}-{segment}"
        for index in range(blind_beats):
            rows.append(beat(rng, segment_id, f"{segment_id}-{index + 1:03d}", "盲测", flat=flat))
    return rows


def upload(client, headers, name, rows):
    response = client.post(
        "/api/evaluations/uploads",
        json={"name": name, "csv": render_csv(rows, KEYS)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def submit(client, headers, label, upload_ids, incumbent=None, candidate=None):
    body = {
        "label": label,
        "upload_ids": upload_ids,
        "incumbent": incumbent or {"name": "fastica-ref", "params": {}},
        "candidate": candidate or {"name": "ridge-direct", "params": {}},
    }
    return client.post("/api/evaluations", json=body, headers=headers)


def run_next_batch():
    from src.services import eval_executor

    job = eval_executor.claim()
    assert job, "expected a queued evaluation batch"
    eval_executor.execute(job)
    return job[0]
