from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.constants.workflow import Stage
from src.services.runs import require
from .handoff import project_handoff

router = APIRouter()


@router.get("/domain/sound-cues/{run_id}", summary="音响 cue 通道表")
def get_handoff(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "计算完成后才能生成交接清单。")
        return {"run_id": run.id, **project_handoff(run.result)}
