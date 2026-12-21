from sqlalchemy.orm import Session
from uuid import UUID
from typing import List, Optional, Tuple
from fastapi import HTTPException, status

from app.models.forum import ForumQuestion, ForumAnswer
from app.models.specialist import Specialist
from app.models.patient import Patient
from app.models.enums import USERTYPE, AccountStatusEnum, ForumCategoryEnum
from app.schemas.forum import (
    ForumQuestionCreate, ForumQuestionResponse, 
    ForumAnswerCreate, ForumAnswerResponse
)

class ForumService:
    """Service class holding business logic for the Forum."""

    # ==========================================
    # QUESTION LOGIC
    # ==========================================

    @staticmethod
    def create_question(db: Session, user_id: UUID, user_type: USERTYPE, data: ForumQuestionCreate) -> ForumQuestion:
        """Creates a new forum question."""
        db_obj = ForumQuestion(
            user_id=user_id,
            user_type=user_type,
            title=data.title,
            content=data.content,
            category=data.category,
            is_anonymous=data.is_anonymous
        )
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    @staticmethod
    def list_questions(
        db: Session, 
        category: Optional[ForumCategoryEnum] = None,
        page: int = 1, 
        page_size: int = 20
    ) -> Tuple[List[ForumQuestion], int]:
        """Lists questions with optional category filtering and pagination."""
        query = db.query(ForumQuestion).filter(ForumQuestion.is_deleted == False)
        
        if category:
            query = query.filter(ForumQuestion.category == category)
            
        total = query.count()
        questions = query.order_by(ForumQuestion.created_at.desc())\
                        .offset((page - 1) * page_size)\
                        .limit(page_size)\
                        .all()
        
        return questions, total

    @staticmethod
    def get_question(db: Session, question_id: UUID) -> Optional[ForumQuestion]:
        """Retrieves a single question by ID."""
        return db.query(ForumQuestion).filter(
            ForumQuestion.id == question_id, 
            ForumQuestion.is_deleted == False
        ).first()

    @staticmethod
    def delete_question(db: Session, db_obj: ForumQuestion) -> ForumQuestion:
        """Soft deletes a question."""
        db_obj.is_deleted = True
        db.commit()
        return db_obj

    # ==========================================
    # ANSWER LOGIC
    # ==========================================

    @staticmethod
    def create_answer(db: Session, specialist_id: UUID, question_id: UUID, data: ForumAnswerCreate) -> ForumAnswer:
        """Creates an answer. Validates specialist status first."""
        # 1. Verify specialist is Active and Verified
        specialist = db.query(Specialist).filter(
            Specialist.id == specialist_id,
            Specialist.is_deleted == False
        ).first()

        if not specialist:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Specialist not found")

        if not specialist.is_verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, 
                detail="Only verified specialists can answer questions"
            )
        
        if specialist.account_status != AccountStatusEnum.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, 
                detail="Your account must be active to answer questions"
            )

        # 2. Check if question exists
        question = db.query(ForumQuestion).filter(
            ForumQuestion.id == question_id,
            ForumQuestion.is_deleted == False
        ).first()

        if not question:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

        # 3. Create answer
        db_obj = ForumAnswer(
            question_id=question_id,
            specialist_id=specialist_id,
            content=data.content
        )
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    @staticmethod
    def get_answer(db: Session, answer_id: UUID) -> Optional[ForumAnswer]:
        """Retrieves a single answer by ID."""
        return db.query(ForumAnswer).filter(
            ForumAnswer.id == answer_id,
            ForumAnswer.is_deleted == False
        ).first()

    @staticmethod
    def delete_answer(db: Session, db_obj: ForumAnswer) -> ForumAnswer:
        """Soft deletes an answer."""
        db_obj.is_deleted = True
        db.commit()
        return db_obj

    # ==========================================
    # DATA FORMATTING (Helper for Anonymity)
    # ==========================================

    @staticmethod
    def format_questions_response(
        db: Session,
        questions: List[ForumQuestion],
        requester_id: Optional[UUID] = None,
    ) -> List[ForumQuestionResponse]:
        """Bulk-format questions and answers without N+1 queries (CQ-20)."""
        if not questions:
            return []

        patient_ids = {
            q.user_id
            for q in questions
            if (not q.is_anonymous or requester_id == q.user_id) and q.user_type == USERTYPE.PATIENT
        }
        spec_ids = {
            q.user_id
            for q in questions
            if (not q.is_anonymous or requester_id == q.user_id) and q.user_type == USERTYPE.SPECIALIST
        }
        for q in questions:
            for ans in q.answers:
                if not ans.is_deleted:
                    spec_ids.add(ans.specialist_id)

        patients_by_id = (
            {p.id: p for p in db.query(Patient).filter(Patient.id.in_(patient_ids)).all()}
            if patient_ids
            else {}
        )
        specialists_by_id = (
            {s.id: s for s in db.query(Specialist).filter(Specialist.id.in_(spec_ids)).all()}
            if spec_ids
            else {}
        )

        formatted: List[ForumQuestionResponse] = []
        for question in questions:
            response = ForumQuestionResponse.model_validate(question)
            is_owner = requester_id is not None and question.user_id == requester_id
            response.is_owner = is_owner
            if not question.is_anonymous:
                if question.user_type == USERTYPE.PATIENT and question.user_id in patients_by_id:
                    author = patients_by_id[question.user_id]
                    response.author_name = f"{author.first_name} {author.last_name}"
                elif (
                    question.user_type == USERTYPE.SPECIALIST
                    and question.user_id in specialists_by_id
                ):
                    author = specialists_by_id[question.user_id]
                    response.author_name = f"Dr. {author.first_name} {author.last_name}"
            else:
                response.user_id = None
                response.user_type = None
                response.author_name = "Anonymous"  # D21-30: never leak author role/type

            answers: List[ForumAnswerResponse] = []
            for ans in question.answers:
                if ans.is_deleted:
                    continue
                ans_resp = ForumAnswerResponse.model_validate(ans)
                spec = specialists_by_id.get(ans.specialist_id)
                if spec:
                    ans_resp.specialist_name = f"Dr. {spec.first_name} {spec.last_name}"
                answers.append(ans_resp)

            response.answers = answers
            formatted.append(response)

        return formatted

    @staticmethod
    def format_question_response(
        db: Session,
        question: ForumQuestion,
        requester_id: Optional[UUID] = None,
    ) -> ForumQuestionResponse:
        """Formats a single question model into a response schema, handling anonymity."""
        return ForumService.format_questions_response(db, [question], requester_id=requester_id)[0]
