"""Explicit tool registry; model output never executes a write."""
import json, os
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from .db import db, Record
from .security import current, require, audit
from .academic import section_access, gradebook, attainment, attendance_report
from .rag import answer
router=APIRouter(prefix="/api/agent",tags=["Governed assistant"])

class Request(BaseModel):
    section:int
    tool:str
    prompt:str=Field(default="",max_length=4000)

@router.post("/run")
def run(a:Request,u=Depends(current),s:Session=Depends(db)):
    section_access(s,u,a.section)
    if a.tool=="grades": result=gradebook(a.section,u,s)
    elif a.tool=="attendance": result=attendance_report(a.section,u,s)
    elif a.tool=="outcomes": result=attainment(a.section,u,s)
    elif a.tool=="ask": result=answer(s,a.section,a.prompt)
    elif a.tool in {"summary","flashcards","practice","study_plan","draft_quiz","draft_announcement","draft_assignment"}:
        if a.tool.startswith("draft_"): require(u,"admin","instructor")
        else: require(u,"student")
        instruction={"summary":"Summarize the selected topic","flashcards":"Create question and answer flashcards","practice":"Create a practice quiz with answers","study_plan":"Create an evidence-based study plan","draft_quiz":"Draft a quiz with answers","draft_announcement":"Draft an announcement","draft_assignment":"Draft an assignment"}[a.tool]
        result=answer(s,a.section,instruction+": "+a.prompt)
        if not result["abstained"]:
            kind={"draft_quiz":"quiz","draft_announcement":"announcement","draft_assignment":"assignment"}.get(a.tool,a.tool)
            if kind=="summary":kind="study_plan"
            x=Record(kind=kind,section=a.section,owner=u.id,state="draft" if a.tool.startswith("draft_") else "published",data={"title":a.tool,"text":result["answer"],"citations":result["citations"]})
            s.add(x);s.flush();result["record_id"]=x.id
    else: raise HTTPException(422,"Unregistered tool")
    audit(s,u,"agent.run",{"tool":a.tool,"section":a.section});s.commit();return result
