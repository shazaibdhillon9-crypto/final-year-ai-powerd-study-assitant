"""Typed assessment workflows. All access checks are server-side."""
from datetime import datetime, timezone
from sqlalchemy import ForeignKey, UniqueConstraint, String, JSON, Float, Boolean, Integer
from sqlalchemy.orm import Mapped, mapped_column, Session
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from .db import Base, db, Record, Membership, User
from .security import current, require, scope, audit
from .obe import student_clo, course_clo, plo

router=APIRouter(prefix="/api/academic",tags=["Academic workflows"])
def now(): return datetime.now(timezone.utc)
def section_access(s,u,section):
    sec=s.get(Record,section)
    if not sec or sec.kind!="section" or sec.state!="published": raise HTTPException(404,"Section unavailable")
    scope(s,u,section)
def student_member(s,section,uid):
    student=s.get(User,uid)
    if not student or student.role!="student" or not s.query(Membership).filter_by(section=section,user_id=uid).first(): raise HTTPException(422,"Student not enrolled")
def iso(d): return d.astimezone(timezone.utc).isoformat()

class Activity(Base):
    __tablename__="activities"
    id:Mapped[int]=mapped_column(primary_key=True)
    section:Mapped[int]=mapped_column(ForeignKey("records.id"),index=True)
    title:Mapped[str]=mapped_column(String(200))
    kind:Mapped[str]=mapped_column(String(20))
    due:Mapped[str]=mapped_column(String(40))
    weight:Mapped[float]=mapped_column(Float)
    items:Mapped[list]=mapped_column(JSON)
    state:Mapped[str]=mapped_column(String(20),default="draft")
    attempts:Mapped[int]=mapped_column(Integer,default=1)
    released:Mapped[bool]=mapped_column(Boolean,default=False)

class Submission(Base):
    __tablename__="assessment_submissions"
    __table_args__=(UniqueConstraint("activity","student"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    activity:Mapped[int]=mapped_column(ForeignKey("activities.id"),index=True)
    student:Mapped[int]=mapped_column(ForeignKey("users.id"))
    responses:Mapped[list]=mapped_column(JSON)
    scores:Mapped[list|None]=mapped_column(JSON,nullable=True)
    feedback:Mapped[str]=mapped_column(String(4000),default="")
    count:Mapped[int]=mapped_column(Integer,default=1)
    submitted:Mapped[str]=mapped_column(String(40))

class Outcome(Base):
    __tablename__="outcomes"
    __table_args__=(UniqueConstraint("section","code","version"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    section:Mapped[int]=mapped_column(Integer,index=True)
    code:Mapped[str]=mapped_column(String(30))
    description:Mapped[str]=mapped_column(String(500))
    bloom:Mapped[str]=mapped_column(String(30))
    version:Mapped[int]=mapped_column(Integer)
    threshold:Mapped[float]=mapped_column(Float)
    mapping:Mapped[list]=mapped_column(JSON)
    approved:Mapped[bool]=mapped_column(Boolean,default=False)

class Attendance(Base):
    __tablename__="attendance_sessions"
    __table_args__=(UniqueConstraint("section","day","student"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    section:Mapped[int]=mapped_column(ForeignKey("records.id"),index=True)
    day:Mapped[str]=mapped_column(String(10))
    student:Mapped[int]=mapped_column(ForeignKey("users.id"))
    status:Mapped[str]=mapped_column(String(20))

class Question(BaseModel):
    prompt:str=Field(min_length=1,max_length=4000)
    maximum:float=Field(gt=0,le=1000)
    options:list[str]=Field(default_factory=list,max_length=10)
    correct:int|None=None
    clo:int|None=None
    contribution:float=Field(default=1,gt=0,le=100)
    rubric:str=Field(default="",max_length=4000)
    @model_validator(mode="after")
    def check(self):
        if self.correct is not None and not 0<=self.correct<len(self.options): raise ValueError("Correct option out of range")
        return self

class ActivityInput(BaseModel):
    section:int
    title:str=Field(min_length=1,max_length=200)
    kind:str
    due:datetime
    weight:float=Field(gt=0,le=100)
    items:list[Question]=Field(min_length=1,max_length=100)
    attempts:int=Field(default=1,ge=1,le=10)

def activity(s,u,aid):
    a=s.get(Activity,aid)
    if not a: raise HTTPException(404)
    section_access(s,u,a.section)
    if u.role=="student" and a.state!="published": raise HTTPException(404)
    return a

def show(a,student=False):
    return {"id":a.id,"section":a.section,"title":a.title,"kind":a.kind,"due":a.due,"weight":a.weight,"state":a.state,"released":a.released,"items":[{k:v for k,v in q.items() if not student or k!="correct"} for q in a.items]}

@router.get("/activities/{section}")
def list_activities(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    rows=s.query(Activity).filter_by(section=section).all()
    return [show(a,u.role=="student") for a in rows if u.role!="student" or a.state=="published"]

@router.post("/activities")
def create_activity(a:ActivityInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section)
    if a.kind not in {"assignment","quiz"} or a.due.tzinfo is None: raise HTTPException(422,"Invalid type or timezone")
    if a.kind=="quiz" and any(q.correct is None for q in a.items): raise HTTPException(422,"Quizzes require answer keys")
    for q in a.items:
        if q.clo is not None:
            o=s.get(Outcome,q.clo)
            if not o or o.section!=a.section or not o.approved: raise HTTPException(422,"Invalid or unapproved CLO")
    x=Activity(section=a.section,title=a.title,kind=a.kind,due=iso(a.due),weight=a.weight,items=[q.model_dump() for q in a.items],attempts=a.attempts)
    s.add(x);s.flush();audit(s,u,"activity.create",{"id":x.id});s.commit();return show(x)

class Confirmation(BaseModel):
    confirmed:bool=False

@router.post("/activities/{aid}/publish")
def publish(aid:int,c:Confirmation,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");a=activity(s,u,aid)
    if not c.confirmed or a.state!="draft": raise HTTPException(409,"Draft and confirmation required")
    a.state="published";audit(s,u,"activity.publish",{"id":aid});s.commit();return show(a)

class Response(BaseModel):
    responses:list[str|int]=Field(min_length=1,max_length=100)

@router.post("/activities/{aid}/submit")
def submit(aid:int,r:Response,u=Depends(current),s:Session=Depends(db)):
    require(u,"student");a=activity(s,u,aid)
    if a.released or now()>datetime.fromisoformat(a.due): raise HTTPException(409,"Submission closed")
    if len(r.responses)!=len(a.items): raise HTTPException(422,"Answer all items")
    if any(isinstance(x,str) and len(x)>10000 for x in r.responses): raise HTTPException(422,"Answer too long")
    if a.kind=="quiz" and any(type(x) is not int or not 0<=x<len(q["options"]) for x,q in zip(r.responses,a.items)): raise HTTPException(422,"Invalid option")
    x=s.query(Submission).filter_by(activity=aid,student=u.id).with_for_update().first()
    if x and x.count>=a.attempts: raise HTTPException(409,"Attempt limit")
    scores=[q["maximum"] if ans==q["correct"] else 0 for q,ans in zip(a.items,r.responses)] if a.kind=="quiz" else None
    if x:
        x.responses=r.responses;x.scores=scores;x.count+=1;x.submitted=iso(now());x.feedback=""
    else:
        x=Submission(activity=aid,student=u.id,responses=r.responses,scores=scores,submitted=iso(now()));s.add(x)
    s.flush();audit(s,u,"activity.submit",{"id":aid,"submission":x.id});s.commit()
    return {"id":x.id,"attempt":x.count,"status":"submitted"}

class Grade(BaseModel):
    scores:list[float]=Field(min_length=1,max_length=100)
    feedback:str=Field(default="",max_length=4000)
    confirmed:bool=False

@router.get("/activities/{aid}/submissions")
def submissions(aid:int,u=Depends(current),s:Session=Depends(db)):
    a=activity(s,u,aid)
    q=s.query(Submission).filter_by(activity=aid)
    if u.role=="student": q=q.filter_by(student=u.id)
    return [{"id":x.id,"student":x.student,"responses":x.responses,"scores":x.scores if u.role!="student" or a.released else None,"feedback":x.feedback if u.role!="student" or a.released else None,"attempt":x.count} for x in q.all()]

@router.post("/submissions/{sid}/grade")
def grade(sid:int,g:Grade,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");x=s.get(Submission,sid)
    if not x: raise HTTPException(404)
    a=activity(s,u,x.activity)
    if not g.confirmed or a.released: raise HTTPException(409,"Confirmation required; released grades locked")
    if len(g.scores)!=len(a.items) or any(not 0<=v<=q["maximum"] for v,q in zip(g.scores,a.items)): raise HTTPException(422,"Invalid marks")
    x.scores=g.scores;x.feedback=g.feedback;audit(s,u,"submission.grade",{"id":sid});s.commit();return {"ok":True}

@router.post("/activities/{aid}/release")
def release(aid:int,c:Confirmation,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");a=activity(s,u,aid)
    if not c.confirmed or a.state!="published" or now()<datetime.fromisoformat(a.due): raise HTTPException(409,"Confirm after deadline")
    if any(x.scores is None for x in s.query(Submission).filter_by(activity=aid)): raise HTTPException(409,"Ungraded submissions")
    a.released=True;audit(s,u,"activity.release",{"id":aid});s.commit();return show(a)

def students(s,section):
    return [u.id for u in s.query(User).join(Membership,Membership.user_id==User.id).filter(Membership.section==section,User.role=="student")]

@router.get("/gradebook/{section}")
def gradebook(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    activities=s.query(Activity).filter_by(section=section,released=True).all()
    ids=[u.id] if u.role=="student" else students(s,section)
    out=[]
    for uid in ids:
        total=0;weight=0;items=[]
        for a in activities:
            x=s.query(Submission).filter_by(activity=a.id,student=uid).first()
            percentage=100*sum(x.scores)/sum(q["maximum"] for q in a.items) if x and x.scores is not None else 0
            total+=percentage*a.weight;weight+=a.weight
            items.append({"activity":a.title,"percentage":percentage,"weight":a.weight})
        out.append({"student":uid,"total":total/weight if weight else None,"activities":items})
    return out

class Mapping(BaseModel):
    plo_id:int|None=None
    plo:str=Field(min_length=1,max_length=30)
    weight:float=Field(gt=0,le=100)
class OutcomeInput(BaseModel):
    section:int
    code:str=Field(min_length=1,max_length=30)
    description:str=Field(min_length=1,max_length=500)
    bloom:str
    version:int=Field(ge=1)
    threshold:float=Field(default=60,ge=0,le=100)
    mapping:list[Mapping]=Field(default_factory=list)
@router.post("/outcomes")
def outcome(a:OutcomeInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section)
    if s.query(Outcome).filter_by(section=a.section,code=a.code,version=a.version).first(): raise HTTPException(409)
    if a.bloom not in {"remember","understand","apply","analyze","evaluate","create"}: raise HTTPException(422,"Invalid Bloom level")
    from .program_obe import validate_mapping
    validate_mapping(s,a.section,[m.model_dump() for m in a.mapping])
    x=Outcome(**a.model_dump());s.add(x);s.flush();audit(s,u,"outcome.create",{"id":x.id});s.commit();return {"id":x.id}
@router.post("/outcomes/{oid}/approve")
def approve(oid:int,c:Confirmation,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=s.get(Outcome,oid)
    if not x: raise HTTPException(404)
    if not c.confirmed or x.approved: raise HTTPException(409,"Draft and confirmation required")
    from .program_obe import validate_mapping
    validate_mapping(s,x.section,x.mapping)
    x.approved=True;audit(s,u,"outcome.approve",{"id":oid});s.commit();return {"ok":True}
@router.get("/outcomes/{section}")
def outcomes(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    return [{"id":x.id,"code":x.code,"description":x.description,"bloom":x.bloom,"version":x.version,"threshold":x.threshold,"mapping":x.mapping,"approved":x.approved} for x in s.query(Outcome).filter_by(section=section) if u.role!="student" or x.approved]

@router.get("/attainment/{section}")
def attainment(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    ids=[u.id] if u.role=="student" else students(s,section)
    activities=s.query(Activity).filter_by(section=section,released=True).all()
    report=[];mapped={}
    for o in s.query(Outcome).filter_by(section=section,approved=True):
        vals=[]
        for uid in ids:
            items=[]
            for a in activities:
                x=s.query(Submission).filter_by(activity=a.id,student=uid).first()
                for i,q in enumerate(a.items):
                    if q.get("clo")==o.id: items.append({"earned":x.scores[i] if x and x.scores is not None else 0,"available":q["maximum"],"weight":q["contribution"]})
            vals.append({"student":uid,"value":student_clo(items)})
        available=[v["value"] for v in vals if v["value"] is not None]
        result=course_clo(available,o.threshold)
        if u.role!="student":
            for m in o.mapping: mapped.setdefault(m["plo"],[]).append((result,m["weight"]))
        report.append({"clo":o.code,"version":o.version,"threshold":o.threshold,"students":vals,"course_attainment":result if u.role!="student" else None})
    return {"clos":report,"plos":{k:plo(v) for k,v in mapped.items()}}

class AttendanceInput(BaseModel):
    section:int
    day:datetime
    student:int
    status:str
@router.post("/attendance")
def attendance(a:AttendanceInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section);student_member(s,a.section,a.student)
    if a.status not in {"present","absent","late","excused"}: raise HTTPException(422)
    day=a.day.date().isoformat()
    x=s.query(Attendance).filter_by(section=a.section,day=day,student=a.student).first()
    previous=x.status if x else None
    if x:x.status=a.status
    else:s.add(Attendance(section=a.section,day=day,student=a.student,status=a.status))
    audit(s,u,"attendance.record",{"section":a.section,"day":day,"student":a.student,"previous":previous,"status":a.status});s.commit();return {"ok":True}
@router.get("/attendance/{section}")
def attendance_report(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    q=s.query(Attendance).filter_by(section=section)
    if u.role=="student":q=q.filter_by(student=u.id)
    return [{"day":x.day,"student":x.student,"status":x.status} for x in q.order_by(Attendance.day.desc())]
