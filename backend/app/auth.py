import os
import hashlib
from datetime import datetime, timedelta
from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from .database import get_db, User, SessionToken

# Define the Authorization API key header extraction dependency
api_key_header = APIKeyHeader(name="Authorization", auto_error=False)

def generate_salt() -> str:
    """
    Generates a cryptographically secure random salt in hex format.
    """
    return os.urandom(32).hex()

def hash_password(password: str, salt: str) -> str:
    """
    Derives a secure password representation using PBKDF2 with SHA-256 and dynamic salting.
    """
    password_bytes = password.encode("utf-8")
    salt_bytes = bytes.fromhex(salt)
    return hashlib.pbkdf2_hmac("sha256", password_bytes, salt_bytes, 100000).hex()

def verify_password(password: str, salt: str, hashed: str) -> bool:
    """
    Validates a password candidate against a secure database salt and hash record.
    """
    return hash_password(password, salt) == hashed

def create_session(db: Session, user_id: str, expires_in_days: int = 7) -> SessionToken:
    """
    Creates a new cryptographically secure session token in database.
    """
    token = os.urandom(32).hex()
    expires_at = datetime.utcnow() + timedelta(days=expires_in_days)
    
    session_token = SessionToken(
        token=token,
        user_id=user_id,
        expires_at=expires_at
    )
    db.add(session_token)
    db.commit()
    db.refresh(session_token)
    return session_token

def get_current_user(auth_header: Optional[str] = Depends(api_key_header), db: Session = Depends(get_db)) -> User:
    """
    FastAPI dependency that decodes, verifies, and maps the active Bearer session token.
    Throws a 401 Unauthorized exception if missing or invalid.
    """
    unauthorized_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing, expired, or invalid authentication session token. Please log in.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    if not auth_header:
        raise unauthorized_exception
        
    if not auth_header.startswith("Bearer "):
        raise unauthorized_exception
        
    token = auth_header.split(" ")[1]
    
    # Retrieve and check token validation against SQLite database records
    session_token = db.query(SessionToken).filter(SessionToken.token == token).first()
    if not session_token:
        raise unauthorized_exception
        
    if session_token.expires_at < datetime.utcnow():
        # Invalidate/Clean up expired tokens automatically
        try:
            db.delete(session_token)
            db.commit()
        except Exception:
            pass
        raise unauthorized_exception
        
    user = db.query(User).filter(User.id == session_token.user_id).first()
    if not user:
        raise unauthorized_exception
        
    return user
