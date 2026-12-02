"""Blind evaluation workflow: segment integrity, blinding, decision, resume, exclusion."""
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from src.business.evaluation import assemble, decide
from src.config.settings import Session
from src.models.evaluation import EvalBatch, EvalSegment
from src.services import eval_executor
from src.utils.csv_data import render_csv

from .helpers import KEYS, make_rows, run_next_batch, submit, upload


def tag():
    return uuid4().hex[:8]


def test_upload_rejects_segment_split_across_roles(client, analyst):
    prefix = tag()
    rows = make_rows(1, prefix, blind_segments=())
    rows[0]["role"] = "盲测"  # same segment now appears on both sides
    response = client.post(
        "/api/evaluations/uploads",
        json={"name": f"split-{prefix}", "csv": render_csv(rows, KEYS)},
        headers=analyst,
    )
    assert response.status_code == 422
    assert "两边" in response.json()["detail"]


def test_upload_dedupes_identical_content(client, analyst):
    prefix = tag()
    rows = make_rows(2, prefix)
    first = upload(client, analyst, f"dup-{prefix}", rows)
    second = upload(client, analyst, f"dup-{prefix}", rows)
    assert first["created"] is True
    assert second["created"] is False
    assert first["id"] == second["id"]


def test_upload_details_hide_blind_pad_readings(client, analyst):
    prefix = tag()
    rows = make_rows(3, prefix)
    saved = upload(client, analyst, f"hide-{prefix}", rows)
    response = client.get(f"/api/evaluations/uploads/{saved['id']}", headers=analyst)
    assert response.status_code == 200
    assert "left_ref" not in response.text
    assert "right_ref" not in response.text
    segments = {item["segment_id"]: item for item in response.json()["segments"]}
    assert segments[f"{prefix}-BL1"]["role"] == "盲测"
    assert segments[f"{prefix}-BL1"]["beats"] == 8


def test_segment_split_across_uploads_rejected(client, analyst):
    prefix = tag()
    train = make_rows(4, prefix, blind_segments=())
    blind = make_rows(5, prefix, train_segments=(), blind_segments=("TR",))
    first = upload(client, analyst, f"a-{prefix}", train)
    second = upload(client, analyst, f"b-{prefix}", blind)
    response = submit(client, analyst, f"split-{prefix}", [first["id"], second["id"]])
    assert response.status_code == 422
    assert "两边" in response.json()["detail"]


def test_batch_lifecycle_blinding_and_reveal(client, analyst):
    prefix = tag()
    # One blind segment arrives in two separate uploads; beats must merge.
    blind_a = make_rows(6, prefix, train_segments=(), blind_segments=("BL1",), blind_beats=4)
    blind_b = make_rows(7, prefix, train_segments=(), blind_segments=("BL1",), blind_beats=4)
    for row in blind_b:  # distinct sample ids, same segment
        row["sample_id"] = row["sample_id"].replace("BL1", "BL1x")
    train = make_rows(8, prefix, blind_segments=())
    rest = make_rows(9, prefix, train_segments=(), blind_segments=("BL2", "BL3"))
    uploads = [upload(client, analyst, f"{kind}-{prefix}", rows)["id"]
               for kind, rows in (("t", train), ("a", blind_a), ("b", blind_b), ("r", rest))]

    created = submit(client, analyst, f"life-{prefix}", uploads)
    assert created.status_code == 202, created.text
    batch = created.json()
    assert batch["status"] == "queued"
    assert batch["revealed"] is False
    assert batch["decision"] is None
    assert batch["models"]["incumbent"]["name"] == "fastica-ref"
    assert batch["models"]["candidate"]["params"]["alpha"] == 0.01

    models = client.get("/api/evaluations/models", headers=analyst)
    assert {entry["name"] for entry in models.json()} == {"fastica-ref", "ridge-direct"}
    listing = client.get("/api/evaluations", headers=analyst)
    assert any(item["id"] == batch["id"] and item["progress"] == {"done": 1, "total": 4}
               for item in listing.json())

    # While queued/running: progress visible, scores and outcome hidden.
    pending = client.get(f"/api/evaluations/{batch['id']}", headers=analyst)
    assert pending.status_code == 200
    detail = pending.json()
    assert detail["outcome"] is None
    assert all("result" not in segment for segment in detail["segments"])
    merged = {s["segment_key"]: s for s in detail["segments"]}
    assert merged[f"{prefix}-BL1"]["beats"] == 8  # two pieces merged into one segment
    assert detail["progress"] == {"done": 1, "total": 4}  # train segment pre-done

    assert run_next_batch() == batch["id"]

    revealed = client.get(f"/api/evaluations/{batch['id']}", headers=analyst)
    detail = revealed.json()
    assert detail["status"] == "succeeded"
    assert detail["revealed"] is True
    assert detail["progress"] == {"done": 4, "total": 4}
    outcome = detail["outcome"]
    assert outcome["decision"] in ("adopt", "keep")
    assert len(outcome["cells"]) == 6  # 3 blind segments x 2 regions
    regressed = [c for c in outcome["cells"] if c["delta"] > 0]
    improved = [c for c in outcome["cells"] if c["delta"] < 0]
    assert outcome["decision"] == ("adopt" if improved and not regressed else "keep")
    for segment in detail["segments"]:
        if segment["role"] == "盲测":
            assert set(segment["result"]) == {"incumbent", "candidate"}
            assert set(segment["result"]["incumbent"]) == {"left", "right"}


def test_identical_model_specs_rejected(client, analyst):
    prefix = tag()
    saved = upload(client, analyst, f"same-{prefix}", make_rows(10, prefix))
    response = submit(
        client, analyst, f"same-{prefix}", [saved["id"]],
        incumbent={"name": "ridge-direct", "params": {"alpha": 0.5}},
        candidate={"name": "ridge-direct", "params": {"alpha": 0.5}},
    )
    assert response.status_code == 422
    assert "相同" in response.json()["detail"]


def test_unknown_model_and_bad_params_rejected(client, analyst):
    prefix = tag()
    saved = upload(client, analyst, f"bad-{prefix}", make_rows(11, prefix))
    response = submit(client, analyst, f"x-{prefix}", [saved["id"]], incumbent={"name": "nope", "params": {}})
    assert response.status_code == 422
    response = submit(
        client, analyst, f"y-{prefix}", [saved["id"]],
        candidate={"name": "ridge-direct", "params": {"alpha": 0}},
    )
    assert response.status_code == 422


def test_minimum_requirements(client, analyst):
    prefix = tag()
    thin = upload(client, analyst, f"thin-{prefix}",
                  make_rows(12, prefix, blind_segments=("TINY",), blind_beats=3))
    response = submit(client, analyst, f"thin-{prefix}", [thin["id"]])
    assert response.status_code == 422
    assert "不足" in response.json()["detail"]

    little = upload(client, analyst, f"little-{prefix}",
                    make_rows(13, prefix, blind_segments=(), train_beats=20)
                    + make_rows(14, prefix, train_segments=(), blind_segments=("B1",)))
    response = submit(client, analyst, f"little-{prefix}", [little["id"]])
    assert response.status_code == 422
    assert "训练拍不足" in response.json()["detail"]


def test_concurrent_batches_cannot_share_segment(client, analyst):
    prefix = tag()
    shared = upload(client, analyst, f"shared-{prefix}",
                    make_rows(15, prefix, train_segments=(), blind_segments=("S",)))
    train_one = upload(client, analyst, f"t1-{prefix}", make_rows(16, prefix, blind_segments=()))
    train_two = upload(client, analyst, f"t2-{prefix}", make_rows(17, prefix, blind_segments=()))

    first = submit(client, analyst, f"one-{prefix}", [train_one["id"], shared["id"]])
    assert first.status_code == 202, first.text
    second = submit(client, analyst, f"two-{prefix}", [train_two["id"], shared["id"]])
    assert second.status_code == 409
    assert "占用" in second.json()["detail"]

    run_next_batch()
    third = submit(client, analyst, f"three-{prefix}", [train_two["id"], shared["id"]])
    assert third.status_code == 409
    assert "已揭晓" in third.json()["detail"]


def test_failed_batch_releases_segments(client, analyst):
    prefix = tag()
    blind = upload(client, analyst, f"blind-{prefix}",
                   make_rows(18, prefix, train_segments=(), blind_segments=("F",)))
    broken = upload(client, analyst, f"broken-{prefix}", make_rows(19, prefix, blind_segments=(), flat=True))
    batch = submit(client, analyst, f"fail-{prefix}", [broken["id"], blind["id"]])
    assert batch.status_code == 202, batch.text

    assert run_next_batch() == batch.json()["id"]
    detail = client.get(f"/api/evaluations/{batch.json()['id']}", headers=analyst).json()
    assert detail["status"] == "failed"
    assert detail["revealed"] is False

    good = upload(client, analyst, f"good-{prefix}", make_rows(20, prefix, blind_segments=()))
    retry = submit(client, analyst, f"retry-{prefix}", [good["id"], blind["id"]])
    assert retry.status_code == 202, retry.text
    run_next_batch()
    detail = client.get(f"/api/evaluations/{retry.json()['id']}", headers=analyst).json()
    assert detail["status"] == "succeeded"


def test_resume_skips_completed_segments(client, analyst):
    prefix = tag()
    saved = upload(client, analyst, f"resume-{prefix}", make_rows(21, prefix))
    batch = submit(client, analyst, f"resume-{prefix}", [saved["id"]])
    assert batch.status_code == 202, batch.text
    batch_id = batch.json()["id"]

    job = eval_executor.claim()
    assert job and job[0] == batch_id
    _, lease = job
    with Session() as db:
        finished = db.scalars(
            select(EvalSegment.segment_key).where(
                EvalSegment.batch_id == batch_id, EvalSegment.role == "盲测"
            ).order_by(EvalSegment.segment_key)
        ).all()
    sentinel = {"incumbent": {"left": -1.0, "right": -1.0}, "candidate": {"left": -2.0, "right": -2.0}}
    assert eval_executor.complete_segment(batch_id, lease, finished[0], sentinel) is True

    eval_executor.execute(job)  # resumes the same batch after "interruption"

    with Session() as db:
        segments = db.scalars(
            select(EvalSegment).where(EvalSegment.batch_id == batch_id, EvalSegment.role == "盲测")
        ).all()
        by_key = {segment.segment_key: segment for segment in segments}
        assert by_key[finished[0]].result == sentinel  # not recomputed
        assert all(segment.status == "done" for segment in segments)
        assert by_key[finished[1]].result["incumbent"]["left"] >= 0
        batch = db.get(EvalBatch, batch_id)
        assert batch.status == "succeeded"
        assert len(batch.outcome["cells"]) == 6


def test_stale_lease_reclaimed_and_old_lease_blocked(client, analyst):
    from datetime import timedelta

    from src.models.base import utcnow

    prefix = tag()
    saved = upload(client, analyst, f"lease-{prefix}", make_rows(22, prefix))
    batch = submit(client, analyst, f"lease-{prefix}", [saved["id"]])
    batch_id = batch.json()["id"]

    first = eval_executor.claim()
    assert first and first[0] == batch_id
    assert eval_executor.claim() is None  # still leased, not stale

    with Session.begin() as db:
        db.get(EvalBatch, batch_id).started_at = utcnow() - timedelta(minutes=11)
    second = eval_executor.claim()
    assert second and second[0] == batch_id and second[1] != first[1]

    stale_write = eval_executor.complete_segment(
        batch_id, first[1], f"{prefix}-BL1",
        {"incumbent": {"left": 9.0, "right": 9.0}, "candidate": {"left": 9.0, "right": 9.0}},
    )
    assert stale_write is False  # interrupted worker cannot overwrite the resumed batch

    eval_executor.execute(second)
    with Session() as db:
        batch = db.get(EvalBatch, batch_id)
        assert batch.status == "succeeded"
        assert batch.attempts == 2


def test_decision_rule():
    def segment(key, inc_left, inc_right, cand_left, cand_right):
        return (key, {
            "incumbent": {"left": inc_left, "right": inc_right},
            "candidate": {"left": cand_left, "right": cand_right},
        })

    assert decide([segment("A", 1.0, 1.0, 1.0, 1.0)])["decision"] == "keep"  # nothing improved
    assert decide([segment("A", 1.0, 1.0, 0.5, 1.0)])["decision"] == "adopt"  # one cell down
    assert decide([segment("A", 1.0, 1.0, 0.5, 1.5)])["decision"] == "keep"  # one cell up
    outcome = decide([segment("A", 1.0, 1.0, 0.5, 1.0), segment("B", 2.0, 2.0, 2.0, 1.0)])
    assert outcome["decision"] == "adopt"
    assert [cell["delta"] for cell in outcome["cells"]] == [-0.5, 0.0, 0.0, -1.0]


def test_assemble_merges_pieces_and_detects_conflicts():
    prefix = tag()
    rng_rows = make_rows(23, prefix, train_segments=("S1",), blind_segments=("S2",), train_beats=40)
    half = len(rng_rows) // 2
    plan = assemble([SimpleNamespace(rows=rng_rows[:half]), SimpleNamespace(rows=rng_rows[half:])])
    assert {segment["key"] for segment in plan} == {f"{prefix}-S1", f"{prefix}-S2"}

    changed = [dict(row) for row in rng_rows]
    changed[0]["left_ref"] += 0.5
    try:
        assemble([SimpleNamespace(rows=rng_rows), SimpleNamespace(rows=changed)])
    except ValueError as exc:
        assert "不一致" in str(exc)
    else:
        raise AssertionError("conflicting beat content must be rejected")
