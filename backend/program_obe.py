"""Versioned PLO library, weighted cross-section attainment, immutable evidence and CQI."""
from datetime import date,datetime,timezone
import io,json
from sqlalchemy import ForeignKey,UniqueConstraint,String,Float,JSON
from sqlalchemy.orm import Mapped,mapped_column,Session
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,Field
from .db import Base,db,Record,User,Membership
from .security import current,require,audit
from .academic import Outcome,Activity,Submission,students,section_access
from .obe import student_clo,course_clo,plo
from .lms import record,linked_program
router=APIRouter(prefix="/api/obe",tags=["Program outcome management"])
def stamp():return datetime.now(timezone.utc).isoformat()
class PLO(Base):
    __tablename__="program_outcomes"
    __table_args__=(UniqueConstraint("program","code","version"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    program:Mapped[int]=mapped_column(ForeignKey("records.id"))
    code:Mapped[str]=mapped_column(String(30))
    description:Mapped[str]=mapped_column(String(500))
    version:Mapped[int]=mapped_column()
    target:Mapped[float]=mapped_column(Float)
    state:Mapped[str]=mapped_column(String(20),default="draft")
    owner:Mapped[int]=mapped_column(ForeignKey("users.id"))
class Snapshot(Base):
    __tablename__="obe_snapshots"
    id:Mapped[int]=mapped_column(primary_key=True)
    program:Mapped[int]=mapped_column(ForeignKey("records.id"))
    owner:Mapped[int]=mapped_column(ForeignKey("users.id"))
    created:Mapped[str]=mapped_column(String(40))
    evidence:Mapped[dict]=mapped_column(JSON)
class Improvement(Base):
    __tablename__="obe_improvements"
    id:Mapped[int]=mapped_column(primary_key=True)
    section:Mapped[int]=mapped_column(ForeignKey("records.id"))
    clo:Mapped[int]=mapped_column(ForeignKey("outcomes.id"))
    owner:Mapped[int]=mapped_column(ForeignKey("users.id"))
    action:Mapped[str]=mapped_column(String(2000))
    due:Mapped[str]=mapped_column(String(10))
    state:Mapped[str]=mapped_column(String(20),default="open")
    baseline:Mapped[dict]=mapped_column(JSON)
    followup:Mapped[dict|None]=mapped_column(JSON,nullable=True)
class PLOInput(BaseModel):
    program:int
    code:str=Field(min_length=1,max_length=30)
    description:str=Field(min_length=1,max_length=500)
    version:int=Field(ge=1)
    target:float=Field(default=60,ge=0,le=100)
class Confirm(BaseModel):confirmed:bool=False
def pack(x):return {"id":x.id,"program":x.program,"code":x.code,"description":x.description,"version":x.version,"target":x.target,"state":x.state}
@router.post("/plos")
def create_plo(a:PLOInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");p=record(s,a.program,"program")
    if p.state!="published":raise HTTPException(409,"Program is archived")
    code=a.code.strip().upper()
    if not code:raise HTTPException(422,"Code required")
    if s.query(PLO).filter_by(program=a.program,code=code,version=a.version).first():raise HTTPException(409,"Duplicate PLO version")
    x=PLO(**(a.model_dump()|{"code":code}),owner=u.id);s.add(x);s.flush();audit(s,u,"plo.create",{"id":x.id});s.commit();return pack(x)
@router.post("/plos/{pid}/approve")
def approve_plo(pid:int,a:Confirm,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=s.get(PLO,pid)
    if not x:raise HTTPException(404)
    if not a.confirmed or x.state!="draft":raise HTTPException(409,"Draft and confirmation required")
    x.state="approved";audit(s,u,"plo.approve",{"id":pid});s.commit();return pack(x)
@router.get("/plos/{program}")
def plos(program:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");record(s,program,"program")
    return [pack(x) for x in s.query(PLO).filter_by(program=program).order_by(PLO.code,PLO.version)]
@router.get("/section-plos/{section}")
def section_plos(section:int,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section);program=linked_program(s,section)
    return [pack(x) for x in s.query(PLO).filter_by(program=program,state="approved")] if program else []
def validate_mapping(s,section,mapping):
    program=linked_program(s,section)
    if not program:
        if mapping:raise HTTPException(422,"Link section to academic program before mapping PLOs")
        return
    ids=set()
    for m in mapping:
        pid=m.get("plo_id")
        p=s.get(PLO,pid) if pid else None
        if not p or p.program!=program or p.state!="approved" or p.id in ids:raise HTTPException(422,"Use unique approved PLO versions from this program")
        if m.get("plo")!=p.code:raise HTTPException(422,"PLO code does not match selected version")
        ids.add(p.id)
def section_evidence(s,section):
    ids=students(s,section)
    acts=s.query(Activity).filter_by(section=section,released=True).all()
    scores={(x.activity,x.student):x.scores for x in s.query(Submission).filter(Submission.activity.in_([a.id for a in acts]))} if acts else {}
    out=[]
    for o in s.query(Outcome).filter_by(section=section,approved=True):
        vals=[]
        for uid in ids:
            items=[]
            for a in acts:
                marks=scores.get((a.id,uid))
                for i,q in enumerate(a.items):
                    if q.get("clo")==o.id:items.append({"activity":a.id,"item":i+1,"earned":marks[i] if marks is not None else 0,"available":q["maximum"],"weight":q["contribution"]})
            vals.append({"student":uid,"value":student_clo(items),"items":items})
        v=[x["value"] for x in vals if x["value"] is not None]
        out.append({"id":o.id,"section":section,"code":o.code,"version":o.version,"threshold":o.threshold,"cohort_target":60,"mapping":o.mapping,"attainment":course_clo(v,o.threshold),"students":vals,"assessed_count":len(v),"enrolled_count":len(ids)})
    return out
def program_evidence(s,program):
    record(s,program,"program")
    sections=[x for x in s.query(Record).filter_by(kind="section") if linked_program(s,x.id)==program]
    clos=[c for x in sections for c in section_evidence(s,x.id)]
    outcomes=[]
    for p in s.query(PLO).filter_by(program=program,state="approved"):
        links=[{"clo_id":c["id"],"section":c["section"],"code":c["code"],"version":c["version"],"attainment":c["attainment"],"weight":m["weight"]} for c in clos for m in c["mapping"] if m.get("plo_id")==p.id]
        result=plo([(x["attainment"],x["weight"]) for x in links])
        outcomes.append(pack(p)|{"attainment":result,"links":links,"met_target":result>=p.target if result is not None else None})
    return {"program":program,"generated_at":stamp(),"formula":"weighted marks / weighted available; cohort % meeting individual threshold; PLO weighted mean of mapped CLO cohort percentages; missing submissions count as zero; no mapped released items = no evidence","cohort_target_policy":"Default CLO cohort target 60%; instructor validation required","clos":clos,"plos":outcomes}
@router.get("/program/{program}/attainment")
def program_report(program:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");return program_evidence(s,program)
@router.post("/program/{program}/snapshots")
def freeze(program:int,a:Confirm,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin")
    if not a.confirmed:raise HTTPException(409,"Confirmation required")
    x=Snapshot(program=program,owner=u.id,created=stamp(),evidence=program_evidence(s,program));s.add(x);s.flush();audit(s,u,"obe.snapshot",{"id":x.id});s.commit();return {"id":x.id}
@router.get("/program/{program}/snapshots")
def snapshots(program:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");return [{"id":x.id,"created":x.created} for x in s.query(Snapshot).filter_by(program=program).order_by(Snapshot.id.desc())]
@router.get("/snapshots/{sid}")
def snapshot(sid:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=s.get(Snapshot,sid)
    if not x:raise HTTPException(404)
    return x.evidence
@router.get("/snapshots/{sid}/pdf")
def snapshot_pdf(sid:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin");x=s.get(Snapshot,sid)
    if not x:raise HTTPException(404)
    import fitz
    import textwrap
    doc=fitz.open()
    fmt=lambda v:"No evidence" if v is None else f"{v:.2f}%"
    lines=["StudyOS | Outcome attainment report",f"Program #{x.program} | Snapshot #{x.id}",x.created,"",x.evidence["formula"],"","Program learning outcomes"]
    lines.extend(f'{p["code"]} v{p["version"]}: {fmt(p["attainment"])} | target {p["target"]}%' for p in x.evidence["plos"])
    lines+=["","Course learning outcomes"]
    lines.extend(f'Section #{c["section"]} | {c["code"]} v{c["version"]}: {fmt(c["attainment"])} | assessed {c["assessed_count"]}/{c["enrolled_count"]}' for c in x.evidence["clos"])
    wrapped=[z for line in lines for z in (textwrap.wrap(line,width=86) or [""])]
    for i in range(0,len(wrapped),44):
        page=doc.new_page(width=595,height=842);page.insert_text((42,50),"\n".join(wrapped[i:i+44]),fontsize=11,lineheight=1.45)
    raw=doc.tobytes();doc.close();return Response(raw,media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="obe-{sid}.pdf"'})
class CQIInput(BaseModel):
    section:int
    clo:int
    owner:int
    action:str=Field(min_length=1,max_length=2000)
    due:date
@router.post("/improvements")
def improvement(a:CQIInput,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section)
    if a.due<date.today():raise HTTPException(422,"Due date must not be in the past")
    owner=s.get(User,a.owner)
    if not owner or owner.role not in {"admin","instructor"} or (owner.role=="instructor" and not s.query(Membership).filter_by(section=a.section,user_id=owner.id).first()):raise HTTPException(422,"Invalid action owner")
    c=next((v for v in section_evidence(s,a.section) if v["id"]==a.clo),None)
    if not c or c["attainment"] is None or c["attainment"]>=c["cohort_target"]:raise HTTPException(422,"No below-target cohort evidence")
    x=Improvement(section=a.section,clo=a.clo,owner=a.owner,action=a.action,due=a.due.isoformat(),baseline=c);s.add(x);s.flush();audit(s,u,"cqi.open",{"id":x.id});s.commit();return {"id":x.id}
def cqi_pack(x):return {"id":x.id,"section":x.section,"clo":x.clo,"owner":x.owner,"action":x.action,"due":x.due,"state":x.state,"baseline":{k:v for k,v in x.baseline.items() if k!="students"},"followup":x.followup}
@router.get("/improvements/{section}")
def improvements(section:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,section);return [cqi_pack(x) for x in s.query(Improvement).filter_by(section=section)]
class CQITransition(BaseModel):
    state:str
    confirmed:bool=False
    note:str=Field(default="",max_length=2000)
    followup_clo:int|None=None
@router.post("/improvements/{iid}/transition")
def advance(iid:int,a:CQITransition,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");x=s.get(Improvement,iid)
    if not x:raise HTTPException(404)
    section_access(s,u,x.section)
    if u.role!="admin" and u.id!=x.owner:raise HTTPException(403,"Action owner required")
    if not a.confirmed or a.state not in {"open":["in_progress"],"in_progress":["review"],"review":["closed","in_progress"],"closed":[]}[x.state]:raise HTTPException(409,"Invalid confirmed transition")
    if a.state=="review":
        if not a.note.strip():raise HTTPException(422,"Follow-up evidence note required")
        c=next((v for v in section_evidence(s,x.section) if v["id"]==(a.followup_clo or x.clo)),None)
        if not c or c["attainment"] is None or c["code"]!=x.baseline["code"]:raise HTTPException(422,"Follow-up CLO evidence required")
        x.followup={"note":a.note,"evidence":{k:v for k,v in c.items() if k!="students"},"delta":c["attainment"]-x.baseline["attainment"],"at":stamp()}
    if a.state=="closed":require(u,"admin")
    x.state=a.state;audit(s,u,"cqi.transition",{"id":iid,"state":a.state});s.commit();return cqi_pack(x)
@router.get("/section/{section}/evidence")
def evidence(section:int,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,section);return section_evidence(s,section)
