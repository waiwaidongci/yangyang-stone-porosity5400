from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from src.enums import Role
from src.principal import current_user, require
from src.schemas.reviews import ReviewInput, ReviewItem
from src.services import exports, reviews, triage


router = APIRouter(prefix="/runs/{run_id}", tags=["Review and handoff"])


@router.get("/review", response_model=ReviewItem)
def read_review(run_id: UUID, _user=Depends(current_user)):
    return reviews.read(run_id)


@router.put("/review", response_model=ReviewItem)
def submit_review(run_id: UUID, data: ReviewInput, user=Depends(require(Role.REVIEWER))):
    return reviews.decide(run_id, user["id"], data)


@router.get("/triage")
def list_triage(
    run_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return triage.candidates(run_id, limit, offset)


@router.get("/release")
def release(run_id: UUID, _user=Depends(current_user)):
    return exports.publication(run_id)


@router.get("/release.csv", response_class=Response)
def download(run_id: UUID, _user=Depends(current_user)):
    release = exports.publication(run_id)
    return Response(
        exports.render_csv(release), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{release["resource"]}-{run_id}.csv"'},
    )


@router.get("/release/work-plan")
def workflow_view(
    run_id: UUID,
    mode: Literal["all", "review", "routine"] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    fields: Annotated[str | None, Query(max_length=280)] = None,
    _user=Depends(current_user),
):
    """Select a page from the approved business handoff."""
    return exports.workflow_view(run_id, mode, limit, offset, fields)
