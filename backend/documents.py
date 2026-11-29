"""Private raw files, version metadata, bounded background ingestion and scoped downloads."""
import os,hashlib,uuid
from pathlib import Path
from datetime import datetime,timezone
from fastapi import APIRouter,Depends,HTTPException,UploadFile,File,Form,BackgroundTasks
from fastapi.responses import FileResponse
from sqlalchemy import ForeignKey,String,Integer
from sqlalchemy.orm import Mapped,mapped_column,Session
from .db import Base,db,Session as DBSession,Record,Chunk
from .security import current,require,audit,scope
from .academic import Outcome
from .rag import ingest
router=APIRouter(prefix="/api/documents",tags=["Document lifecycle"])
MAX_BYTES=20*1024*1024
def root():
    p=Path(os.getenv("DOCUMENT_ROOT","uploads")).resolve();p.mkdir(parents=True,exist_ok=True);return p
def stamp():return datetime.now(timezone.utc).isoformat()
class StoredDocument(Base):
    __tablename__="stored_documents"
    id:Mapped[int]=mapped_column(ForeignKey("records.id"),primary_key=True)
    key:Mapped[str]=mapped_column(String(80),unique=True)
    filename:Mapped[str]=mapped_column(String(250))
    digest:Mapped[str]=mapped_column(String(64))
    version:Mapped[int]=mapped_column(Integer)
    previous:Mapped[int|None]=mapped_column(ForeignKey("stored_documents.id"),nullable=True)
    status:Mapped[str]=mapped_column(String(20),default="queued")
    error:Mapped[str|None]=mapped_column(String(300),nullable=True)
    count:Mapped[int]=mapped_column(Integer,default=0)
    created:Mapped[str]=mapped_column(String(40))
def process(rid):
    with DBSession() as s:
        x=s.query(StoredDocument).filter_by(id=rid).with_for_update().first()
        if not x or x.status!="queued":return
        x.status="processing";s.commit()
        try:
            doc=s.get(Record,rid);raw=(root()/x.key).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=x.digest:raise ValueError("File integrity check failed")
            s.query(Chunk).filter_by(document=rid).delete()
            count=ingest(s,doc,x.filename,raw)
            x.count=count;x.status="ready";x.error=None;s.commit()
        except Exception:
            s.rollback();x=s.get(StoredDocument,rid)
            if x:x.status="failed";x.error="Extraction or indexing failed. Check file format, model availability and server logs.";s.commit()
            import logging
            logging.getLogger(__name__).exception("Document indexing failed for id=%s",rid)
def visible(s,u,rid,teacher=False):
    x=s.get(Record,rid);f=s.get(StoredDocument,rid)
    if not x or not f or x.kind!="material":raise HTTPException(404)
    scope(s,u,x.section)
    if teacher:require(u,"admin","instructor")
    elif u.role=="student" and (x.state!="published" or f.status!="ready"):raise HTTPException(404)
    return x,f
def pack(x,f):return {"id":x.id,"title":f.filename,"version":f.version,"previous":f.previous,"state":x.state,"status":f.status,"chunks":f.count,"error":f.error,"clo_ids":x.data.get("clo_ids",[])}
@router.post("/upload/{section}",status_code=202)
def upload(section:int,background:BackgroundTasks,file:UploadFile=File(...),previous:int|None=Form(None),clo_ids:str=Form(""),u=Depends(current),s:Session=Depends(db)):
    require(u,"admin","instructor");scope(s,u,section)
    filename=(file.filename or "file").replace("\\","/").split("/")[-1][:250]
    if filename.rsplit(".",1)[-1].lower() not in {"pdf","pptx","docx","txt"}:raise HTTPException(422,"Unsupported file type")
    raw=file.file.read(MAX_BYTES+1)
    if not raw or len(raw)>MAX_BYTES:raise HTTPException(413,"File is empty or too large")
    try:ids=list(dict.fromkeys(int(i) for i in clo_ids.split(",") if i.strip()))
    except ValueError:raise HTTPException(422,"Invalid CLO IDs")
    for oid in ids:
        o=s.get(Outcome,oid)
        if not o or o.section!=section or not o.approved:raise HTTPException(422,"Only approved section CLOs allowed")
    version=1
    if previous:
        old,f=visible(s,u,previous,True)
        if old.section!=section:raise HTTPException(404)
        version=f.version+1
        if s.query(StoredDocument).filter_by(previous=previous).first():raise HTTPException(409,"Version already exists")
    key=uuid.uuid4().hex;path=root()/key
    path.write_bytes(raw)
    try:
        x=Record(kind="material",section=section,owner=u.id,state="draft",data={"title":filename,"clo_ids":ids,"version":version})
        s.add(x);s.flush();f=StoredDocument(id=x.id,key=key,filename=filename,digest=hashlib.sha256(raw).hexdigest(),version=version,previous=previous,created=stamp());s.add(f);audit(s,u,"document.queue",{"id":x.id});s.commit()
    except Exception:
        path.unlink(missing_ok=True);raise
    background.add_task(process,x.id);return pack(x,f)
@router.get("/section/{section}")
def documents(section:int,u=Depends(current),s:Session=Depends(db)):
    scope(s,u,section)
    rows=s.query(Record,StoredDocument).join(StoredDocument,StoredDocument.id==Record.id).filter(Record.section==section)
    return [pack(x,f) for x,f in rows if u.role!="student" or (x.state=="published" and f.status=="ready")]
@router.get("/{rid}/download")
def download(rid:int,u=Depends(current),s:Session=Depends(db)):
    x,f=visible(s,u,rid)
    path=root()/f.key
    if not path.is_file():raise HTTPException(404,"File unavailable")
    return FileResponse(path,filename=f.filename,media_type="application/octet-stream",headers={"X-Content-Type-Options":"nosniff"})
@router.post("/{rid}/retry")
def retry(rid:int,background:BackgroundTasks,u=Depends(current),s:Session=Depends(db)):
    x,f=visible(s,u,rid,True)
    if f.status!="failed":raise HTTPException(409,"Only failed jobs can retry")
    f.status="queued";f.error=None;audit(s,u,"document.retry",{"id":rid});s.commit();background.add_task(process,rid);return {"ok":True}
def publication_guard(s,x,state):
    f=s.get(StoredDocument,x.id)
    if not f or state!="published":return
    if f.status!="ready":raise HTTPException(409,"Document is not indexed")
    if s.query(StoredDocument).filter_by(previous=x.id,status="ready").first():
        # A newer ready draft is permitted; never republish a superseded published version.
        child=s.query(StoredDocument).filter_by(previous=x.id,status="ready").first()
        if s.get(Record,child.id).state=="published":raise HTTPException(409,"Newer version published")
    if f.previous:
        old=s.get(Record,f.previous)
        if old and old.section==x.section:old.state="archived"
