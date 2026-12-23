import os
import secrets
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

# Read the .env file (if it exists) into environment variables.
load_dotenv()

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is missing. Copy .env.example to .env and set it.")

# Whoever guesses this key can log in as anybody, so a short one is refused.
if len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY is too short. .env.example shows how to make a strong one.")

TOKEN_DAYS = int(os.environ.get("TOKEN_DAYS", "7"))
ALGORITHM = "HS256"

password_hasher = PasswordHash.recommended()

# Argon2 is slow and uses 64 MB of memory on purpose, to make guessing expensive.
# So only 2 run at the same time and the others wait. Without this, many logins
# at the same moment could use up the memory of a small server.
hashing_slots = BoundedSemaphore(2)

def hash_password(password: str) -> str:
    with hashing_slots:
        return password_hasher.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    with hashing_slots:
        return password_hasher.verify(password, password_hash)

# The hash of a random password that nobody knows. See login().
DUMMY_HASH = hash_password(secrets.token_hex(32))

def create_token(user_id: int) -> str:
    # "sub" (subject) = who the token belongs to. "exp" = when it stops working.
    expires = datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS)
    payload = {"sub": str(user_id), "exp": expires}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

# HTTPBearer reads the header "Authorization: Bearer <token>" from each request.
bearer = HTTPBearer()

def get_current_user_id(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> int:
    # Any route that asks for this gets the logged-in user's id,
    # or the request is stopped with 401 if the token is bad or expired.
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return int(payload["sub"])
