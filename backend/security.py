import os
import jwt
from datetime import datetime, timedelta, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from .db import db, User, Membership, Audit

ph = PasswordHasher()
oauth = OAuth2PasswordBearer(tokenUrl="/api/login")

def secret():
    key = os.environ.get("JWT_SECRET", "")
    if len(key) < 32: raise RuntimeError("Set JWT_SECRET to at least 32 characters")
    return key

def token(user):
    return jwt.encode({"sub": str(user.id), "exp": datetime.now(timezone.utc)+timedelta(hours=8)}, secret(), algorithm="HS256")

def current(t: str=Depends(oauth), s: Session=Depends(db)):
    try:
        u = s.get(User, int(jwt.decode(t, secret(), algorithms=["HS256"])["sub"]))
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(401, "Invalid token")
    if not u: raise HTTPException(401)
    return u

def require(u, *roles):
    if u.role not in roles: raise HTTPException(403, "Role denied")

def scope(s, u, section):
    from .db import Record
    record=s.get(Record,section)
    if not record or record.kind!="section" or record.state!="published": raise HTTPException(404,"Section unavailable")
    if u.role == "admin": return
    if not s.query(Membership).filter_by(user_id=u.id, section=section).first():
        raise HTTPException(403, "Section denied")

def audit(s,u,action,detail):
    s.add(Audit(actor=u.id, action=action, detail=detail, timestamp=datetime.now(timezone.utc).isoformat()))
