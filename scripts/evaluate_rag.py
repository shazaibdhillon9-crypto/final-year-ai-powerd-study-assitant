"""Run with python -m scripts.evaluate_rag gold.jsonl results.json.
Gold records: section, question, answerable, sources [{document,page}], reference_answer.
Requires a trusted local evaluation operator and approved, published course material.
"""
import argparse,json,time,statistics,math
from pathlib import Path
from backend.db import Session
from backend.rag import retrieve,answer

def evaluate(rows):
    report={}
    for baseline in (True,False):
        results=[]
        with Session() as s:
            for row in rows:
                start=time.perf_counter()
                retrieved=retrieve(s,row["section"],row["question"],baseline)
                response=answer(s,row["section"],row["question"],baseline)
                elapsed=time.perf_counter()-start
                gold={(x["document"],str(x["page"])) for x in row["sources"]}
                top={(c.source,c.page) for c,_ in retrieved[:5]}
                cited={(c["document"],str(c["page"])) for c in response["citations"]}
                results.append({"question":row["question"],"section":row["section"],"reference_answer":row["reference_answer"],"answer":response["answer"],"citations":response["citations"],"recall_at_5":len(gold&top)/len(gold) if gold else None,"source_match_precision":len(gold&cited)/len(cited) if cited else None,"abstention_correct":response["abstained"]!=row["answerable"],"latency_seconds_including_separate_retrieval":elapsed,"grounded_correctness":None})
        def mean(key):
            values=[x[key] for x in results if x[key] is not None]
            return statistics.mean(values) if values else None
        lat=sorted(x["latency_seconds_including_separate_retrieval"] for x in results)
        report["baseline" if baseline else "hybrid"]={"count":len(results),"recall_at_5":mean("recall_at_5"),"source_match_precision_proxy":mean("source_match_precision"),"abstention_accuracy":mean("abstention_correct"),"p95_seconds_including_separate_retrieval":lat[math.ceil(.95*len(lat))-1],"grounded_correctness":None,"results":results}
    return report
def main():
    p=argparse.ArgumentParser();p.add_argument("gold");p.add_argument("output");a=p.parse_args()
    rows=[json.loads(line) for line in Path(a.gold).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows: raise SystemExit("Gold set empty")
    Path(a.output).write_text(json.dumps(evaluate(rows),indent=2),encoding="utf-8")
if __name__=="__main__":main()
