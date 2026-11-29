import csv,io
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel,Field
from sqlalchemy.orm import Session
from .db import db,Record
from .security import current,require,audit
from .academic import section_access,gradebook,attainment,attendance_report
router=APIRouter(prefix="/api/reports",tags=["Reports"])
@router.get("/{section}/{report}.csv")
def export(section:int,report:str,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,section)
    if report=="gradebook":
        rows=gradebook(section,u,s);fields=["student","total"]
    elif report=="attendance":
        rows=attendance_report(section,u,s);fields=["day","student","status"]
    elif report=="attainment":
        result=attainment(section,u,s);fields=["clo","version","threshold","student","value"]
        rows=[{"clo":o["clo"],"version":o["version"],"threshold":o["threshold"],**student} for o in result["clos"] for student in o["students"]]
    else:raise HTTPException(404)
    buf=io.StringIO();writer=csv.DictWriter(buf,fieldnames=fields,extrasaction="ignore");writer.writeheader()
    for row in rows:
        writer.writerow({k:("'"+v if isinstance(v,str) and v.startswith(("=","+","-","@","\t","\r")) else v) for k,v in row.items()})
    audit(s,u,"report.export",{"section":section,"report":report});s.commit()
    return StreamingResponse(iter([buf.getvalue()]),media_type="text/csv",headers={"Content-Disposition":f'attachment; filename="{report}-{section}.csv"'})

class CQI(BaseModel):
    section:int
    clo:str
    action:str=Field(min_length=1,max_length=2000)
    due:str=Field(min_length=10,max_length=30)
@router.post("/cqi")
def create_cqi(a:CQI,u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");section_access(s,u,a.section)
    result=attainment(a.section,u,s)
    matches=[x for x in result["clos"] if x["clo"]==a.clo and x["course_attainment"] is not None and x["course_attainment"]<x["threshold"]]
    if not matches:raise HTTPException(422,"No below-target CLO evidence")
    x=Record(kind="cqi",section=a.section,owner=u.id,state="draft",data={"title":a.clo+" improvement","action":a.action,"due":a.due,"evidence":matches,"status":"open"})
    s.add(x);s.flush();audit(s,u,"cqi.create",{"id":x.id});s.commit();return {"id":x.id}
