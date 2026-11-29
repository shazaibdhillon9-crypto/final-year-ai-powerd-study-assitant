from types import SimpleNamespace
from backend import agent,rag

def test_claim_validation():
    rows=[(SimpleNamespace(id=1,body="A binary search requires sorted input."),5)]
    p={"claims":[{"text":"Binary search requires sorted input.","sources":[{"id":1,"quote":"binary search requires sorted input"}]}]}
    assert rag.validate_claims(p,rows)
    p["claims"][0]["sources"][0]["id"]=2
    assert not rag.validate_claims(p,rows)
    p["claims"][0]["sources"][0]={"id":1,"quote":"invented evidence"}
    assert not rag.validate_claims(p,rows)
    assert list(rag.windows(list(range(10)),5,2))==[list(range(5)),list(range(3,8)),list(range(6,10))]

def test_planner_protected_tool_denied(monkeypatch):
    monkeypatch.setattr(agent,"llm_json",lambda *args:{"steps":[{"tool":"publish_announcement","prompt":"publish"}]})
    assert agent.plan(SimpleNamespace(role="student"),"test",[])==[("ask","test")]
    assert agent.plan(SimpleNamespace(role="instructor"),"test",[])==[("ask","test")]

def test_bounded_read_plan(monkeypatch):
    monkeypatch.setattr(agent,"llm_json",lambda *args:{"steps":[{"tool":"grades","prompt":""},{"tool":"deadlines","prompt":""}]})
    assert agent.plan(SimpleNamespace(role="student"),"test",[])==[("grades",""),("deadlines","")]
