# 📚 Exam Prep Q&A — Syllabus & Past Paper Assistant

This is your Day 2 **Ask My Notes** app, upgraded for exam preparation. Same four parts you already know (React table → FastAPI waiter → ChromaDB shelf → Groq chef), plus three new ideas:

1. **Two shelves instead of one.** `chunks` holds syllabus + notes text. `questions` holds every single past-paper question, tagged with exam, module and marks.
2. **A router agent.** A small, fast model reads your question and picks a tool: *repeat*, *papers*, *syllabus* or *answer*. This is the dynamic model selection idea from Day 3: cheap model for sorting, big model for writing answers.
3. **Python does the counting.** “Which topics repeat most?” is answered by code that groups similar questions and counts the exams, so the numbers are exact. The AI is never asked to count.

```
exam-qa/
├── backend/
│   ├── docs/
│   │   ├── syllabus/   ← CST401.pdf
│   │   ├── notes/      ← CST401_module1.pdf, CST401_textbook.pdf
│   │   └── papers/     ← CST401_2023_DEC.pdf, CST401_2024_MAY.pdf …
│   ├── .env            ← your Groq key (copy from .env.example)
│   ├── requirements.txt
│   ├── ingest.py       ← reads PDFs, cuts papers into questions
│   ├── analysis.py     ← finds repeated questions (exact counting)
│   └── main.py         ← router agent + tools + endpoints
└── frontend/src/
    ├── App.jsx         ← chat page with subject picker and quick buttons
    └── App.css
```

---

## Step 1 · Make the backend

Copy the `backend` folder from this project somewhere simple (e.g. `C:\dev\exam-qa\backend`, not inside OneDrive). Open a terminal inside `backend`:

```bash
# Windows
python -m venv venv
venv\Scripts\activate
# Mac / Linux
python3.12 -m venv venv
source venv/bin/activate

pip install -r requirements.txt
```

Copy `.env.example` → rename the copy to `.env` → paste your Groq key (same key from Day 2 works).

**Check:** `python -c "import fastapi, chromadb, groq, pypdf; print('All good!')"`

## Step 2 · Add your PDFs (the most important step)

Name every file **starting with the subject code**, using underscores:

| Folder | Put here | Example name |
|---|---|---|
| `docs/syllabus` | Official syllabus of the subject | `CST401.pdf` |
| `docs/notes` | Module notes / textbook chapters | `CST401_module3.pdf` |
| `docs/papers` | One previous-year paper per file | `CST401_2023_DEC.pdf` |

Why notes matter: a syllabus only *lists* topics. To get real answers for viva, the app needs notes that *explain* them. Without notes, answers will say “Not found”, which is the honest result.

**Scanned papers:** many KTU papers online are photos of pages. Test: can you select and copy text in the PDF? If not, make it searchable first: upload to Google Drive → right-click → *Open with Google Docs* → *File → Download → PDF*, or use `ocrmypdf` on Linux.

## Step 3 · Read the PDFs into the shelves

```bash
python ingest.py
```

You should see something like:

```
  syllabus  CST401.pdf: 12 pieces
  notes     CST401_module1.pdf: 40 pieces
  paper     CST401_2023_DEC.pdf: 34 questions
Done: 52 text pieces, 34 past questions.
```

The first run downloads a small “meaning” model (1–2 minutes). Run this command again every time you add or change PDFs; it rebuilds from scratch.

## Step 4 · Check the questions were cut correctly ✅

Open `extracted_questions.csv` (Excel or VS Code). Each row should be one question with its number, module and marks. This step is what makes the app accurate, so spend 5 minutes here.

| You see | Fix |
|---|---|
| 0 questions for a paper | It's scanned. See Step 2. |
| Two questions stuck in one row | The PDF has odd line breaks. Usually fine for counting; if many, tell your AI helper: *“In split_questions in ingest.py, this text is not splitting: …”* |
| Wrong module numbers | Your university isn't KTU 2019 style. Set `KTU_MODULE_RULE = False` in `ingest.py`; the code then uses “Module 1” headings in the paper. |

## Step 5 · Start the backend

```bash
uvicorn main:app --reload
```

Open http://localhost:8000 → you should see `{"status":"running","pieces":…,"questions":…}`.
Test without the front end at http://localhost:8000/docs → **POST /ask** → Try it out:

```json
{"question": "Which topics repeat most?", "subject": "CST401"}
```

## Step 6 · Make the front end

Open a **second** terminal in the project folder (next to `backend`):

```bash
npm create vite@latest frontend -- --template react
cd frontend
npm install
npm install react-markdown remark-gfm
```

Replace `frontend/src/App.jsx` and `frontend/src/App.css` with the files from this project. Empty `index.css` (same as Day 2). Then:

```bash
npm run dev
```

Open http://localhost:5173. `react-markdown` is new: it turns the AI's Markdown (headings, tables, bold) into a neat answer, which is what makes the replies look structured.

## Step 7 · Try these questions

| Ask | Route chosen | What happens |
|---|---|---|
| Which topics repeat most? | repeat | Table: question · times asked · which exams · module · marks, plus marks per module |
| Which Module 3 questions repeat most? | repeat | Same, only Module 3 |
| Show past questions on heuristic search | papers | Matching past questions, sorted by exam |
| What topics are in Module 2? | syllabus | Module-wise topic list copied from the syllabus |
| Explain A* search for 7 marks | answer | Structured answer + viva quick answer + follow-up questions + “Asked before in …” |
| Give me viva questions on Module 4 | answer | Viva questions grounded in your notes |

The small purple badge under each reply shows the route and model used, which is handy to show in your demo/viva.

---

## How each part keeps answers accurate

- **Counting is code, not AI.** `analysis.py` turns each question into a meaning-vector and groups questions that are at least 78% alike (`SAME_QUESTION = 0.78`). A repeat means asked in 2+ *different* exams. If unrelated questions get grouped, raise it to 0.85; if obvious repeats are missed, lower it to 0.72.
- **Answers use only your PDFs.** The prompt in `main.py` forbids anything outside the context and makes the AI cite `[file p.N]` after each point.
- **Marks-aware length.** Before answering, the app checks past papers. If the question was asked for 3 marks it writes 4–6 points; for 7+ marks, 8–12 points.
- **Temperature 0.2** keeps answers calm and factual; the router uses 0.
- Module weightage counts both choices of an OR question, so read it as *relative* importance, not exact exam marks.

## Common problems

| You see | Do this |
|---|---|
| `model_not_found` / `decommissioned` | Put a current name from console.groq.com/docs/models in `.env` (`FAST_MODEL`, `SMART_MODEL`) and restart uvicorn |
| Subject dropdown empty | Backend not running, or you ran `npm run dev` before `ingest.py`. Refresh the page. |
| Every answer is “Not found” | No notes for that topic in `docs/notes`, or wrong subject selected |
| “No question was repeated” | Fewer than 2 papers for that subject, or papers are scanned |
| Rate limit / 429 | Free Groq limit. Wait a minute. |
| Changed a PDF but answers didn't change | Stop uvicorn, run `python ingest.py`, start uvicorn again |

## Next steps (from your Day 3 agent toolkit)

1. **Upload button** — reuse the Day 2 bonus `/upload` code, saving into the right folder by type, then call `ingest.rebuild()`.
2. **Serper web search** — only as a clearly labelled fallback (“🌐 From the web, not your notes”), never mixed into grounded answers.
3. **LangChain** — swap the `route()` function for a LangChain tool-calling agent; the four `tool_…` functions become its tools unchanged.
4. **AutoGen** — a “Quiz master” agent that asks you a past question and an “Examiner” agent that grades your answer against your notes.
5. **Mock paper generator** — pick the top repeated questions per module and lay them out in your university's paper pattern.
