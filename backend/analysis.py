# analysis.py - finds questions that repeat across past papers.
# Python does the counting (exact), the AI never guesses the numbers.
from collections import Counter
import numpy as np
import ingest

# How alike two questions must be to count as "the same question" (0 to 1).
# Too many different questions grouped together? Raise it (0.85).
# Obvious repeats not grouped?                    Lower it (0.72).
SAME_QUESTION = 0.78


def repeated_questions(subject=None, module=None, top=12):
    data = ingest.questions.get(
        where=ingest.make_filter(subject=subject, module=module),
        include=["embeddings", "documents", "metadatas"],
    )
    if len(data["ids"]) == 0:
        return [], 0

    vectors = np.array(data["embeddings"], dtype=float)
    vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    # Put each question into the group whose first question it matches best
    groups = []
    for i in range(len(vectors)):
        best, best_score = None, 0.0
        for g in groups:
            score = float(vectors[i] @ vectors[g[0]])
            if score > best_score:
                best, best_score = g, score
        if best is not None and best_score >= SAME_QUESTION:
            best.append(i)
        else:
            groups.append([i])

    papers = {m["exam"] for m in data["metadatas"]}
    rows = []
    for g in groups:
        metas = [data["metadatas"][i] for i in g]
        exams = sorted({m["exam"] for m in metas})
        if len(exams) < 2:          # asked in only one paper -> not a repeat
            continue
        modules = Counter(m["module"] for m in metas if m["module"])
        rows.append({
            "question": data["documents"][g[0]],
            "times": len(exams),
            "exams": exams,
            "module": modules.most_common(1)[0][0] if modules else "-",
            "marks": sorted({m["marks"] for m in metas if m["marks"]}),
            "subject": metas[0]["subject"],
        })
    rows.sort(key=lambda r: (r["times"], max(r["marks"] or [0])), reverse=True)
    return rows[:top], len(papers)


def module_weightage(subject=None):
    """Total marks asked from each module, added over all papers."""
    data = ingest.questions.get(where=ingest.make_filter(subject=subject), include=["metadatas"])
    totals = Counter()
    for m in data["metadatas"]:
        if m["module"]:
            totals[m["module"]] += m["marks"] or 0
    return sorted(totals.items())
