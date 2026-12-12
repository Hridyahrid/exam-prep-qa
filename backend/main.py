# main.py - the backend. One small "router agent" decides which tool to use:
#   repeat     -> count repeated questions (Python, exact)
#   papers     -> list matching past questions
#   syllabus   -> answer from syllabus PDFs
#   study_plan -> build a day-by-day study to-do checklist from syllabus + past papers
#   answer     -> exam/viva answer from notes + syllabus, with past-paper info
import os
import csv
import json
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from groq import Groq
import ingest
from analysis import repeated_questions, module_weightage

load_dotenv()
ai = Groq(api_key=os.getenv("GROQ_API_KEY"))
FAST_MODEL = os.getenv("FAST_MODEL", "openai/gpt-oss-20b")
SMART_MODEL = os.getenv("SMART_MODEL", "openai/gpt-oss-120b")

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Question(BaseModel):
    question: str
    subject: str | None = None


def chat(model, prompt, temperature=0.2, as_json=False):
    extra = {"response_format": {"type": "json_object"}} if as_json else {}
    reply = ai.chat.completions.create(
        model=model, messages=[{"role": "user", "content": prompt}],
        temperature=temperature, **extra)
    return reply.choices[0].message.content


# ---------- 1. The router agent ----------
ROUTER_PROMPT = """Sort a student's exam-prep question into ONE route.
- repeat: which topics/questions repeat, are most asked, important, frequent, weightage
- papers: list or show questions asked in past papers (by module, year or topic)
- syllabus: what is in the syllabus, a module's topics, outcomes, textbooks
- study_plan: create a study plan, to-do list, checklist, revision schedule, timetable, how many days to prepare, exam roadmap
- answer: explain, define, compare, solve, answer a question, viva preparation
If the question names a module number, give it, else null.
Reply ONLY with JSON: {"route": "answer", "module": null}
Question: """


def route(question):
    try:
        data = json.loads(chat(FAST_MODEL, ROUTER_PROMPT + question, 0, as_json=True))
        valid = {"repeat", "papers", "syllabus", "study_plan", "answer"}
        r = data.get("route") if data.get("route") in valid else "answer"
        m = str(data.get("module") or "")
        return r, int(m) if m.isdigit() else None
    except Exception:
        return "answer", None


# ---------- 2. The tools ----------
def clean(text, n=170):
    text = " ".join(text.split()).replace("|", "/")
    return text if len(text) <= n else text[:n] + "…"


def tool_repeat(subject, module):
    rows, n_papers = repeated_questions(subject, module)
    scope = f" — Module {module}" if module else ""
    if n_papers == 0:
        return "No past question papers found for this subject. Add PDFs to `docs/papers` and run `python ingest.py`.", []
    if not rows:
        return f"No question was repeated across the {n_papers} papers{scope}. Try asking for module weightage instead.", []
    out = [f"## Most repeated questions{scope}",
           f"Counted across **{n_papers} past papers** (a repeat = asked in 2 or more different exams).\n",
           "| # | Question | Times | Exams | Module | Marks |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        marks = ", ".join(map(str, r["marks"])) or "-"
        out.append(f"| {i} | {clean(r['question'])} | **{r['times']}** | {', '.join(r['exams'])} | {r['module']} | {marks} |")
    if not module:
        weights = module_weightage(subject)
        if weights:
            out += ["\n### Marks asked per module (all papers added)", "| Module | Total marks |", "|---|---|"]
            out += [f"| {m} | {t} |" for m, t in weights]
    out.append("\n*Study the top rows first. Ask me “explain question 1” for a full answer.*")
    return "\n".join(out), []


def tool_papers(question, subject, module):
    res = ingest.questions.query(query_texts=[question], n_results=15,
                                 where=ingest.make_filter(subject=subject, module=module))
    docs, metas = res["documents"][0], res["metadatas"][0]
    if not docs:
        return "No matching past questions found.", []
    items = sorted(zip(docs, metas), key=lambda x: x[1]["exam"])
    out = ["## Past questions found", "| Exam | Q.No | Module | Marks | Question |", "|---|---|---|---|---|"]
    for d, m in items:
        out.append(f"| {m['exam']} | {m['qno']}{m['sub']} | {m['module'] or '-'} | {m['marks'] or '-'} | {clean(d, 220)} |")
    return "\n".join(out), [{"source": m["source"], "page": "-"} for _, m in items]


ANSWER_PROMPT = """You are an exam-prep tutor for a university engineering student.
Use ONLY the context blocks below. Each block starts with a tag like [file p.3].

Rules:
1. If the context does not contain the answer, reply only:
   "Not found in your uploaded syllabus/notes."
2. Never invent facts, formulas, page numbers or examples that are not in the context.
3. Put the tag of the block you used after each point, e.g. [CST401_notes.pdf p.12].
4. Answer length: {length}
5. Use this Markdown structure:
## <short title>
**Key idea:** one or two lines.
### Answer
Numbered points, written the way a good exam answer is written.
### Example / diagram
Only if the context has one; otherwise leave this section out.
### Viva quick answer
Two sentences the student can say aloud.
### Possible follow-up viva questions
Three short questions.

Past exam history of this question:
{history}

Context:
{context}

Student question: {question}"""

GENERAL_FALLBACK_PROMPT = """You are an exam-prep tutor for a university engineering student.
The student asked a question that was not covered in their uploaded notes, so answer using accurate general engineering/academic knowledge.
Answer length: {length}

Use this Markdown structure:
## <short title>
**Key idea:** one or two lines.
### Answer
Numbered points, written the way a good exam answer is written.
### Viva quick answer
Two sentences the student can say aloud.
### Possible follow-up viva questions
Three short questions.

Student question: {question}"""

SYLLABUS_PROMPT = """Answer using ONLY the syllabus text below. Each block starts with a tag like [file p.2].
Group topics by module with Markdown headings and bullet points. Copy topic names exactly as written.
Put the tag after each module. If the syllabus text does not cover it, reply only: "Not found in the uploaded syllabus."

Syllabus text:
{context}

Student question: {question}"""

STUDY_PLAN_PROMPT = """You are an academic study planner for a KTU university engineering student.
Build a practical, actionable day-by-day study to-do checklist using the student's actual syllabus topics, past-paper module weightage, and most-repeated questions below.

Rules:
1. If the student mentions a specific number of days (e.g., "5 days", "1 week", "3 days") or hours per day, strictly match that timeframe. Otherwise, default to a 7-day exam revision plan.
2. Prioritize modules with higher past-paper mark weightage and allocate extra tasks to the most-repeated questions.
3. Reserve the final day for a full mock-paper practice test and viva quick-revision.
4. Format EVERY actionable study item as a Markdown task checkbox starting with `- [ ] ` under `### Day X: <Focus>` headings so the student can check them off. Example:
   ### Day 1: Module 2 (High Weightage — 34 Marks)
   - [ ] Revise core concepts: <syllabus topic 1>, <syllabus topic 2>
   - [ ] Practice repeated question: "<top repeated question>"
   - [ ] Review 3-mark short definitions for Module 2
5. At the end, add a `### Exam Strategy Tips` section with 3 short bullet points.

Past-paper module weightage:
{weightage}

Top repeated past-paper questions:
{repeats}

Syllabus topics from uploaded PDFs:
{syllabus_context}

Student request: {question}"""


def find_context(question, subject, doc_types, n):
    res = ingest.chunks.query(query_texts=[question], n_results=n,
                              where=ingest.make_filter(subject=subject, doc_type=doc_types))
    docs, metas = res["documents"][0], res["metadatas"][0]
    context = "\n\n".join(f"[{m['source']} p.{m['page']}]\n{d}" for d, m in zip(docs, metas))
    return context, [{"source": m["source"], "page": m["page"]} for m in metas]


def past_history(question, subject):
    """Similar past questions, so the answer knows how many marks it usually carries."""
    if ingest.questions.count() == 0:
        return "No past papers loaded.", 0
    res = ingest.questions.query(query_texts=[question], n_results=5,
                                 where=ingest.make_filter(subject=subject))
    lines, top_marks = [], 0
    for d, m, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        if dist <= 0.30:
            lines.append(f"- {m['exam']}, Q{m['qno']}{m['sub']}, {m['marks'] or '?'} marks: {clean(d, 120)}")
            top_marks = max(top_marks, m["marks"] or 0)
    return ("\n".join(lines) or "Not asked before in the loaded papers."), top_marks


def tool_answer(question, subject):
    context, sources = find_context(question, subject, ["notes", "syllabus"], 6)
    history, marks = past_history(question, subject)
    if marks and marks <= 4:
        length = f"short, 4-6 points (usually asked for {marks} marks)."
    elif marks:
        length = f"detailed, 8-12 points (usually asked for {marks} marks)."
    else:
        length = "medium, 6-8 points."

    answer = chat(SMART_MODEL, ANSWER_PROMPT.format(length=length, history=history,
                                                    context=context, question=question))

    if "not found in your uploaded syllabus/notes" in answer.lower() or not context.strip():
        fallback = chat(SMART_MODEL, GENERAL_FALLBACK_PROMPT.format(length=length, question=question))
        answer = "⚠️ **Not found in your uploaded syllabus/notes.** Answered using general knowledge:\n\n" + fallback
        sources = []

    if history.startswith("-"):
        answer += "\n\n---\n**Asked before in:**\n" + history
    return answer, sources


def tool_syllabus(question, subject):
    context, sources = find_context(question, subject, ["syllabus"], 5)
    answer = chat(SMART_MODEL, SYLLABUS_PROMPT.format(context=context, question=question))
    if "not found in the uploaded syllabus" in answer.lower() or not context.strip():
        fallback = chat(SMART_MODEL, GENERAL_FALLBACK_PROMPT.format(length="medium, 6-8 points.", question=question))
        return "⚠️ **Not found in the uploaded syllabus.** Answered using general knowledge:\n\n" + fallback, []
    return answer, sources


def tool_study_plan(question, subject):
    syllabus_context, sources = find_context("Module 1 Module 2 Module 3 Module 4 Module 5 topics", subject, ["syllabus"], 8)
    if not syllabus_context.strip():
        syllabus_context = "No syllabus PDF uploaded yet. Organize the plan across Modules 1 to 5 based on the past-paper data below."

    weights = module_weightage(subject)
    weight_text = "\n".join(f"- Module {m}: {t} total marks asked" for m, t in weights) or "No past-paper weightage data available."

    rows, _ = repeated_questions(subject, None)
    repeat_lines = [
        f"- [Module {r['module']}] (Asked {r['times']}x): {clean(r['question'], 140)}"
        for r in rows[:10]
    ]
    repeat_text = "\n".join(repeat_lines) or "No repeated questions data available."

    plan = chat(
        SMART_MODEL,
        STUDY_PLAN_PROMPT.format(
            weightage=weight_text,
            repeats=repeat_text,
            syllabus_context=syllabus_context,
            question=question,
        ),
        temperature=0.3,
    )
    return plan, sources


# ---------- 3. The doors (endpoints) ----------
@app.get("/")
def home():
    return {"status": "running", "pieces": ingest.chunks.count(), "questions": ingest.questions.count()}


@app.get("/subjects")
def subjects():
    names = {m["subject"] for m in ingest.chunks.get(include=["metadatas"])["metadatas"]}
    names |= {m["subject"] for m in ingest.questions.get(include=["metadatas"])["metadatas"]}
    return {"subjects": sorted(names)}


@app.post("/upload")
async def upload_pdf(
    file: UploadFile = File(...),
    category: str = Form("notes")
):
    cat = category if category in {"notes", "syllabus", "papers"} else "notes"
    folder = os.path.join("docs", cat)
    os.makedirs(folder, exist_ok=True)
    save_path = os.path.join(folder, file.filename)

    with open(save_path, "wb") as buffer:
        while chunk := await file.read(1024 * 1024):
            buffer.write(chunk)

    if cat == "papers":
        with open("extracted_questions.csv", "a", newline="", encoding="utf-8") as f:
            ingest.add_paper(save_path, csv.writer(f))
    else:
        ingest.add_text_pdf(save_path, ingest.FOLDER_TYPES[cat])

    return {
        "message": f"Uploaded {file.filename} to {cat} and indexed!",
        "pieces": ingest.chunks.count(),
        "questions": ingest.questions.count(),
    }


@app.post("/ask")
def ask(q: Question):
    r, module = route(q.question)
    if r == "repeat":
        answer, sources = tool_repeat(q.subject, module)
        model = "Python counting (no AI)"
    elif r == "papers":
        answer, sources = tool_papers(q.question, q.subject, module)
        model = "search only (no AI)"
    elif r == "syllabus":
        answer, sources = tool_syllabus(q.question, q.subject)
        model = SMART_MODEL
    elif r == "study_plan":
        answer, sources = tool_study_plan(q.question, q.subject)
        model = SMART_MODEL
    else:
        answer, sources = tool_answer(q.question, q.subject)
        model = SMART_MODEL
    return {"answer": answer, "sources": sources, "route": r, "model": model, "router": FAST_MODEL}