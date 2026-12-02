from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import Stage
from src.models.base import Base, new_id, utcnow
from src.models.dataset import DatasetRows


class EvalUpload(Base):
    """One uploaded piece of rehearsal pressure data for blind evaluation."""

    __tablename__ = "eval_uploads"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    checksum: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    rows: Mapped[list] = mapped_column(DatasetRows())
    author: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class EvalBatch(Base):
    """A pinned pair of models compared on one batch of blind segments."""

    __tablename__ = "eval_batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    label: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default=Stage.QUEUED.value, index=True)
    models: Mapped[dict] = mapped_column(JSON)
    uploads: Mapped[list] = mapped_column(JSON)
    outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class EvalSegment(Base):
    """One sampling segment's place in a batch; blind rows carry hidden scores."""

    __tablename__ = "eval_segments"
    __table_args__ = (UniqueConstraint("batch_id", "segment_key", name="one_segment_per_batch"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(ForeignKey("eval_batches.id"), index=True)
    segment_key: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(10))
    beats: Mapped[int]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class BlindSegment(Base):
    """Global registry keeping a blind segment single-tenant and single-use."""

    __tablename__ = "blind_segments"
    segment_key: Mapped[str] = mapped_column(String(120), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)
    state: Mapped[str] = mapped_column(String(10), default="locked")
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
