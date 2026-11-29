import os
os.environ.setdefault("DATABASE_URL","sqlite://")
os.environ.setdefault("JWT_SECRET","test-secret-not-for-production-123456789")
os.environ.setdefault("ADMIN_PASSWORD","test-password-123")
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from backend import db,main
from backend.db import Base,User,Membership
from backend.security import ph,token
from backend.academic import Activity,Submission

def test_linked_outcome_evidence_and_permissions(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session=sessionmaker(bind=engine,expire_on_commit=False)
    def dependency():
        with Session() as s:yield s
    main.app.dependency_overrides[db.db]=dependency
    monkeypatch.setattr(main,"initialize",lambda:None)
    monkeypatch.setattr(main,"DBSession",Session)
    with Session() as s:
        us=[User(email=f"obe{i}@test.local",role=r,password=ph.hash("test-password-123")) for i,r in enumerate(["admin","instructor","student","student"])]
        s.add_all(us);s.commit()
        h=[{"Authorization":"Bearer "+token(x)} for x in us];uids=[x.id for x in us]
    try:
        with TestClient(main.app) as c:
            def post(path,data,who=0):
                response=c.post(path,json=data,headers=h[who]);assert response.status_code==200,response.text;return response.json()
            parent=None
            for kind in ("program","semester","course","section"):
                x=post("/api/lms/catalog",{"kind":kind,"title":kind,"code":kind,"parent_id":parent});parent=x["id"]
                if kind=="program":program=parent
            section=parent
            for uid in uids[1:3]:post("/api/enrollments",{"user_id":uid,"section":section,"confirmed":True})
            p=post("/api/obe/plos",{"program":program,"code":"PLO1","description":"Apply knowledge","version":1,"target":60})
            clo={"section":section,"code":"CLO1","description":"Solve problems","bloom":"apply","version":1,"threshold":60,"mapping":[{"plo_id":p["id"],"plo":"PLO1","weight":2}]}
            assert c.post("/api/academic/outcomes",json=clo,headers=h[1]).status_code==422
            post(f'/api/obe/plos/{p["id"]}/approve',{"confirmed":True})
            o=post("/api/academic/outcomes",clo,1)
            post(f'/api/academic/outcomes/{o["id"]}/approve',{"confirmed":True})
            with Session() as s:
                a=Activity(section=section,title="Fixture",kind="assignment",due="2020-01-01T00:00:00+00:00",weight=100,items=[{"prompt":"A","maximum":10,"clo":o["id"],"contribution":2},{"prompt":"B","maximum":10,"clo":o["id"],"contribution":1}],state="published",released=True)
                s.add(a);s.flush();s.add(Submission(activity=a.id,student=uids[2],responses=["a","b"],scores=[8,4],submitted="2020-01-01T00:00:00+00:00"));s.commit()
            path=f"/api/obe/program/{program}/attainment"
            result=c.get(path,headers=h[0]).json()
            assert abs(result["clos"][0]["students"][0]["value"]-2000/30)<1e-8
            assert result["plos"][0]["attainment"]==100
            assert c.get(path,headers=h[2]).status_code==403
            assert c.get(f"/api/lms/workspace/{section}",headers=h[3]).status_code==403
            sid=post(f"/api/obe/program/{program}/snapshots",{"confirmed":True})["id"]
            assert c.get(f"/api/obe/snapshots/{sid}",headers=h[0]).json()["plos"][0]["attainment"]==100
            assert c.get(f"/api/obe/snapshots/{sid}",headers=h[2]).status_code==403
            m=post("/api/lms/content",{"section":section,"kind":"announcement","title":"Class notice"},1)
            post(f'/api/records/{m["id"]}/state',{"state":"published","confirmed":True},1)
            assert c.get(f"/api/lms/workspace/{section}",headers=h[2]).json()["unread"]==1
            post(f'/api/lms/read/{m["id"]}',{},2)
            assert c.get(f"/api/lms/workspace/{section}",headers=h[2]).json()["unread"]==0
    finally:main.app.dependency_overrides.clear()
