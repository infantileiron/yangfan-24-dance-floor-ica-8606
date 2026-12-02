from fastapi import APIRouter, Depends

from src.routes.dependencies import analyst, current_account
from src.schemas.requests import EvalImport, EvalSubmit
from src.services import evaluations

router = APIRouter(dependencies=[Depends(current_account)])


@router.get("/evaluations/models")
def list_models():
    return evaluations.list_models()


@router.post("/evaluations/uploads", status_code=201)
def import_upload(body: EvalImport, account=Depends(analyst)):
    return evaluations.register_upload(body.name, body.csv, account.email)


@router.get("/evaluations/uploads")
def list_uploads():
    return evaluations.list_uploads()


@router.get("/evaluations/uploads/{upload_id}")
def upload_details(upload_id: str):
    return evaluations.upload_details(upload_id)


@router.post("/evaluations", status_code=202)
def queue_evaluation(body: EvalSubmit, account=Depends(analyst)):
    return evaluations.submit(body, account.email)


@router.get("/evaluations")
def list_evaluations():
    return evaluations.list_batches()


@router.get("/evaluations/{batch_id}")
def evaluation_details(batch_id: str):
    return evaluations.batch_details(batch_id)
