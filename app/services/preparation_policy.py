"""
Preparation policy settings (Guided Monthly Preparation, Slice 1a; owner decisions PD-01 and PD-02 of 2026-12-05).

Rules this module enforces:
  * A policy changes only when an administrator saves it explicitly, with a reason. It is never switched by how many
    administrators exist.
  * With nothing saved, the conservative two-person rules apply exactly as before.
  * Settings are append-only: the latest row per key is in force and every earlier row stays as history.

The policies:
  signoff_mode       two_person (default): a step review and the preparation sign-off need a second person.
                     single_owner: one administrator may record them; every such record says independent review was not performed.
  not_required_mode  two_admin (default): "not required this month" is a proposal until a different administrator confirms it.
                     single_admin: one administrator may record it with a reason, and an evidence reference where one exists.
Neither policy reconciles, verifies or closes anything.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.monthly_review import PreparationPolicySetting
from app.models.user import User

POLICIES = {
    "signoff_mode": {
        "label": "Who records the preparation review and sign-off",
        "default": "two_person",
        "values": {
            "two_person": "Two people: one administrator confirms, a different administrator signs off",
            "single_owner": "Single owner: one administrator signs off; the record says independent review was not performed",
        },
    },
    "not_required_mode": {
        "label": "Who may record Square or the floor-plan statement as not required for a month",
        "default": "two_admin",
        "values": {
            "two_admin": "Two administrators: one proposes, a different one confirms",
            "single_admin": "One administrator, with a reason and an evidence reference where one exists",
        },
    },
}
SINGLE_OWNER_DISCLOSURE = "Single-owner preparation: independent review was not performed."
MIN_REASON = 15


class PolicyError(ValueError):
    pass


def current(db: Session, key: str) -> Optional[PreparationPolicySetting]:
    return (db.query(PreparationPolicySetting).filter(PreparationPolicySetting.policy_key == key)
            .order_by(PreparationPolicySetting.id.desc()).first())


def value(db: Session, key: str) -> str:
    row = current(db, key)
    return row.value if row is not None else POLICIES[key]["default"]


def single_owner(db: Session) -> bool:
    return value(db, "signoff_mode") == "single_owner"


def single_admin_not_required(db: Session) -> bool:
    return value(db, "not_required_mode") == "single_admin"


def history(db: Session) -> list:
    return db.query(PreparationPolicySetting).order_by(PreparationPolicySetting.id.desc()).all()


def summary(db: Session) -> list:
    out = []
    for key, p in POLICIES.items():
        row = current(db, key)
        v = row.value if row else p["default"]
        out.append({"key": key, "label": p["label"], "value": v, "text": p["values"][v], "row": row, "values": p["values"],
                    "explicit": row is not None})
    return out


def set_policy(db: Session, user: User, key: str, new_value: str, reason: str) -> PreparationPolicySetting:
    if not user.is_admin:
        raise PolicyError("Only an administrator can change a preparation policy.")
    if key not in POLICIES:
        raise PolicyError("Choose a policy from the list.")
    if new_value not in POLICIES[key]["values"]:
        raise PolicyError("Choose one of the listed settings.")
    reason = (reason or "").strip()
    if len(reason) < MIN_REASON:
        raise PolicyError(f"Say why you are setting this, in at least {MIN_REASON} characters. It is kept with the setting.")
    if value(db, key) == new_value and current(db, key) is not None:
        raise PolicyError("That setting is already in force.")
    row = PreparationPolicySetting(policy_key=key, value=new_value, reason=reason[:1000], user_id=user.id, created_at=datetime.utcnow())
    db.add(row)
    db.flush()
    return row
