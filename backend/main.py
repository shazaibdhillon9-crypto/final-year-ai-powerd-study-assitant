import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from argon2.exceptions import VerificationError
from .db import db, initialize, Session as DBSession, User, Record, Membership, Audit
from .security import current, require, scope, audit, token, ph, secret
from .obe import student_clo, course_clo, plo

@asynccontextmanager
async def lifespan(app):
    secret()
    initialize()
    with DBSession() as s:
        if not s.query(User).filter_by(role="admin").first():
            pw=os.environ.get("ADMIN_PASSWORD","")
            if len(pw)<12: raise RuntimeError("Set ADMIN_PASSWORD (12+ characters)")
            s.add(User(email=os.getenv("ADMIN_EMAIL","admin@study.local"),password=ph.hash(pw),role="admin")); s.commit()
    yield

app=FastAPI(title="Academic Study Assistant",lifespan=lifespan)
@app.get("/api/health")
def health(): return {"status":"ok"}

class Account(BaseModel):
    email:str
    password:str=Field(min_length=12)
    role:str

@app.post("/api/login")
def login(form:OAuth2PasswordRequestForm=Depends(),s:Session=Depends(db)):
    u=s.query(User).filter_by(email=form.username.lower()).first()
    try:
        if not u or not ph.verify(u.password,form.password): raise VerificationError()
    except VerificationError: raise HTTPException(401,"Invalid credentials")
    return {"access_token":token(u),"token_type":"bearer","role":u.role}

@app.get("/api/me")
def me(u=Depends(current)): return {"id":u.id,"email":u.email,"role":u.role}

@app.post("/api/users")
def user(a:Account,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    if a.role not in {"admin","student","instructor"}: raise HTTPException(422,"Invalid role")
    if s.query(User).filter_by(email=a.email.lower()).first(): raise HTTPException(409)
    x=User(email=a.email.lower(),password=ph.hash(a.password),role=a.role);s.add(x);s.flush();audit(s,u,"create_user",{"id":x.id});s.commit()
    return {"id":x.id}

class Enroll(BaseModel):
    user_id:int
    section:int
    confirmed:bool=False

@app.post("/api/enrollments")
def enroll(a:Enroll,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    if not a.confirmed: raise HTTPException(409,"Confirmation required")
    sec=s.get(Record,a.section)
    if not s.get(User,a.user_id) or not sec or sec.kind!="section" or sec.state!="published": raise HTTPException(404)
    if not s.query(Membership).filter_by(user_id=a.user_id,section=a.section).first():
        s.add(Membership(user_id=a.user_id,section=a.section));audit(s,u,"enroll",a.model_dump());s.commit()
    return {"ok":True}

MASTER={"program","semester","course","section","plo"}
TEACH={"module","material","assignment","quiz","announcement","event","clo","mapping","cqi","attendance","grade"}
PERSONAL={"submission","attempt","study_plan","flashcards","practice"}
PRIVATE={"submission","attempt","study_plan","flashcards","practice","attendance","grade"}

class Item(BaseModel):
    kind:str
    section:int=0
    data:dict

def pack(x): return {"id":x.id,"kind":x.kind,"section":x.section,"owner":x.owner,"state":x.state,"data":x.data}

@app.post("/api/records")
def create(a:Item,u=Depends(current),s:Session=Depends(db)):
    if a.kind in MASTER:
        require(u,"admin")
        if a.kind in {"program","semester","course","section","plo"}: raise HTTPException(422,"Use linked catalog or PLO workflow")
    elif a.kind in TEACH:
        require(u,"admin","instructor");scope(s,u,a.section)
        raise HTTPException(422,"Use dedicated LMS, assessment or outcome workflow")
    elif a.kind in PERSONAL:
        require(u,"student");scope(s,u,a.section)
        raise HTTPException(422,"Use dedicated assessment or assistant workflow")
    else: raise HTTPException(422,"Unknown record kind")
    if a.kind not in MASTER:
        sec=s.get(Record,a.section)
        if not sec or sec.kind!="section": raise HTTPException(404,"Section not found")
    if a.kind in {"attendance","grade"}:
        target=a.data.get("student_id")
        if not s.query(Membership).filter_by(user_id=target,section=a.section).first(): raise HTTPException(422,"Student not enrolled")
    x=Record(kind=a.kind,section=a.section,owner=u.id,data=a.data,state="published" if a.kind in MASTER|PERSONAL else "draft")
    s.add(x);s.flush();audit(s,u,"create_record",{"id":x.id,"kind":x.kind});s.commit();return pack(x)

@app.get("/api/records")
def records(section:int=0,u=Depends(current),s:Session=Depends(db)):
    scope(s,u,section) if section else None
    if not section and u.role!="admin":
        memberships=s.query(Membership.section).filter_by(user_id=u.id)
        rows=s.query(Record).filter(Record.kind=="section",Record.id.in_(memberships)).all()
    else: rows=s.query(Record).filter_by(section=section).all()
    if section:
        from .rag import allowed_documents
        allowed=set(allowed_documents(s,section))
        rows=[x for x in rows if not x.data.get("citations") or all(c.get("document_id") in allowed for c in x.data["citations"])]
    if u.role=="instructor":
        rows=[x for x in rows if x.kind not in {"study_plan","flashcards","practice"}]
    if u.role=="student":
        rows=[x for x in rows if x.state=="published" and x.kind!="cqi" and (x.kind not in PRIVATE or (x.owner==u.id if x.kind in PERSONAL else x.data.get("student_id")==u.id))]
        rows=[pack(x) for x in rows]
        for x in rows:
            if x["kind"]=="quiz":
                x["data"]={k:v for k,v in x["data"].items() if k not in {"answers","answer_key","questions"}}
        return rows
    return [pack(x) for x in rows]

class Transition(BaseModel):
    state:str
    confirmed:bool=False

@app.post("/api/records/{rid}/state")
def transition(rid:int,a:Transition,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor")
    x=s.get(Record,rid)
    if not x: raise HTTPException(404)
    if x.kind in MASTER:
        require(u,"admin")
        if x.kind in {"program","semester","course","section"}: raise HTTPException(422,"Use catalog archive workflow")
    else: scope(s,u,x.section)
    if x.kind in PERSONAL: raise HTTPException(403)
    if x.kind in {"assignment","quiz"} and a.state=="published": raise HTTPException(422,"Convert draft to typed assessment before publishing")
    if x.kind=="quiz" and a.state=="published" and "text" in x.data: raise HTTPException(422,"Convert AI draft to typed assessment before publishing")
    if x.state=="archived" and a.state=="published": raise HTTPException(409,"Archived record cannot be republished")
    if not a.confirmed or a.state not in {"published","archived","draft"}: raise HTTPException(409,"Explicit confirmation required")
    if a.state=="published" and x.data.get("citations"):
        from .rag import allowed_documents
        if any(c.get("document_id") not in set(allowed_documents(s,x.section)) for c in x.data["citations"]):raise HTTPException(409,"Source access changed")
    if x.kind=="material":
        from .documents import publication_guard
        publication_guard(s,x,a.state)
    x.state=a.state;audit(s,u,"transition",{"id":rid,"state":a.state});s.commit();return pack(x)

@app.post("/api/sections/{section}/documents")
def upload(section:int,file:UploadFile=File(...),u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");scope(s,u,section)
    sec=s.get(Record,section)
    if not sec or sec.kind!="section": raise HTTPException(404)
    raw=file.file.read(20*1024*1024+1)
    if len(raw)>20*1024*1024: raise HTTPException(413)
    x=Record(kind="material",section=section,owner=u.id,data={"title":file.filename},state="draft")
    s.add(x);s.flush()
    from .rag import ingest
    try: count=ingest(s,x,file.filename or "file",raw)
    except (ValueError,UnicodeError) as e: s.rollback();raise HTTPException(422,str(e))
    audit(s,u,"ingest",{"id":x.id,"chunks":count});s.commit();return {"document":pack(x),"chunks":count}

class Ask(BaseModel):
    section:int
    question:str=Field(min_length=1,max_length=4000)
    baseline:bool=False
    document_ids:list[int]|None=Field(default=None,max_length=100)
    clo:int|None=None

@app.post("/api/ask")
def ask(a:Ask,u=Depends(current),s:Session=Depends(db)):
    scope(s,u,a.section)
    from .rag import answer
    result=answer(s,a.section,a.question,a.baseline,a.document_ids,a.clo)
    audit(s,u,"ask",{"section":a.section,"abstained":result["abstained"]});s.commit();return result

@app.get("/api/audit")
def logs(u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    return [{"actor":x.actor,"action":x.action,"detail":x.detail,"timestamp":x.timestamp} for x in s.query(Audit).order_by(Audit.id.desc()).limit(500)]

class Evidence(BaseModel):
    earned:float=Field(ge=0)
    available:float=Field(gt=0)
    weight:float=Field(gt=0)

@app.post("/api/obe/calculate")
def attainment(items:list[Evidence],u=Depends(current)):
    require(u,"admin","instructor")
    if any(i.earned>i.available for i in items): raise HTTPException(422,"Earned exceeds available")
    return {"student_clo":student_clo([i.model_dump() for i in items])}


from .academic import router as academic_router
from .agent import router as agent_router
app.include_router(academic_router)
app.include_router(agent_router)

from .reports import router as reports_router
app.include_router(reports_router)

from .lms import router as lms_router
from .program_obe import router as program_obe_router
app.include_router(lms_router)
app.include_router(program_obe_router)

from .documents import router as documents_router
app.include_router(documents_router)
