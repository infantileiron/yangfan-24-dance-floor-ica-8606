from datetime import datetime, timezone


def utc(value: datetime | None):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def dataset_view(dataset, include_rows=False):
    item = {
        "id": dataset.id, "name": dataset.name, "count": len(dataset.rows),
        "checksum": dataset.checksum, "author": dataset.author, "created_at": utc(dataset.created_at),
    }
    if include_rows:
        item["rows"] = dataset.rows
    return item


def run_view(run, include_result=False):
    item = {
        "id": run.id, "dataset_id": run.dataset_id, "label": run.label, "parameter": run.parameter,
        "status": run.status, "error": run.error, "actor": run.actor,
        "created_at": utc(run.created_at), "started_at": utc(run.started_at),
        "finished_at": utc(run.finished_at),
    }
    if include_result:
        item["result"] = run.result
    return item


def review_view(review):
    return {
        "id": review.id, "run_id": review.run_id, "decision": review.decision,
        "samples": review.samples, "note": review.note, "reviewer": review.reviewer,
        "created_at": utc(review.created_at),
    }


def audit_view(event):
    return {"actor": event.actor, "action": event.action, "subject": event.subject, "created_at": utc(event.created_at)}


def eval_upload_view(upload, segments=None):
    item = {
        "id": upload.id, "name": upload.name, "count": len(upload.rows),
        "checksum": upload.checksum, "author": upload.author, "created_at": utc(upload.created_at),
    }
    if segments is not None:
        item["segments"] = segments
    return item


def eval_batch_view(batch, done, total):
    revealed = batch.status == "succeeded"
    return {
        "id": batch.id, "label": batch.label, "status": batch.status, "error": batch.error,
        "models": batch.models, "actor": batch.actor, "revealed": revealed,
        "progress": {"done": done, "total": total},
        "decision": batch.outcome["decision"] if revealed and batch.outcome else None,
        "created_at": utc(batch.created_at), "started_at": utc(batch.started_at),
        "finished_at": utc(batch.finished_at),
    }


def eval_segment_view(segment, revealed):
    item = {
        "segment_key": segment.segment_key, "role": segment.role,
        "beats": segment.beats, "status": segment.status,
    }
    if revealed:
        item["result"] = segment.result
    return item
