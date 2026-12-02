import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.business import unmixers
from src.business.evaluation import BLIND, EVAL, TRAIN, assemble
from src.config.settings import Session, redis
from src.models.evaluation import BlindSegment, EvalBatch, EvalSegment, EvalUpload
from src.schemas.resources import eval_batch_view, eval_segment_view, eval_upload_view
from src.services.audit import record
from src.services.runs import WAKE_KEY
from src.utils.csv_data import digest, parse_csv

logger = logging.getLogger(__name__)


def wake(batch_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, batch_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", batch_id)


def require_batch(db, batch_id):
    batch = db.get(EvalBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "盲测批次不存在。")
    return batch


def register_upload(name, contents, author):
    columns = EVAL["columns"]
    try:
        rows = parse_csv(contents, columns)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    roles = {}
    for row in rows:
        previous = roles.setdefault(row["segment_id"], row["role"])
        if previous != row["role"]:
            raise HTTPException(422, f"采样段「{row['segment_id']}」的拍子被分到了训练和盲测两边。")
    checksum = digest(rows)
    with Session.begin() as db:
        existing = db.scalar(select(EvalUpload).where(EvalUpload.checksum == checksum))
        if existing is not None:
            return {**eval_upload_view(existing), "created": False}
        upload = EvalUpload(name=name, checksum=checksum, rows=rows, author=author)
        try:
            with db.begin_nested():
                db.add(upload)
                db.flush()
        except IntegrityError:
            existing = db.scalar(select(EvalUpload).where(EvalUpload.checksum == checksum).with_for_update())
            if existing is None:
                raise
            return {**eval_upload_view(existing), "created": False}
        record(db, author, "eval_uploaded", upload.id)
        return {**eval_upload_view(upload), "created": True}


def list_uploads():
    with Session() as db:
        uploads = db.scalars(select(EvalUpload).order_by(EvalUpload.created_at.desc(), EvalUpload.id.desc()))
        return [eval_upload_view(upload) for upload in uploads]


def upload_details(upload_id):
    with Session() as db:
        upload = db.get(EvalUpload, upload_id)
        if upload is None:
            raise HTTPException(404, "盲测数据版本不存在。")
        segments = {}
        for row in upload.rows:
            segment = segments.setdefault(row["segment_id"], {"segment_id": row["segment_id"], "role": row["role"], "beats": 0})
            segment["beats"] += 1
        return eval_upload_view(upload, segments=sorted(segments.values(), key=lambda item: item["segment_id"]))


def list_models():
    return unmixers.catalog()


def normalize_specs(body):
    try:
        incumbent = unmixers.normalize(body.incumbent)
        candidate = unmixers.normalize(body.candidate)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if incumbent == candidate:
        raise HTTPException(422, "在用与候选模型相同，无需盲测。")
    return {"incumbent": incumbent, "candidate": candidate}


def submit(body, actor):
    models = normalize_specs(body)
    with Session.begin() as db:
        uploads = []
        for upload_id in dict.fromkeys(body.upload_ids):
            upload = db.get(EvalUpload, upload_id)
            if upload is None:
                raise HTTPException(404, "盲测数据版本不存在。")
            uploads.append(upload)
        try:
            plan = assemble(uploads)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        blind_keys = [segment["key"] for segment in plan if segment["role"] == BLIND]
        taken = db.scalars(select(BlindSegment).where(BlindSegment.segment_key.in_(blind_keys))).all()
        if taken:
            revealed = sorted(row.segment_key for row in taken if row.state == "revealed")
            locked = sorted(row.segment_key for row in taken if row.state != "revealed")
            parts = []
            if revealed:
                parts.append(f"已揭晓：{'、'.join(revealed)}")
            if locked:
                parts.append(f"正被其他盲测占用：{'、'.join(locked)}")
            raise HTTPException(409, f"采样段不可用于选模型（{'；'.join(parts)}）。")
        batch = EvalBatch(label=body.label, actor=actor, models=models, uploads=[upload.id for upload in uploads])
        db.add(batch)
        db.flush()
        for segment in plan:
            db.add(EvalSegment(
                batch_id=batch.id, segment_key=segment["key"], role=segment["role"],
                beats=len(segment["rows"]), status="done" if segment["role"] == TRAIN else "pending",
            ))
        for key in blind_keys:
            db.add(BlindSegment(segment_key=key, batch_id=batch.id, state="locked"))
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "部分采样段正被其他盲测占用，请稍后重试。") from exc
        record(db, actor, "eval_queued", batch.id)
        response = eval_batch_view(batch, done=sum(1 for s in plan if s["role"] == TRAIN), total=len(plan))
    wake(batch.id)
    return response


def progress_map(db):
    rows = db.execute(
        select(
            EvalSegment.batch_id,
            func.count(),
            func.sum(EvalSegment.status == "done"),
        ).group_by(EvalSegment.batch_id)
    ).all()
    return {batch_id: (int(done or 0), total) for batch_id, total, done in rows}


def list_batches():
    with Session() as db:
        batches = db.scalars(select(EvalBatch).order_by(EvalBatch.created_at.desc(), EvalBatch.id.desc())).all()
        progress = progress_map(db)
        return [eval_batch_view(batch, *progress.get(batch.id, (0, 0))) for batch in batches]


def batch_details(batch_id):
    with Session() as db:
        batch = require_batch(db, batch_id)
        segments = db.scalars(
            select(EvalSegment).where(EvalSegment.batch_id == batch.id).order_by(EvalSegment.segment_key)
        ).all()
        revealed = batch.status == "succeeded"
        done = sum(1 for segment in segments if segment.status == "done")
        return {
            **eval_batch_view(batch, done, len(segments)),
            "segments": [eval_segment_view(segment, revealed) for segment in segments],
            "outcome": batch.outcome if revealed else None,
        }
