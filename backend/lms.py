"""Linked academic catalog, roster, learning progress, calendar and announcements."""
from datetime import datetime, timezone
from sqlalchemy import ForeignKey, UniqueConstraint, String
from sqlalchemy.orm import Mapped,mapped_column,Session
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from .db import Base,db,Record,User,Membership,Chunk
from .security import current,require,audit
from .academic import section_access,Activity,Submission,Attendance
router=APIRouter(prefix="/api/lms",tags=["LMS catalog"])
PARENT={"semester":"program","course":"semester","section":"course"}
CATALOG={"program","semester","course","section"}
CONTENT={"module","material","announcement","event"}
def stamp():return datetime.now(timezone.utc).isoformat()
def pack(x):return {"id":x.id,"kind":x.kind,"state":x.state,"data":x.data,"section":x.section}
def record(s,rid,kind=None):
    x=s.get(Record,rid) if rid else None
    if not x or (kind and x.kind!=kind):raise HTTPException(404,"Record not found")
    return x
def lineage(s,section):
    x=record(s,section,"section")
    course=record(s,x.data.get("parent_id"),"course")
    semester=record(s,course.data.get("parent_id"),"semester")
    program=record(s,semester.data.get("parent_id"),"program")
    return {"section":x.id,"course":course.id,"semester":semester.id,"program":program.id}
def linked_program(s,section):
    try:return lineage(s,section)["program"]
    except HTTPException:return None
class CatalogInput(BaseModel):
    kind:str
    title:str=Field(min_length=1,max_length=200)
    code:str=Field(min_length=1,max_length=40)
    parent_id:int|None=None
    description:str=Field(default="",max_length=4000)
def validate_catalog(s,a,exclude=None):
    if a.kind not in CATALOG:raise HTTPException(422,"Unknown catalog type")
    if a.kind in PARENT:
        p=record(s,a.parent_id,PARENT[a.kind])
        if p.state!="published":raise HTTPException(409,"Parent is not active")
    elif a.parent_id is not None:raise HTTPException(422,"Program has no parent")
    code=a.code.strip().upper()
    if not code or not a.title.strip():raise HTTPException(422,"Title and code required")
    for x in s.query(Record).filter_by(kind=a.kind,section=0):
        if x.id!=exclude and x.data.get("parent_id")==a.parent_id and x.data.get("code","").upper()==code:raise HTTPException(409,"Duplicate code in parent")
    return {"title":a.title.strip(),"code":code,"parent_id":a.parent_id,"description":a.description}
@router.get("/catalog")
def catalog(u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    return [pack(x) for x in s.query(Record).filter(Record.kind.in_(CATALOG),Record.section==0).order_by(Record.id)]
@router.post("/catalog")
def create_catalog(a:CatalogInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");data=validate_catalog(s,a)
    x=Record(kind=a.kind,section=0,state="published",owner=u.id,data=data);s.add(x);s.flush();audit(s,u,"catalog.create",{"id":x.id});s.commit();return pack(x)
@router.put("/catalog/{rid}")
def update_catalog(rid:int,a:CatalogInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=record(s,rid,a.kind)
    if x.kind not in CATALOG or x.state!="published":raise HTTPException(409,"Active catalog record required")
    if x.data.get("parent_id") is not None and x.data.get("parent_id")!=a.parent_id:raise HTTPException(409,"Existing academic lineage is immutable")
    x.data=validate_catalog(s,a,rid);audit(s,u,"catalog.update",{"id":rid});s.commit();return pack(x)
class Confirm(BaseModel):confirmed:bool=False
@router.post("/catalog/{rid}/archive")
def archive_catalog(rid:int,a:Confirm,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=record(s,rid)
    if x.kind not in CATALOG or not a.confirmed:raise HTTPException(409,"Catalog archive requires confirmation")
    if any(y.data.get("parent_id")==rid for y in s.query(Record).filter(Record.kind.in_(CATALOG),Record.state=="published")):raise HTTPException(409,"Archive active child records first")
    if x.kind=="section" and s.query(Membership).filter_by(section=rid).first():raise HTTPException(409,"Section has active memberships")
    x.state="archived";audit(s,u,"catalog.archive",{"id":rid});s.commit();return pack(x)
@router.get("/users")
def users(u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    return [{"id":x.id,"email":x.email,"role":x.role} for x in s.query(User).order_by(User.email)]
@router.get("/roster/{section}")
def roster(section:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,section)
    return [{"id":x.id,"email":x.email,"role":x.role} for x in s.query(User).join(Membership,Membership.user_id==User.id).filter(Membership.section==section).order_by(User.email)]
@router.post("/roster/{section}/{uid}/remove")
def remove(section:int,uid:int,a:Confirm,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");section_access(s,u,section)
    if not a.confirmed:raise HTTPException(409,"Confirmation required")
    x=s.query(Membership).filter_by(section=section,user_id=uid).first()
    if not x:raise HTTPException(404)
    if s.query(Submission).join(Activity,Activity.id==Submission.activity).filter(Activity.section==section,Submission.student==uid).first() or s.query(Attendance).filter_by(section=section,student=uid).first():raise HTTPException(409,"Historical evidence exists; preserve membership until lifecycle policy is approved")
    s.delete(x);audit(s,u,"enrollment.remove",{"section":section,"user":uid});s.commit();return {"ok":True}
class ContentInput(BaseModel):
    section:int
    kind:str
    title:str=Field(min_length=1,max_length=200)
    description:str=Field(default="",max_length=10000)
    module_id:int|None=None
    starts:datetime|None=None
def content_data(s,a):
    if a.kind not in CONTENT or not a.title.strip():raise HTTPException(422,"Invalid content")
    if a.module_id is not None:
        m=record(s,a.module_id,"module")
        if m.section!=a.section or m.state=="archived" or a.kind=="module":raise HTTPException(422,"Invalid module")
    if a.kind=="event" and (not a.starts or a.starts.tzinfo is None):raise HTTPException(422,"Event requires timezone-aware date")
    return {"title":a.title.strip(),"description":a.description,"module_id":a.module_id,"starts":a.starts.astimezone(timezone.utc).isoformat() if a.starts else None}
@router.post("/content")
def create_content(a:ContentInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section)
    x=Record(kind=a.kind,section=a.section,owner=u.id,state="draft",data=content_data(s,a));s.add(x);s.flush();audit(s,u,"content.create",{"id":x.id});s.commit();return pack(x)
@router.put("/content/{rid}")
def edit_content(rid:int,a:ContentInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section);x=record(s,rid,a.kind)
    if x.section!=a.section or x.kind not in CONTENT:raise HTTPException(404)
    if x.state!="draft":raise HTTPException(409,"Only drafts may be edited")
    if x.kind=="material" and s.query(Chunk).filter_by(document=x.id).first():raise HTTPException(409,"Indexed file metadata is immutable")
    x.data=content_data(s,a);audit(s,u,"content.update",{"id":rid});s.commit();return pack(x)
class ReadState(Base):
    __tablename__="learning_read_state"
    __table_args__=(UniqueConstraint("user_id","record_id"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    user_id:Mapped[int]=mapped_column(ForeignKey("users.id"))
    record_id:Mapped[int]=mapped_column(ForeignKey("records.id"))
    at:Mapped[str]=mapped_column(String(40))
@router.post("/read/{rid}")
def mark_read(rid:int,u=Depends(current),s:Session=Depends(db)):
    x=record(s,rid);section_access(s,u,x.section)
    if x.kind not in {"material","announcement","module"} or x.state!="published":raise HTTPException(404)
    if not s.query(ReadState).filter_by(user_id=u.id,record_id=rid).first():s.add(ReadState(user_id=u.id,record_id=rid,at=stamp()));s.commit()
    return {"ok":True}
@router.get("/workspace/{section}")
def workspace(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    rows=s.query(Record).filter(Record.section==section,Record.kind.in_(CONTENT),Record.state=="published").all()
    from .rag import allowed_documents
    allowed=set(allowed_documents(s,section))
    rows=[x for x in rows if not x.data.get("citations") or all(c.get("document_id") in allowed for c in x.data["citations"])]
    read={x.record_id for x in s.query(ReadState).filter_by(user_id=u.id)}
    materials=[pack(x) | {"read":x.id in read} for x in rows if x.kind in {"material","module"}]
    announcements=[pack(x) | {"read":x.id in read} for x in rows if x.kind=="announcement"]
    events=[{"id":x.id,"title":x.data.get("title"),"starts":x.data.get("starts"),"kind":"event"} for x in rows if x.kind=="event" and x.data.get("starts")]
    events += [{"id":a.id,"title":a.title,"starts":a.due,"kind":a.kind} for a in s.query(Activity).filter_by(section=section,state="published")]
    return {"materials":materials,"announcements":announcements,"unread":sum(not x["read"] for x in announcements),"completed":sum(x["read"] for x in materials),"total":len(materials),"calendar":sorted(events,key=lambda x:x["starts"])}
