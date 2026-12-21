from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import CurrentUser, get_current_user, get_optional_current_user
from app.api.v1.pagination import Pagination, get_pagination
from app.db.session import get_db
from app.models.enums import USERTYPE
from app.models.specialist import Specialist
from app.schemas.forum import (
    ForumAnswerCreate,
    ForumAnswerResponse,
    ForumQuestionCreate,
    ForumQuestionListResponse,
    ForumQuestionResponse,
)
from app.services.forum import ForumService

router = APIRouter()

# ==========================================
# PUBLIC ENDPOINTS
# ==========================================


@router.get("/questions", response_model=ForumQuestionListResponse)
def list_questions(
    category: Optional[str] = None,
    pagination: Pagination = Depends(get_pagination),
    db: Session = Depends(get_db),
    optional_user: Optional[CurrentUser] = Depends(get_optional_current_user),
):
    """List all questions (Public)."""
    questions, total = ForumService.list_questions(
        db,
        category=category,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return {
        "questions": ForumService.format_questions_response(
            db, questions, requester_id=optional_user.id if optional_user else None
        ),
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
    }


@router.get("/questions/{id}", response_model=ForumQuestionResponse)
def get_question(
    id: UUID,
    db: Session = Depends(get_db),
    optional_user: Optional[CurrentUser] = Depends(get_optional_current_user),
):
    """Get question details (Public)."""
    question = ForumService.get_question(db, id)
    if not question:
        raise HTTPException(status_code=404, detail="Question not found")
    return ForumService.format_question_response(
        db, question, requester_id=optional_user.id if optional_user else None
    )


# ==========================================
# PROTECTED ENDPOINTS (Questions)
# ==========================================


@router.post("/questions", response_model=ForumQuestionResponse, status_code=status.HTTP_201_CREATED)
def create_question(
    question_in: ForumQuestionCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Create a new question. Requires auth."""
    question = ForumService.create_question(
        db,
        user_id=current_user.id,
        user_type=current_user.role,
        data=question_in,
    )
    return ForumService.format_question_response(db, question, requester_id=current_user.id)


@router.delete("/questions/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Delete a question. Only owner or admin."""
    question = ForumService.get_question(db, id)
    if not question:
        raise HTTPException(status_code=404, detail="Question not found")
    if current_user.role != USERTYPE.ADMIN and question.user_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Not enough permissions to delete this question",
        )
    ForumService.delete_question(db, db_obj=question)
    return None


# ==========================================
# PROTECTED ENDPOINTS (Answers)
# ==========================================


@router.post(
    "/questions/{id}/answers",
    response_model=ForumAnswerResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_answer(
    id: UUID,
    answer_in: ForumAnswerCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Create an answer. Only approved, verified, active specialists."""
    if current_user.role != USERTYPE.SPECIALIST:
        raise HTTPException(status_code=403, detail="Only specialists can answer questions")

    specialist = (
        db.query(Specialist)
        .filter(Specialist.id == current_user.id, *Specialist.publicly_available_criteria())
        .first()
    )
    if not specialist:
        raise HTTPException(status_code=403, detail="Only approved specialists can answer questions")

    return ForumService.create_answer(
        db,
        specialist_id=current_user.id,
        question_id=id,
        data=answer_in,
    )


@router.delete("/answers/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_answer(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Delete an answer. Only owner or admin."""
    answer = ForumService.get_answer(db, id)
    if not answer:
        raise HTTPException(status_code=404, detail="Answer not found")
    if current_user.role != USERTYPE.ADMIN and answer.specialist_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Not enough permissions to delete this answer",
        )
    ForumService.delete_answer(db, db_obj=answer)
    return None
