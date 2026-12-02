from sqlalchemy import text
from sqlalchemy.orm import Session


def get_role(session: Session, user_id: int, repository_id: int) -> str | None:
    row = session.execute(
        text(
            "SELECT role FROM repository_members "
            "WHERE repository_id = :r AND user_id = :u"
        ),
        {"r": repository_id, "u": user_id},
    ).first()
    return row[0] if row else None


def check_access(session: Session, user_id: int, repository_id: int, owner_only: bool = False) -> bool:
    role = get_role(session, user_id, repository_id)
    if role is None:
        return False
    return role == "owner" if owner_only else True