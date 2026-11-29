"""The six /api/v1/auth endpoints: guest, register, login, me, refresh, logout.

A router function does three small things and nothing else: it receives the
validated request (FastAPI has already checked the body against its schema),
calls ONE function of the auth service, and shapes the answer. It runs no
query and never commits; those belong to the service and the repositories.

Where the values come from (all from app/api/deps.py):
  DbSession            the one database session of this request
  RequestTime          the one timestamp of this request
  CurrentUser          the signed-in user (a 401 was already sent otherwise)
  OptionalCurrentUser  None when the request has NO Authorization header;
                       a header that is present but unusable is a 401, never None

Every endpoint is a plain "def" (not "async def"): the database driver is
synchronous, and FastAPI runs such functions in a thread pool.
"""

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, OptionalCurrentUser, RequestTime
from app.schemas.auth import LoginRequest, RefreshTokenRequest, RegisterRequest, TokenResponse
from app.schemas.common import UserResponse, error_responses
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(tokens: auth_service.IssuedTokens, response: Response) -> TokenResponse:
    """Turn the service's result into the response body and forbid caching it.

    "Cache-Control: no-store" tells every cache between the server and the
    app (a proxy, a browser used for Swagger) not to keep a copy of a
    response that contains tokens.
    """
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=tokens.access_token,
        expires_in=tokens.expires_in,
        refresh_token=tokens.refresh_token,
    )


@router.post(
    "/guest",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start as a guest",
    description=(
        "Creates a new guest account and returns its first pair of tokens. No body and no "
        "Authorization header are needed. Every call creates a NEW account. A guest account "
        "is reachable only through its tokens: if the refresh token is lost, so is the account."
    ),
)
def create_guest(db: DbSession, now: RequestTime, response: Response) -> TokenResponse:
    tokens = auth_service.create_guest(db, now=now)
    return _token_response(tokens, response)


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register an account, or upgrade the calling guest",
    description=(
        "Without an Authorization header: creates a new registered account. With the bearer "
        "token of a guest: that guest account gets the e-mail address and the password and "
        "keeps its id and its stored data; the guest's earlier refresh tokens stop working. "
        "A header that is present but not usable is answered with 401 and creates nothing."
    ),
    responses=error_responses(401, 409, 422),
)
def register(
    payload: RegisterRequest,
    current_user: OptionalCurrentUser,
    db: DbSession,
    now: RequestTime,
    response: Response,
) -> TokenResponse:
    tokens = auth_service.register(
        db,
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        current_user=current_user,
        now=now,
    )
    return _token_response(tokens, response)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Sign in with e-mail and password",
    description=(
        "Returns a new pair of tokens. An unknown e-mail address and a wrong password give "
        "the same 401 answer. Other devices of the same account stay signed in."
    ),
    responses=error_responses(401, 422),
)
def login(
    payload: LoginRequest, db: DbSession, now: RequestTime, response: Response
) -> TokenResponse:
    tokens = auth_service.login(db, email=payload.email, password=payload.password, now=now)
    return _token_response(tokens, response)


@router.get(
    "/me",
    response_model=UserResponse,
    summary="The signed-in user",
    description="Returns the account that the access token belongs to (guest or registered).",
    responses=error_responses(401),
)
def read_me(current_user: CurrentUser) -> UserResponse:
    # Built here, while the request's session is still open, so FastAPI
    # never has to read a database object after the session was closed.
    return UserResponse.model_validate(current_user)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Exchange a refresh token for a new pair of tokens",
    description=(
        "Send the refresh token in the body; no Authorization header is needed. The answer "
        "holds a new access token AND a new refresh token; store both and discard the old "
        "ones. Every failure is the same 401 with the code invalid_refresh_token."
    ),
    responses=error_responses(401, 422),
)
def refresh(
    payload: RefreshTokenRequest, db: DbSession, now: RequestTime, response: Response
) -> TokenResponse:
    tokens = auth_service.refresh_session(db, raw_refresh_token=payload.refresh_token, now=now)
    return _token_response(tokens, response)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign out this device",
    description=(
        "Revokes the refresh token in the body and every token that descends from the same "
        "sign-in. Always answers 204, also for an unknown token. An access token that was "
        "already issued keeps working until it expires."
    ),
    responses=error_responses(422),
)
def logout(payload: RefreshTokenRequest, db: DbSession, now: RequestTime) -> None:
    auth_service.logout(db, raw_refresh_token=payload.refresh_token, now=now)
