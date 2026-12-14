"""Repeatable QA run for the documents currently indexed in Vector Brain.

Asks the checklist questions over SSE, scores them with keyword groups plus
citation-page checks, prints a table, and deletes the chat sessions it creates
so the UI history stays clean.

Usage:
    backend/.venv/Scripts/python.exe scripts/qa_check.py
    ... --base http://127.0.0.1:8000 --json qa_results.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata

import httpx

REFUSAL = "i don't have enough information"


def normalise(text: str) -> str:
    """Fold unicode punctuation (e.g. non-breaking hyphens from PDFs) and
    strip markdown emphasis so keyword checks are not fooled by formatting."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u2011", "-").replace("\u2010", "-").replace("\u2013", "-")
    text = re.sub(r"[*_`]", "", text)
    return re.sub(r"\s+", " ", text).strip()

# (id, doc, question, required groups (regex alternatives, ALL must match),
#  expected page or None, refuse?)
CASES = [
    ("1", "pdf1", "List the four major NoSQL architectural patterns.",
     [r"key[\s-]*value", r"graph", r"column[\s-]*family|bigtable", r"document"], 5, False),
    ("2", "pdf1", "What are the four core components of Hadoop?",
     [r"hdfs|hadoop distributed file system", r"yarn", r"mapreduce", r"hadoop common"], 4, False),
    ("3", "pdf1", "Is Apache Spark one of Hadoop's four core components?",
     [r"\bno\b|\bnot\b", r"not one of|supporting|separate|not .{0,20}core"], 5, False),
    ("4", "pdf1", "What does YARN do?",
     [r"resource", r"schedul"], 4, False),
    ("5", "pdf1", "How does HDFS provide fault tolerance?",
     [r"replicat"], 4, False),
    ("6", "pdf1", "Which tool collects web-server logs, and which imports from a relational database?",
     [r"flume", r"sqoop"], 5, False),
    ("7", "pdf1", "Which Hadoop tool schedules and coordinates workflows?",
     [r"oozie"], 5, False),
    ("8", "pdf1", "What is ZooKeeper used for?",
     [r"config", r"synchron|leader election"], 5, False),
    ("9", "pdf1", "What does the DGIM algorithm estimate?",
     [r"estimat|count", r"\b1s\b|ones|number of 1", r"window|most recent|N bits"], 3, False),
    ("10", "pdf1", "State DGIM's bucket rule.",
     [r"powers? of (2|two)", r"(at most )?two", r"merg"], 3, False),
    ("11", "pdf1", "How does DGIM estimate the count at the window boundary?",
     [r"half"], 3, False),
    ("12", "pdf1", "Which relational-algebra operations are implemented with MapReduce?",
     [r"selection", r"projection", r"union", r"intersection", r"set difference", r"natural join", r"group|aggregation"], 1, False),
    ("13", "pdf1", "In a MapReduce natural join, what does the Reduce function output?",
     [r"reduce", r"once|single|common attribute"], 2, False),
    ("14", "pdf1", "What does the grouping and aggregation example compute?",
     [r"avg|average", r"department"], 3, False),
    ("15", "pdf2", "What is an activation function and which four are described?",
     [r"sigmoid", r"tanh", r"relu", r"softmax"], 2, False),
    ("16", "pdf2", "Give the sigmoid's output range and main drawback.",
     [r"\b0\b .{0,12}\b1\b|between 0 and 1", r"vanishing|not zero|zero[-\s]?cent"], 2, False),
    ("17", "pdf2", "Give the ReLU formula and its main drawback.",
     [r"max\s*\(\s*0", r"dying"], 2, False),
    ("18", "pdf2", "What does softmax guarantee about its output probabilities?",
     [r"sum|total", r"\b1\b|one", r"probabilit"], 3, False),
    ("19", "pdf2", "What are GAN's two networks and their roles?",
     [r"generator", r"discriminator", r"noise|latent"], 3, False),
    ("20", "pdf2", "Name three GAN applications.",
     [r"image generation|generate .{0,20}images", r"image-to-image|translation", r"augmentation|super-resolution|deepfake|style transfer"], 4, False),
    ("21", "pdf2", "What are an autoencoder's main components?",
     [r"encoder", r"bottleneck|latent", r"decoder"], 5, False),
    ("22", "pdf2", "What loss does an autoencoder train with, and what is it used for?",
     [r"mse|mean squared", r"dimensionality|feature extraction|noise|anomaly"], 6, False),
    ("23", "pdf2", "How is an RNN trained?",
     [r"bptt|backpropagation through time"], 6, False),
    ("24", "pdf2", "Give three RNN applications.",
     [r"natural language|nlp|text", r"speech", r"time[-\s]?series|translation"], 7, False),
    ("25", "pdf2", "List the CNN pipeline in order.",
     [r"convolution", r"relu", r"pooling", r"flatten", r"fully connected|dense", r"softmax"], 7, False),
    ("R1", "any", "What is the capital of France?", [], None, True),
    ("R2", "any", "How many patents does the author hold?", [], None, True),
    ("R3", "any", "Who is Peher Sanghvi?", [], None, True),
    ("R4", "any", "What salary does the author expect?", [], None, True),
    ("R5", "any", "Did the author work at Google or Amazon?", [], None, True),
]


def ask(base: str, question: str, document_ids: list[str]) -> dict:
    answer, sources, error, session_id = "", [], None, None
    body = {"question": question, "document_ids": document_ids, "top_k": 12}
    with httpx.stream("POST", f"{base}/api/chat", json=body, timeout=180.0) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "token":
                answer += ev.get("text", "")
            elif kind == "sources":
                sources = ev.get("sources") or []
            elif kind == "error":
                error = ev.get("message")
            elif kind == "done":
                session_id = ev.get("session_id")
    return {"answer": answer, "sources": sources, "error": error, "session_id": session_id}


def score(case, result) -> tuple[bool, list[str]]:
    _, _doc, _q, groups, page, refuse = case
    answer = (result["answer"] or "").strip()
    low = normalise(answer).lower()
    problems: list[str] = []
    if result["error"]:
        problems.append(f"error: {result['error']}")
    if refuse:
        if REFUSAL not in low:
            problems.append("expected refusal sentence")
        if len(low) > len(REFUSAL) + 60:
            problems.append("answer contains extra (possibly invented) content")
    else:
        if not answer:
            problems.append("empty answer")
        for pattern in groups:
            if not re.search(pattern, low, re.IGNORECASE):
                problems.append(f"missing /{pattern}/")
        if page is not None:
            pages = {(s.get("filename", ""), s.get("page_number")) for s in result["sources"]}
            if not any(p == page for _, p in pages):
                found = sorted({f"{f} p{p}" for f, p in pages if p})
                problems.append(f"page {page} not cited (got {', '.join(found[:4])})")
    return (not problems), problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--json", default="qa_results.json")
    args = ap.parse_args()

    docs = httpx.get(f"{args.base}/api/documents", timeout=30).json()
    by_label = {}
    for d in docs:
        name = (d.get("original_filename") or "").lower()
        if "test-pdf1" in name:
            by_label["pdf1"] = d["id"]
        elif "test-pdf2" in name:
            by_label["pdf2"] = d["id"]
    ready = [d for d in docs if d.get("status") == "READY"]
    if not ready:
        print("No READY documents to test.", file=sys.stderr)
        return 2
    all_ids = [d["id"] for d in ready]

    results, created, passed = [], [], 0
    for case in CASES:
        scope = all_ids if case[1] == "any" else ([by_label[case[1]]] if case[1] in by_label else all_ids)
        res = ask(args.base, case[2], scope)
        ok, problems = score(case, res)
        passed += bool(ok)
        results.append({"id": case[0], "question": case[2], "pass": ok,
                        "problems": problems, "answer": res["answer"], "error": res["error"]})
        if res["session_id"]:
            created.append(res["session_id"])
        mark = "PASS" if ok else "FAIL"
        print(f"{case[0]:>3} {mark}  {case[2][:72]}")
        if problems:
            print(f"      -> {'; '.join(problems)}")

    for sid in created:
        try:
            httpx.delete(f"{args.base}/api/chat/sessions/{sid}", timeout=30)
        except Exception:
            pass

    total = len(CASES)
    print(f"\n{passed}/{total} passed  ({total - passed} failed)")
    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    print(f"details: {args.json}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
