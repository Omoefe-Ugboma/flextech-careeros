"""Two-step sign-in for platform administrators (services/auth/second_factor.py)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import AuthContext, get_auth_context
from app.core.database import get_db
from app.services.auth import second_factor as service
from app.services.auth.password import holds_password_slot, verify_password

router = APIRouter(prefix="/api/v1/auth/second-factor", tags=["Authentication"])


class SecondFactorState(BaseModel):
    enabled: bool
    # This account may set it up here.
    available: bool
    # Platform administration is refused without it.
    required: bool
    recovery_codes_left: int


class PasswordOnly(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class Code(BaseModel):
    code: str = Field(min_length=6, max_length=40)


class PasswordAndCode(PasswordOnly, Code):
    pass


class SetupDetails(BaseModel):
    key: str
    uri: str


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]


def _check_password(context: AuthContext, password: str) -> None:
    if not verify_password(password, context.user.hashed_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your password is not correct.")


@router.get("", response_model=SecondFactorState)
def get_state(context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    return service.state(db, context.user)


@router.post("/setup", response_model=SetupDetails)
@holds_password_slot
def set_up(body: PasswordOnly, context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    _check_password(context, body.password)
    return service.begin_setup(db, context.user)


@router.post("/confirm", response_model=RecoveryCodes)
def confirm(body: Code, context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    return RecoveryCodes(recovery_codes=service.confirm(db, context.user, context.session_id, body.code))


@router.post("/verify", status_code=status.HTTP_204_NO_CONTENT)
def verify(body: Code, context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)) -> None:
    service.verify(db, context.user, context.session_id, body.code)


@router.post("/recovery-codes", response_model=RecoveryCodes)
def renew(body: Code, context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    return RecoveryCodes(recovery_codes=service.renew_recovery_codes(db, context.user, body.code))


@router.post("/disable", status_code=status.HTTP_204_NO_CONTENT)
@holds_password_slot
def disable(
    body: PasswordAndCode, context: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)
) -> None:
    _check_password(context, body.password)
    service.disable(db, context.user, body.code)
