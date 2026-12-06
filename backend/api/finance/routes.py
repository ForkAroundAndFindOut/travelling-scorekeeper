"""Private finance routes. The application supplies the authenticated owner dependency."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from backend.finance.models import AssignmentRef, CostBasis
from backend.finance.repository import FinanceNotFound, FinanceVersionConflict, SqlFinanceRepository
from backend.finance.wire import (
    AssignmentTermsInput, ExpenseTermsInput, Identifier, NonnegativeInt, ProfileTermsInput, WireInput, to_wire,
)

NO_STORE = {"Cache-Control": "no-store"}
LookupVersion = Annotated[int | None, Query(ge=1)]
QueryId = Annotated[str, Query(alias="eventId", min_length=1, max_length=256, pattern=r"\S")]
QuerySession = Annotated[str | None, Query(alias="sessionId", min_length=1, max_length=256, pattern=r"\S")]
PathId = Annotated[str, Path(min_length=1, max_length=256, pattern=r"\S")]


class ProfileEdit(WireInput):
    expected_version: NonnegativeInt
    terms: ProfileTermsInput


class AssignmentEdit(WireInput):
    expected_version: NonnegativeInt
    terms: AssignmentTermsInput


class ExpenseEdit(WireInput):
    expected_version: NonnegativeInt
    basis: CostBasis
    terms: ExpenseTermsInput


def _problem(status, code, message, *, details=None):
    payload = {"code": code, "message": message}
    if details is not None:
        payload["details"] = details
    return JSONResponse(payload, status_code=status, headers=NO_STORE)


class FinanceRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def with_private_responses(request: Request):
            try:
                response = await handle(request)
            except FinanceNotFound:
                return _problem(404, "FINANCE_NOT_FOUND", "Finance record not found")
            except FinanceVersionConflict as error:
                return _problem(409, "FINANCE_VERSION_CONFLICT", str(error),
                                details={"currentVersion": error.current_version})
            except RequestValidationError:
                return _problem(422, "INVALID_FINANCE_INPUT", "Invalid finance input")
            response.headers.update(NO_STORE)
            return response

        return with_private_responses


def _edit(run, *args):
    try:
        return to_wire(run(*args))
    except FinanceVersionConflict:
        raise
    except ValueError as error:
        return _problem(422, "INVALID_FINANCE_INPUT", str(error))


def create_router(repository: SqlFinanceRepository, principal_dependency: Callable) -> APIRouter:
    """Mount once. The identity dependency returns a trusted, nonempty owner ID."""
    router = APIRouter(prefix="/finance", tags=["finance"], route_class=FinanceRoute)

    def owner_id(principal=Depends(principal_dependency)):
        if not isinstance(principal, str) or not principal.strip():
            raise HTTPException(status_code=401, detail="Authentication required", headers=NO_STORE)
        return principal

    @router.get("/profiles/{profile_id}")
    def get_profile(profile_id: PathId, version: LookupVersion = None, owner: str = Depends(owner_id)):
        return to_wire(repository.get_profile(owner, profile_id, version))

    @router.put("/profiles/{profile_id}")
    def save_profile(profile_id: PathId, edit: ProfileEdit, owner: str = Depends(owner_id)):
        return _edit(repository.save_profile, owner, profile_id, edit.expected_version, edit.terms)

    @router.get("/assignments")
    def get_assignment(event_id: QueryId, session_id: QuerySession = None, version: LookupVersion = None,
                       owner: str = Depends(owner_id)):
        return to_wire(repository.get_assignment(owner, AssignmentRef(event_id, session_id), version))

    @router.put("/assignments")
    def save_assignment(edit: AssignmentEdit, event_id: QueryId, session_id: QuerySession = None,
                        owner: str = Depends(owner_id)):
        return _edit(repository.save_assignment, owner, AssignmentRef(event_id, session_id),
                     edit.expected_version, edit.terms)

    @router.get("/expenses/{expense_id}")
    def get_expense(expense_id: PathId, version: LookupVersion = None, owner: str = Depends(owner_id)):
        return to_wire(repository.get_expense(owner, expense_id, version))

    @router.put("/expenses/{expense_id}")
    def save_expense(expense_id: PathId, edit: ExpenseEdit, owner: str = Depends(owner_id)):
        return _edit(repository.save_expense, owner, expense_id, edit.expected_version, edit.basis, edit.terms)

    return router
