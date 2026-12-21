from fastapi.testclient import TestClient

from app.models.enums import ApprovalStatusEnum, ForumCategoryEnum, USERTYPE


def test_anonymous_question_hides_author_in_public_endpoints(
    client: TestClient, make_patient, auth_headers
):
    patient = make_patient(first_name="Secret", last_name="Person")
    headers = auth_headers(patient.id, USERTYPE.PATIENT.value)

    create_resp = client.post(
        "/api/v1/forum/questions",
        headers=headers,
        json={
            "title": "Feeling anxious lately",
            "content": "Is this normal when exams are close?",
            "category": ForumCategoryEnum.ANXIETY.value,
            "is_anonymous": True,
        },
    )
    assert create_resp.status_code == 201
    qid = create_resp.json()["id"]

    # Public detail endpoint masks user_id and user_type
    detail_resp = client.get(f"/api/v1/forum/questions/{qid}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["is_anonymous"] is True
    assert detail.get("user_id") is None
    assert detail.get("user_type") is None
    assert detail["author_name"] == "Anonymous"  # D21-30 fixed

    # Public list endpoint also masks user_id and user_type
    list_resp = client.get("/api/v1/forum/questions")
    assert list_resp.status_code == 200
    matched = [q for q in list_resp.json()["questions"] if q["id"] == qid]
    assert len(matched) == 1
    assert matched[0].get("user_id") is None
    assert matched[0].get("user_type") is None
    assert matched[0]["author_name"] == "Anonymous"  # D21-30 fixed


def test_only_approved_specialist_can_answer(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    pending_spec = make_specialist(approval_status=ApprovalStatusEnum.PENDING)
    approved_spec = make_specialist(approval_status=ApprovalStatusEnum.APPROVED)

    q_resp = client.post(
        "/api/v1/forum/questions",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={
            "title": "Sleep issues",
            "content": "Cannot fall asleep for days.",
            "category": ForumCategoryEnum.GENERAL.value,
            "is_anonymous": False,
        },
    )
    assert q_resp.status_code == 201
    qid = q_resp.json()["id"]

    # Patient cannot answer
    p_ans = client.post(
        f"/api/v1/forum/questions/{qid}/answers",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"content": "Try drinking warm tea before bedtime."},
    )
    assert p_ans.status_code == 403

    # Pending specialist cannot answer
    pend_ans = client.post(
        f"/api/v1/forum/questions/{qid}/answers",
        headers=auth_headers(pending_spec.id, USERTYPE.SPECIALIST.value),
        json={"content": "Consider routine sleep hygiene."},
    )
    assert pend_ans.status_code == 403

    # Approved specialist can answer
    ok_ans = client.post(
        f"/api/v1/forum/questions/{qid}/answers",
        headers=auth_headers(approved_spec.id, USERTYPE.SPECIALIST.value),
        json={"content": "Please consider consulting a licensed clinician."},
    )
    assert ok_ans.status_code == 201


def test_other_patient_cannot_delete_question(client: TestClient, make_patient, auth_headers):
    owner = make_patient()
    other = make_patient()

    q_resp = client.post(
        "/api/v1/forum/questions",
        headers=auth_headers(owner.id, USERTYPE.PATIENT.value),
        json={
            "title": "Stress at work",
            "content": "How do I manage burnout?",
            "category": ForumCategoryEnum.STRESS.value,
            "is_anonymous": False,
        },
    )
    assert q_resp.status_code == 201
    qid = q_resp.json()["id"]

    del_resp = client.delete(
        f"/api/v1/forum/questions/{qid}",
        headers=auth_headers(other.id, USERTYPE.PATIENT.value),
    )
    assert del_resp.status_code == 403

