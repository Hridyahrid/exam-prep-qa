# ingest.py - reads your syllabus, notes and past question papers
# and saves them in two "notes boxes" (ChromaDB collections):
#   chunks    -> small pieces of syllabus + notes text (for answering)
#   questions -> every single question from the past papers (for counting repeats)
#
# File names MUST start with the subject code, for example:
#   docs/syllabus/CST401.pdf
#   docs/notes/CST401_module1.pdf
#   docs/papers/CST401_2023_DEC.pdf   <- subject_year_month
import os
import re
import csv
import chromadb
from pypdf import PdfReader

DOCS = "docs"
FOLDER_TYPES = {"syllabus": "syllabus", "notes": "notes", "papers": "question_paper"}

# KTU 2019 scheme: Q1-Q10 (Part A) and Q11-Q20 (Part B) cover 2 questions per module.
# Set to False if your university numbers questions differently.
KTU_MODULE_RULE = True

client = chromadb.PersistentClient(path="exam_db")


def open_collections():
    c = client.get_or_create_collection("chunks", metadata={"hnsw:space": "cosine"})
    q = client.get_or_create_collection("questions", metadata={"hnsw:space": "cosine"})
    return c, q


chunks, questions = open_collections()


def make_filter(**conditions):
    """Builds a ChromaDB 'where' filter, skipping empty values."""
    parts = []
    for key, value in conditions.items():
        if value is None or value == "":
            continue
        if isinstance(value, list):
            parts.append({key: {"$in": value}})
        else:
            parts.append({key: value})
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"$and": parts}


def parse_name(filename):
    """CST401_2023_DEC.pdf -> ('CST401', '2023 DEC')"""
    stem = os.path.splitext(filename)[0]
    parts = [p for p in re.split(r"[_\-\s]+", stem) if p]
    return parts[0].upper(), (" ".join(parts[1:]).upper() or "-")


def cut_into_pieces(text, size=800, overlap=100):
    pieces, start = [], 0
    while start < len(text):
        pieces.append(text[start:start + size])
        start += size - overlap
    return pieces


def read_pages(path):
    reader = PdfReader(path)
    return [(n, page.extract_text() or "") for n, page in enumerate(reader.pages, start=1)]


# ---------- Cutting a question paper into single questions ----------
Q_START = re.compile(r"^\s*(?:Q\.?\s*)?(\d{1,2})\s*[.)]?\s*(?:\(?([a-e])\))?\s+(?=\S)")
SUB_START = re.compile(r"^\s*\(?([a-e])\)\s+(?=\S)")
MODULE_LINE = re.compile(r"^\W*module\s*[-–:]?\s*([1-6]|vi|iv|v|i{1,3})\W*$", re.I)
MARKS_END = re.compile(r"\(?\s*(\d{1,2})\s*(?:marks?)?\s*\)?\s*$", re.I)
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}
SKIP = re.compile(r"(answer (all|any)|part\s*[ab]\b|reg\s*no|max\.?\s*marks|duration|page \d|^name)", re.I)


def split_questions(text):
    found, current = [], None
    qno, module, part = None, None, None

    def close():
        if current and len(current["text"]) >= 15:
            found.append(current)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.search(r"part\s*a\b", line, re.I):
            part = "A"
        elif re.search(r"part\s*b\b", line, re.I):
            part = "B"
        m = MODULE_LINE.match(line)
        if m:
            v = m.group(1).lower()
            module = int(v) if v.isdigit() else ROMAN[v]
            continue
        if line.upper() == "OR" or (SKIP.search(line) and len(line) < 60):
            continue
        if re.fullmatch(r"\(?\d{1,2}\)?", line):          # marks on their own line
            if current:
                current["marks"] = int(re.sub(r"\D", "", line))
            continue
        start, sub = Q_START.match(line), None
        if start:
            qno, sub = int(start.group(1)), start.group(2)
            line = line[start.end():]
        else:
            s = SUB_START.match(line)
            if s and qno:
                sub = s.group(1)
                line = line[s.end():]
        if start or sub:
            close()
            mod = module
            if KTU_MODULE_RULE and qno and qno <= 20:
                mod = ((qno - 1) % 10) // 2 + 1
            current = {"qno": qno, "sub": sub or "", "text": "", "marks": 0,
                       "module": mod or 0, "part": part or "-"}
        if current is None:
            continue
        mk = MARKS_END.search(line)
        if mk and 1 <= int(mk.group(1)) <= 20 and mk.start() > 0:
            current["marks"] = int(mk.group(1))
            line = line[:mk.start()]
        current["text"] = (current["text"] + " " + line).strip()
    close()
    return found


# ---------- Saving ----------
def add_text_pdf(path, doc_type):
    name = os.path.basename(path)
    subject, _ = parse_name(name)
    ids, docs, metas = [], [], []
    for page, text in read_pages(path):
        for i, piece in enumerate(cut_into_pieces(text)):
            if piece.strip():
                ids.append(f"{name}-p{page}-{i}")
                docs.append(piece)
                metas.append({"source": name, "page": page, "subject": subject, "doc_type": doc_type})
    if ids:
        chunks.upsert(ids=ids, documents=docs, metadatas=metas)
    print(f"  {doc_type:9} {name}: {len(ids)} pieces")
    return len(ids)


def add_paper(path, writer):
    name = os.path.basename(path)
    subject, exam = parse_name(name)
    full_text = "\n".join(text for _, text in read_pages(path))
    found = split_questions(full_text)
    ids, docs, metas = [], [], []
    for k, q in enumerate(found):
        ids.append(f"{name}-q{q['qno']}{q['sub']}-{k}")
        docs.append(q["text"])
        metas.append({"source": name, "subject": subject, "exam": exam, "qno": q["qno"] or 0,
                      "sub": q["sub"], "marks": q["marks"], "module": q["module"], "part": q["part"]})
        writer.writerow([name, exam, q["qno"], q["sub"], q["module"], q["marks"], q["text"]])
    if ids:
        questions.upsert(ids=ids, documents=docs, metadatas=metas)
    warn = "  <-- 0 questions! Scanned PDF? See README" if not ids else ""
    print(f"  paper     {name}: {len(ids)} questions{warn}")
    return len(ids)


def rebuild():
    """Deletes the old notes boxes and reads every PDF again."""
    global chunks, questions
    for col in ("chunks", "questions"):
        try:
            client.delete_collection(col)
        except Exception:
            pass
    chunks, questions = open_collections()
    with open("extracted_questions.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["file", "exam", "qno", "sub", "module", "marks", "question"])
        for folder, doc_type in FOLDER_TYPES.items():
            folder_path = os.path.join(DOCS, folder)
            if not os.path.isdir(folder_path):
                continue
            for file in sorted(os.listdir(folder_path)):
                if file.lower().endswith(".pdf"):
                    path = os.path.join(folder_path, file)
                    if doc_type == "question_paper":
                        add_paper(path, writer)
                    else:
                        add_text_pdf(path, doc_type)
    print(f"\nDone: {chunks.count()} text pieces, {questions.count()} past questions.")
    print("Open extracted_questions.csv to check the questions were cut correctly.")


if __name__ == "__main__":
    rebuild()