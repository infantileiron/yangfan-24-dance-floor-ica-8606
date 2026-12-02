import logging
from datetime import timedelta

from sqlalchemy import and_, delete, func, or_, select, update

from src.business import unmixers
from src.business.evaluation import BLIND, TRAIN, assemble, decide, score_segment
from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.base import new_id, utcnow
from src.models.evaluation import BlindSegment, EvalBatch, EvalSegment, EvalUpload
from src.services.audit import record

log = logging.getLogger(__name__)
LEASE = timedelta(minutes=10)
MAX_ATTEMPTS = 3


def release_locks(db, batch_id):
    db.execute(delete(BlindSegment).where(BlindSegment.batch_id == batch_id, BlindSegment.state == "locked"))


def claim():
    expired = utcnow() - LEASE
    stale = and_(EvalBatch.status == Stage.RUNNING.value, EvalBatch.started_at < expired)
    available = or_(EvalBatch.status == Stage.QUEUED.value, stale)
    with Session.begin() as db:
        exhausted = db.scalars(select(EvalBatch).where(stale, EvalBatch.attempts >= MAX_ATTEMPTS).with_for_update(skip_locked=True))
        for batch in exhausted:
            batch.status = Stage.FAILED.value
            batch.error = "盲测多次中断。请核对数据后提交新的批次。"
            batch.finished_at = utcnow()
            release_locks(db, batch.id)
            record(db, "worker", "eval_failed", batch.id)
        batch = db.scalar(
            select(EvalBatch).where(available, EvalBatch.attempts < MAX_ATTEMPTS)
            .order_by(EvalBatch.created_at, EvalBatch.id).limit(1).with_for_update(skip_locked=True)
        )
        if batch is None:
            return None
        batch.status = Stage.RUNNING.value
        batch.lease = new_id()
        batch.started_at = utcnow()
        batch.attempts += 1
        return batch.id, batch.lease


def load_plan(db, batch):
    uploads = [db.get(EvalUpload, upload_id) for upload_id in batch.uploads]
    plan = assemble(uploads)
    train_rows = [row for segment in plan if segment["role"] == TRAIN for row in segment["rows"]]
    blind_rows = {segment["key"]: segment["rows"] for segment in plan if segment["role"] == BLIND}
    return train_rows, blind_rows


def heartbeat(db, batch_id, lease):
    return db.execute(
        update(EvalBatch)
        .where(EvalBatch.id == batch_id, EvalBatch.lease == lease, EvalBatch.status == Stage.RUNNING.value)
        .values(started_at=utcnow())
    ).rowcount


def complete_segment(batch_id, lease, segment_key, result):
    with Session.begin() as db:
        if not heartbeat(db, batch_id, lease):
            return False
        db.execute(
            update(EvalSegment)
            .where(
                EvalSegment.batch_id == batch_id,
                EvalSegment.segment_key == segment_key,
                EvalSegment.status == "pending",
            )
            .values(status="done", result=result)
        )
        return True


def finalize(batch_id, lease):
    with Session.begin() as db:
        if not heartbeat(db, batch_id, lease):
            return
        remaining = db.scalar(
            select(func.count()).select_from(EvalSegment).where(
                EvalSegment.batch_id == batch_id,
                EvalSegment.role == BLIND,
                EvalSegment.status == "pending",
            )
        )
        if remaining:
            return
        segments = db.scalars(
            select(EvalSegment).where(
                EvalSegment.batch_id == batch_id, EvalSegment.role == BLIND
            ).order_by(EvalSegment.segment_key)
        ).all()
        batch = db.get(EvalBatch, batch_id)
        batch.outcome = decide([(segment.segment_key, segment.result) for segment in segments])
        batch.status = Stage.SUCCEEDED.value
        batch.finished_at = utcnow()
        db.execute(
            update(BlindSegment)
            .where(BlindSegment.batch_id == batch_id, BlindSegment.state == "locked")
            .values(state="revealed", updated_at=utcnow())
        )
        record(db, "worker", "eval_revealed", batch_id)


def fail(batch_id, lease, error):
    with Session.begin() as db:
        change = db.execute(
            update(EvalBatch)
            .where(EvalBatch.id == batch_id, EvalBatch.lease == lease, EvalBatch.status == Stage.RUNNING.value)
            .values(status=Stage.FAILED.value, error=error, finished_at=utcnow())
        )
        if change.rowcount:
            release_locks(db, batch_id)
            record(db, "worker", "eval_failed", batch_id)


def execute(job):
    batch_id, lease = job
    try:
        with Session() as db:
            batch = db.get(EvalBatch, batch_id)
            models = batch.models
            train_rows, blind_rows = load_plan(db, batch)
            pending = db.scalars(
                select(EvalSegment.segment_key).where(
                    EvalSegment.batch_id == batch_id,
                    EvalSegment.role == BLIND,
                    EvalSegment.status == "pending",
                ).order_by(EvalSegment.segment_key)
            ).all()
        incumbent = unmixers.build(models["incumbent"], train_rows)
        candidate = unmixers.build(models["candidate"], train_rows)
        for segment_key in pending:
            result = score_segment(incumbent, candidate, blind_rows[segment_key])
            if not complete_segment(batch_id, lease, segment_key, result):
                return
        finalize(batch_id, lease)
    except ValueError as exc:
        fail(batch_id, lease, str(exc))
    except Exception:
        log.exception("Eval batch %s failed", batch_id)
        fail(batch_id, lease, "盲测计算失败。请检查数据后重新提交。")
