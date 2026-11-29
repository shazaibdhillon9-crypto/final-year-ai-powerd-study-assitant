import os
os.environ["DATABASE_URL"]="sqlite://"
os.environ["JWT_SECRET"]="test-secret-not-for-production-123456789"
os.environ["ADMIN_PASSWORD"]="test-password-123"
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from backend import db
from backend import main
from backend.db import Base,User,Record,Membership
from backend.security import ph,token

def test_assessment_and_isolation(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session=sessionmaker(bind=engine,expire_on_commit=False)
    def dependency():
        with Session() as s: yield s
    main.app.dependency_overrides[db.db]=dependency
    monkeypatch.setattr(main,"initialize",lambda:None)
    monkeypatch.setattr(main,"DBSession",Session)
    with Session() as s:
        users=[User(email=f"{r}{i}@test.local",role=r,password=ph.hash("test-password-123")) for i,r in enumerate(["admin","instructor","student","student"])]
        s.add_all(users);s.flush()
        sec=Record(kind="section",section=0,owner=users[0].id,state="published",data={"title":"AI"})
        s.add(sec);s.flush()
        for u in users[1:3]:s.add(Membership(user_id=u.id,section=sec.id))
        s.commit()
        headers=[{"Authorization":"Bearer "+token(u)} for u in users];section=sec.id
    try:
        with TestClient(main.app) as c:
            data={"section":section,"title":"Quiz","kind":"quiz","due":"2099-01-01T00:00:00Z","weight":20,"items":[{"prompt":"2+2?","maximum":5,"options":["3","4"],"correct":1}]}
            a=c.post("/api/academic/activities",json=data,headers=headers[1]);assert a.status_code==200,a.text
            aid=a.json()["id"]
            assert c.post(f"/api/academic/activities/{aid}/publish",json={"confirmed":False},headers=headers[1]).status_code==409
            assert c.post(f"/api/academic/activities/{aid}/publish",json={"confirmed":True},headers=headers[1]).status_code==200
            assert c.get(f"/api/academic/activities/{section}",headers=headers[3]).status_code==403
            assert "correct" not in c.get(f"/api/academic/activities/{section}",headers=headers[2]).json()[0]["items"][0]
            assert c.post(f"/api/academic/activities/{aid}/submit",json={"responses":[1]},headers=headers[2]).status_code==200
            assert c.post(f"/api/academic/activities/{aid}/submit",json={"responses":[1]},headers=headers[2]).status_code==409
            assert c.get(f"/api/academic/activities/{aid}/submissions",headers=headers[2]).json()[0]["scores"] is None
            assert c.post("/api/agent/run",json={"section":section,"tool":"draft_quiz"},headers=headers[2]).status_code==403
    finally: main.app.dependency_overrides.clear()
