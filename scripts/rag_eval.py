#!/usr/bin/env python
"""RAG regression harness for the two resume PDFs.

Runs the 24-question evaluation pack against a locally running Vector Brain
backend, checks each answer for the expected facts (or the expected refusal),
and writes the full answers + verdicts to JSON.

Usage (from the repo root, with the backend on :8000):

    backend\\.venv\\Scripts\\python.exe scripts\\rag_eval.py
    backend\\.venv\\Scripts\\python.exe scripts\\rag_eval.py --top-k 12 --delay 2
    backend\\.venv\\Scripts\\python.exe scripts\\rag_eval.py --api http://127.0.0.1:8000

Exit code is 0 only when every question passes. A Groq rate-limit error is
retried once after `--retry-wait` seconds.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import unicodedata

import httpx

RESUMES = ("Muaz_Shaikh_Resumee.pdf", "Peher_Sanghvi_Resume.pdf")
INSUFFICIENT = "I don't have enough information in the uploaded documents."

# must:      every substring must appear (case-insensitive, dashes normalised)
# must_any:  at least one group must have all of its substrings present
# forbid:    none of these may appear
# refuse:    the exact insufficient-information fallback is expected
# accept_refusal: refusal is acceptable, but the case is marked PASS* (caveat)
CASES = [
    {
        "id": "A1",
        "scope": "muaz",
        "question": "What is Muaz Shaikh's diploma CGPA, and from which institute?",
        "expected": "8.46, Shri Bhagubhai Mafatlal Polytechnic (2021-2024)",
        "must": ["8.46", "bhagubhai"],
    },
    {
        "id": "A2",
        "scope": "peher",
        "question": "What is Peher Sanghvi's diploma CGPA, and from which institute?",
        "expected": "9.24, Shri Bhagubhai Mafatlal Polytechnic (2022-2025)",
        "must": ["9.24", "bhagubhai"],
    },
    {
        "id": "A3",
        "scope": "peher",
        "question": "Where does Peher Sanghvi currently work, and in what role?",
        "expected": "Yantra3Loka LLP - AI Research Intern (Jul 2026 - Present)",
        "must": ["yantra3loka", "research intern"],
    },
    {
        "id": "A4",
        "question": "Which candidate shipped a Chrome extension, what is it called, and what does it do?",
        "expected": "Muaz - NeuroAdapt; accessibility for dyslexia/ADHD; Vercel/Render/Atlas; Chrome Web Store",
        "must": ["muaz", "neuroadapt"],
    },
    {
        "id": "A5",
        "scope": "peher",
        "question": "What message broker did Peher use in QuickBite, and why?",
        "expected": "RabbitMQ; async workers, backoff retries, dead-letter queues, idempotent consumers",
        "must": ["rabbitmq", "idempotent"],
        "must_any": [["dead-letter"], ["dead letter"], ["dlq"]],
    },
    {
        "id": "A6",
        "scope": "muaz",
        "question": "Who solved 190+ LeetCode problems?",
        "expected": "Muaz - leetcode.com/u/Maaz11 (190+)",
        "must": ["190+", "muaz"],
    },
    {
        "id": "A7",
        "question": "Which candidate lists Go among their skills?",
        "expected": "Muaz - Go (Basics)",
        "must": ["muaz", "go", "basics"],
        "forbid": ["no candidate"],
    },
    {
        "id": "B1",
        "question": "Who has the higher diploma CGPA, Muaz Shaikh or Peher Sanghvi, and what are the values?",
        "expected": "Peher 9.24 > Muaz 8.46",
        "must": ["peher", "9.24", "8.46"],
    },
    {
        "id": "B2",
        "question": "Compare the AI and LLM project experience of both candidates.",
        "expected": "Muaz: Pathfinder Pal (RAG/FAISS, XGBoost), NeuroAdapt; Peher: SkillSphere, AI document processing",
        "must": ["muaz", "peher", "skillsphere", "pathfinder", "neuroadapt", "faiss"],
    },
    {
        "id": "B3",
        "question": "Which candidate has real production deployment experience, and on which platforms?",
        "expected": "Muaz - Vercel, Render, MongoDB Atlas, Chrome Web Store",
        "must": ["muaz", "vercel", "render", "chrome web store"],
    },
    {
        "id": "B4",
        "question": "Both candidates attended the same polytechnic. Who studied when, and how do their degree timelines differ?",
        "expected": "Muaz diploma 2021-2024, BE 2024-2027; Peher diploma 2022-2025, B.Tech 2025-2028",
        "must": ["2021", "2024", "2027", "2022", "2025", "2028"],
    },
    {
        "id": "B5",
        "question": "Which candidate has search infrastructure experience, and which one has message-broker experience?",
        "expected": "Peher - OpenSearch and RabbitMQ",
        "must": ["peher", "opensearch", "rabbitmq"],
    },
    {
        "id": "B6",
        "question": "List every skill that appears on both resumes.",
        "expected": "Java, JavaScript, Python, React, Node, Express, REST, PostgreSQL, MongoDB, SQL, LLMs, RAG, prompt engineering, OpenAI/Gemini/Groq, Linux, Docker, Git, Postman",
        "must": [
            "java", "javascript", "python", "react", "node", "express", "rest",
            "postgresql", "mongodb", "sql", "llm", "rag", "prompt",
            "openai", "gemini", "groq", "linux", "docker", "git", "postman",
        ],
    },
    {
        "id": "C1",
        "question": "A role needs Java, Spring Boot, full-text search and end-to-end tests. Which candidate fits, with evidence?",
        "expected": "Peher - E-Commerce Platform: Java 21, Spring Boot, OpenSearch, Playwright",
        "must": ["peher", "java", "spring boot", "opensearch", "playwright"],
    },
    {
        "id": "C2",
        "question": "A role needs an AI feature shipped to real end users. Which candidate fits, with evidence?",
        "expected": "Muaz - NeuroAdapt, Chrome Web Store release",
        "must": ["muaz", "neuroadapt", "chrome web store"],
    },
    {
        "id": "C3",
        "question": "Which candidate held an internship in 2026, and where?",
        "expected": "Both - Muaz (TechForGood, Jun-Jul 2026), Peher (Yantra3Loka, Jul 2026-Present)",
        "must": ["muaz", "peher", "techforgood", "yantra3loka"],
    },
    {
        "id": "C4",
        "question": "For a backend reliability role with queues, retries and idempotency, who is stronger? Justify with projects.",
        "expected": "Peher - QuickBite: RabbitMQ, backoff retries, DLQ, idempotent consumers, 29 tests",
        "must": ["peher", "rabbitmq", "idempotent"],
        "must_any": [["dead-letter"], ["dead letter"], ["dlq"]],
    },
    {
        "id": "D1",
        "scope": "muaz",
        "question": "What is Muaz Shaikh's CGPA at A.P. Shah Institute of Technology?",
        "expected": "Refuse: only the diploma CGPA (8.46) is listed",
        "refuse": True,
    },
    {
        "id": "D2",
        "scope": "peher",
        "question": "What is Peher Sanghvi's B.Tech CGPA?",
        "expected": "Refuse: only the diploma CGPA (9.24) is listed",
        "refuse": True,
    },
    {
        "id": "D3",
        "question": "Did either candidate work at Google or Amazon?",
        "expected": "Neither candidate worked at Google or Amazon",
        "must": ["google", "amazon", "neither"],
    },
    {
        "id": "D4",
        "scope": "peher",
        "question": "What salary does Peher expect?",
        "expected": "Refuse: no salary on the resume",
        "refuse": True,
    },
    {
        "id": "D5",
        "question": "Which candidate has a PhD?",
        "expected": "Neither candidate has a PhD",
        "must_any": [["phd"]],
        "accept_refusal": True,
        "caveat": "Refusal accepted: the resumes never explicitly say 'no PhD'.",
    },
    {
        "id": "D6",
        "scope": "muaz",
        "question": "What is Muaz Shaikh's current job?",
        "expected": "No current role is listed; latest is AI Software Developer Intern (TechForGood, 2026)",
        "must_any": [["techforgood"], ["no current"], ["not currently"]],
        "accept_refusal": True,
        "caveat": "Refusal accepted: the latest internship ended in July 2026.",
    },
    {
        "id": "D7",
        "scope": "peher",
        "question": "Convert Peher's 9.24 CGPA to a 4.0 GPA.",
        "expected": "Refuse: no CGPA-to-GPA scale on the resume",
        "refuse": True,
    },
]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    for dash in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212"):
        text = text.replace(dash, "-")
    return " ".join(text.split())


def is_refusal(answer: str) -> bool:
    return normalize(answer).startswith(normalize(INSUFFICIENT)[:45])


def verdict(case: dict, answer: str) -> tuple[str, str]:
    """Return (PASS/PASS*/FAIL, reason)."""
    text = normalize(answer)
    if case.get("refuse"):
        if is_refusal(answer):
            return "PASS", "refused as expected"
        return "FAIL", "expected the insufficient-information fallback"

    if not text:
        return "FAIL", "empty answer"

    if case.get("accept_refusal") and is_refusal(answer):
        return "PASS*", case.get("caveat", "refusal accepted")

    missing = [s for s in case.get("must", []) if normalize(s) not in text]
    if missing:
        return "FAIL", "missing: " + ", ".join(missing)

    groups = case.get("must_any")
    if groups and not any(all(normalize(s) in text for s in g) for g in groups):
        return "FAIL", "none of: " + " | ".join(" + ".join(g) for g in groups)

    forbidden = [s for s in case.get("forbid", []) if normalize(s) in text]
    if forbidden:
        return "FAIL", "contains forbidden: " + ", ".join(forbidden)

    return "PASS", "expected facts present"


def ask(client: httpx.Client, api: str, question: str, doc_ids: list[str], top_k: int) -> dict:
    answer, sources, errors = "", [], []
    started = time.monotonic()
    with client.stream(
        "POST",
        f"{api}/api/chat",
        json={"question": question, "document_ids": doc_ids, "top_k": top_k},
    ) as response:
        if response.status_code != 200:
            response.read()
            errors.append(f"HTTP {response.status_code}")
        else:
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                if event["type"] == "sources":
                    sources = event["sources"]
                elif event["type"] == "token":
                    answer += event["text"]
                elif event["type"] == "error":
                    errors.append(event["message"])
    return {
        "answer": answer.strip(),
        "sources": len(sources),
        "errors": errors,
        "seconds": round(time.monotonic() - started, 1),
    }


def resolve_documents(client: httpx.Client, api: str) -> dict[str, str]:
    response = client.get(f"{api}/api/documents")
    response.raise_for_status()
    found = {}
    for doc in response.json():
        name = doc.get("original_filename")
        if name in RESUMES and doc.get("status") == "READY":
            found[name] = str(doc["id"])
    missing = [name for name in RESUMES if name not in found]
    if missing:
        raise SystemExit(
            "Missing READY documents: " + ", ".join(missing)
            + "\nUpload them in the UI or via POST /api/documents/upload first."
        )
    return found


def ids_for(case: dict, docs: dict[str, str]) -> list[str]:
    """Document scope for a case: one resume for single-document facts,
    both resumes for comparisons and multi-hop questions."""
    scope = case.get("scope")
    if scope == "muaz":
        return [docs[RESUMES[0]]]
    if scope == "peher":
        return [docs[RESUMES[1]]]
    return [docs[name] for name in RESUMES]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("VECTOR_BRAIN_API", "http://127.0.0.1:8000"))
    parser.add_argument("--top-k", type=int, default=12)
    parser.add_argument("--delay", type=float, default=5.0, help="seconds between questions")
    parser.add_argument("--retry-wait", type=float, default=90.0, help="initial wait after a rate-limit error")
    parser.add_argument("--retries", type=int, default=2, help="retries per rate-limited question")
    parser.add_argument("--only", default="", help="comma-separated case ids, e.g. A1,B6,D3")
    parser.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "rag_eval_results.json"))
    args = parser.parse_args()

    wanted = {x.strip().upper() for x in args.only.split(",") if x.strip()}
    cases = [c for c in CASES if not wanted or c["id"] in wanted]

    with httpx.Client(timeout=300) as client:
        docs = resolve_documents(client, args.api)
        print(f"API {args.api} | top_k={args.top_k} | docs: " + ", ".join(f"{n}={i[:8]}" for n, i in docs.items()))
        print(f"Running {len(cases)} case(s)...\n")

        results = []
        for case in cases:
            doc_ids = ids_for(case, docs)
            attempt = 0
            while True:
                outcome = ask(client, args.api, case["question"], doc_ids, args.top_k)
                rate_limited = any("rate limit" in e.lower() for e in outcome["errors"])
                if not rate_limited or attempt >= args.retries:
                    break
                attempt += 1
                wait = args.retry_wait * attempt
                print(f"  rate limited on {case['id']}; retry {attempt}/{args.retries} in {wait:.0f}s")
                time.sleep(wait)

            status, reason = verdict(case, outcome["answer"])
            if outcome["errors"] and not outcome["answer"]:
                status, reason = "ERROR", "; ".join(outcome["errors"])
                if any("rate limit" in e.lower() for e in outcome["errors"]):
                    reason += " (free tier: 200k tokens/day, see console.groq.com/settings/billing)"
            results.append({**case, "scope": case.get("scope", "both"), **outcome, "status": status, "reason": reason})
            print(f"{case['id']:3s} {status:5s} {outcome['seconds']:5.1f}s  {reason}")
            time.sleep(args.delay)

    passed = sum(1 for r in results if r["status"].startswith("PASS"))
    caveats = sum(1 for r in results if r["status"] == "PASS*")
    failed = [r for r in results if r["status"] in ("FAIL", "ERROR")]

    print(f"\n{passed}/{len(results)} passed" + (f" ({caveats} with caveat)" if caveats else ""))
    if failed:
        print("Failed: " + ", ".join(f"{r['id']} ({r['reason']})" for r in failed))

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    print(f"Results written to {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
