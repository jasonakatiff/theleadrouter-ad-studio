"""Authentication and current-user profile routes for the platform slice."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.deps import get_browser_user, get_current_active_user
from app.core.rate_limit import limiter
from app.core.security import get_password_hash, hash_refresh_token
from app.database import get_db
from app.schemas.auth import (
    Token,
    TokenRefresh,
    UserCreate,
    UserLogin,
    UserResponse,
)

from .models import RefreshToken, User
from .service import (
    authenticate_and_issue_tokens,
    register_new_user,
    rotate_user_refresh_token,
)

router = APIRouter()


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("3/minute")
async def register(
    request: Request,
    user_data: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Register a new user (admin only)."""
    return register_new_user(db, current_user, user_data)


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")
async def login(
    request: Request,
    username: str = Form(),
    password: str = Form(),
    db: Session = Depends(get_db),
):
    """Login and get access and refresh tokens (OAuth2 form)."""
    return authenticate_and_issue_tokens(db, username, password)


@router.post("/login/json", response_model=Token)
@limiter.limit("5/minute")
async def login_json(
    request: Request, user_data: UserLogin, db: Session = Depends(get_db)
):
    """Login with JSON body and get access and refresh tokens."""
    return authenticate_and_issue_tokens(db, user_data.email, user_data.password)


@router.post("/refresh", response_model=Token)
@limiter.limit("10/minute")
async def refresh_token(
    request: Request, token_data: TokenRefresh, db: Session = Depends(get_db)
):
    """Get new access and refresh tokens using a refresh token (rolling refresh)."""
    return rotate_user_refresh_token(db, token_data.refresh_token)


@router.post("/logout")
async def logout(
    token_data: TokenRefresh,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Logout by invalidating the refresh token."""
    refresh_token_obj = (
        db.query(RefreshToken)
        .filter(
            RefreshToken.token_hash == hash_refresh_token(token_data.refresh_token),
            RefreshToken.user_id == current_user.id,
        )
        .first()
    )
    if refresh_token_obj:
        db.delete(refresh_token_obj)
        db.commit()
    return {"message": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user: User = Depends(get_current_active_user),
):
    """Get current user information."""
    return current_user


@router.put("/me", response_model=UserResponse)
async def update_current_user(
    user_update: UserCreate,
    current_user: User = Depends(get_browser_user),
    db: Session = Depends(get_db),
):
    """Update current user's profile (browser session only)."""
    if user_update.email and user_update.email != current_user.email:
        existing = db.query(User).filter(User.email == user_update.email).first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already registered",
            )
        current_user.email = user_update.email

    if user_update.name is not None:
        current_user.name = user_update.name

    if user_update.password:
        current_user.hashed_password = get_password_hash(user_update.password)
        db.query(RefreshToken).filter(RefreshToken.user_id == current_user.id).delete(
            synchronize_session=False
        )

    db.commit()
    db.refresh(current_user)
    return current_user
