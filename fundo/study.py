"""Study generators: ZIMSEC school-based project PDF, AI Notebook (revision notes), mock exam + marking scheme, quiz questions.

Everything goes through llm.complete (Agnes, key-pooled). Long documents are written section by section in parallel
(3 at a time) with one retry each, so a 6-stage project takes about as long as the slowest 2 stages, not the sum.
"""
import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from settings import DATA_DIR

from . import llm, media, pdf, theme

DATA = Path(__file__).parent / "data"
OUT = DATA_DIR / "generated"
PAPERS: dict = json.loads((DATA / "paper_structures.json").read_text(encoding="utf-8"))

# ---- levels --------------------------------------------------------------------------------------------------------
LEVELS = [  # (key, label, grades)
    ("primary", "Primary (Grade 1-7)", [f"Grade {i}" for i in range(1, 8)]),
    ("olevel", "O Level (Form 1-4)", [f"Form {i}" for i in range(1, 5)]),
    ("alevel", "A Level (Form 5-6)", ["Form 5", "Form 6"]),
]
LEVEL_LABEL = {k: lab for k, lab, _ in LEVELS}


def level_rules(grade: str) -> tuple[str, str, str]:
    """-> (complexity, calculations, scope) for a grade/form label, following the original Fundo rules."""
    n = int(re.search(r"\d+", grade or "3").group())
    form = "form" in (grade or "").lower()
    if not form and n <= 4:
        return ("VERY SIMPLE: Grade 1-4. Short sentences, everyday words, familiar home and school examples (sadza, borehole, school garden). Activities doable with cheap or free items.",
                "Only counting, simple measuring and + - x /. Show each step in words a child can follow. No algebra.", "school")
    if not form:
        return ("SIMPLE: Grade 5-7. Clear language, practical school-based investigations, local Zimbabwean examples.",
                "Simple measurements (cm, ml, kg), tally charts, basic arithmetic with units, shown step by step.", "school")
    if n <= 2:
        return ("BASIC: Form 1-2. Concrete real-world topics, no jargon, school experiments a 13-15 year old can do.",
                "Basic formulas and step-by-step calculations with real values and units.", "school")
    if n <= 4:
        return ("INTERMEDIATE: Form 3-4 (ZIMSEC O Level standard). Analytical, local Zimbabwean context.",
                "Worked numerical examples, correct formulas, data tables, every step shown.", "community")
    return ("ADVANCED: Form 5-6 (A Level). Research-based, higher-order analysis, precise terminology.",
            "Full derivations in numbered steps with real values, correct units and analytical commentary.", "community")


def _out(prefix: str, ext: str = "pdf") -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    return OUT / f"{prefix}_{uuid.uuid4().hex[:8]}.{ext}"


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40] or "file"


def _parallel(jobs: list, workers: int = 3) -> list:
    """Run callables concurrently; each is retried once. Raises the first failure."""
    def run(fn):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            return fn()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(run, jobs))


# ---- project ---------------------------------------------------------------------------------------------------------
FMT = ("STRICT FORMATTING: plain text only (no markdown symbols like # ** __ |). Lists use the bullet character •. Full sentences, at least 3 per "
       "paragraph. No greetings, sign-offs or commentary; content only.")
STAGES = [
    ("STAGE 1: PROBLEM IDENTIFICATION", 5, """1.1 Description of the Problem
[4-5 sentences: a real, specific problem for the school/community tied to the subject; who is affected, where, why it matters]

1.2 Brief Statement of Intent
[2-3 sentences: what the project will investigate or create using named syllabus concepts]

1.3 Project Specifications / Parameters
1. [parameter tied to the syllabus]
2. [parameter]
3. [parameter]
4. [parameter]"""),
    ("STAGE 2: INVESTIGATION OF RELATED IDEAS", 10, """Related Idea 1: [a real existing method/approach, from the syllabus or real practice]
Description: [3-4 sentences]
• Strength: [one phrase]
• Challenge: [one phrase]
• Relevance to our problem: [one phrase]

Related Idea 2: [...same structure...]

Related Idea 3: [...same structure...]

Summary of Stage 2
[3 sentences on what was learnt and how it guides Stage 3]"""),
    ("STAGE 3: GENERATION OF IDEAS / POSSIBLE SOLUTIONS", 10, """Possible Solution 1: [a student-designed solution applying a named syllabus concept]
Description: [3-4 sentences]
How it works: [2-3 sentences with a small worked calculation or example where the subject allows]
• Advantages: [two phrases]
• Disadvantages: [two phrases]

Possible Solution 2: [...same structure, different from Solution 1...]

Possible Solution 3: [...same structure...]

Summary of Stage 3
[2-3 sentences comparing the three solutions]"""),
    ("STAGE 4: DEVELOPMENT / REFINEMENT OF CHOSEN IDEA", 10, """4.1 Chosen Solution
[Name the best solution from Stage 3 and confirm in 2-3 sentences]

4.2 Justification
[4-5 sentences with at least 2 specific reasons based on Stage 3]

4.3 Refinement and Development Steps
1. [step with real values/materials/units where relevant]
2. [step]
3. [step]
4. [step]
5. [step]

4.4 Resources and Costs
• [item and realistic local cost or effort]
• [item]
• [item]

4.5 Reflection
[2-3 sentences on how the idea improved since Stage 3]"""),
    ("STAGE 5: PRESENTATION OF THE FINAL SOLUTION", 10, """5.1 Final Solution Overview
[4-5 sentences describing the final solution clearly]

5.2 How the Solution Was Presented
[3-4 sentences: poster/chart/demonstration/model and what it shows]

5.3 Key Results or Findings
• [result with figures or observations]
• [result]
• [result]

5.4 Conclusion of Stage 5
[3-4 sentences describing how the presentation addresses the Stage 1 problem]"""),
    ("STAGE 6: EVALUATION AND RECOMMENDATIONS", 5, """6.1 Evaluation
[5-6 sentences comparing the outcome to the Stage 1 statement of intent: what was achieved, the evidence, what fell short]

6.2 Strengths and Weaknesses
• Strength: [phrase]
• Strength: [phrase]
• Weakness: [phrase]
• Weakness: [phrase]

6.3 Recommendations
1. [actionable recommendation, 1 sentence]
2. [recommendation]
3. [recommendation]
4. [recommendation]"""),
]


def _ctx(subject: str, grade: str, topic: str, school: str) -> str:
    cx, calc, scope = level_rules(grade)
    school = school or "the student's school"
    where = (f"school-based: the problem and ALL solutions are set inside the school environment at {school}" if scope == "school"
             else f"community-based: the problem and ALL solutions are grounded in the local community around {school}")
    return (f"Subject: {subject}{' | Topic: ' + topic if topic else ''} | Level: {grade} | {cx}\nWorked examples: {calc}\nProject scope: {where}.\n"
            f"CRITICAL: solutions must use specific named {subject} syllabus topics as the core mechanism, not generic life-skills advice. "
            f"Use ZIMSEC Heritage-Based Curriculum wording. Zimbabwe uses Forms 1-6; never say Grade 8-12.")


def project_pdf(student: dict, subject: str, topic: str = "", on_progress=None) -> Path:
    """Full ZIMSEC HBC school-based project (50 marks) as a branded PDF. `student` = user row (name, school, grade...)."""
    grade = student.get("grade") or "Form 3"
    ctx = _ctx(subject, grade, topic, student.get("school", ""))
    system = "You are an expert ZIMSEC teacher writing a model school-based project. " + FMT

    pre_prompt = (f"{ctx}\n\nWrite the cover section EXACTLY in this format, nothing else:\n\n"
                  "PROJECT TITLE: [broad real problem title in ZIMSEC style, e.g. 'Water Pollution and Community Health'; no quotes]\n\n"
                  "SYLLABUS TOPICS\n• [topic]\n• [topic]\n• [topic]\n• [topic]\n\n"
                  "PROJECT OBJECTIVE\n[3-4 sentences]\n\nPROJECT DESCRIPTION\n[4-5 sentences]")
    jobs = [lambda: llm.complete(system, pre_prompt)] + [
        (lambda h=h, f=f: llm.complete(system, f"{ctx}\n\nWrite ONLY this stage, following EXACTLY this format and heading names:\n\n{h} ({m} Marks)\n\n{f}"))
        for h, m, f in STAGES]
    done = {"n": 0}

    def wrap(fn):
        def inner():
            r = fn()
            done["n"] += 1
            if on_progress:
                on_progress(f"📝 Writing your project… {done['n']}/{len(jobs)} parts done")
            return r
        return inner

    parts = _parallel([wrap(j) for j in jobs], workers=3)
    pre, stages = parts[0], parts[1:]
    m = re.search(r"PROJECT TITLE:\s*(.+)", pre)
    title = (m.group(1).strip().strip('"') if m else f"{subject} School-Based Project")[:120]
    poster = None
    try:
        poster = media.generate_image(f"A clean, colourful educational project poster for students in Zimbabwe titled '{title}'. Simple icons, "
                                      f"school/community theme, subject {subject}. No small text.")
    except Exception as e:  # noqa: BLE001 - the poster is a bonus, never fail the project over it
        print(f"[project] poster skipped: {e}")
    body = [("", _pre_to_md(pre))] + [(h.title() if False else h, _plain_to_md(txt)) for (h, _, _), txt in zip(STAGES, stages)]
    meta = [f"Student: {student.get('name') or '__________'}", f"School: {student.get('school') or '__________'}", f"Subject: {subject}   ·   Level: {grade}",
            "Total: 50 marks"]
    out = _out(f"Project_{_slug(subject)}")
    pdf.build(out, title, "ZIMSEC Heritage-Based Curriculum · School-Based Project", meta, body,
              cover_note="Ministry of Primary and Secondary Education — Republic of Zimbabwe · Heritage-Based Curriculum · School-Based Assessment · 50 Marks",
              cover_image=poster)
    return out


def _pre_to_md(t: str) -> str:
    t = re.sub(r"^PROJECT TITLE:\s*(.+)$", r"## Project: \1", t, flags=re.M)
    return re.sub(r"^(SYLLABUS TOPICS|PROJECT OBJECTIVE|PROJECT DESCRIPTION)\s*$", r"### \1", t, flags=re.M)


def _plain_to_md(t: str) -> str:
    t = re.sub(r"^(STAGE \d:.*)$", "", t, flags=re.M)                              # the heading is added by the builder
    t = re.sub(r"^(\d\.\d[ \t]+[A-Z][^\n]*)$", r"### \1", t, flags=re.M)           # 1.1 Description of the Problem
    t = re.sub(r"^((?:Related Idea|Possible Solution) \d:[^\n]*)$", r"### \1", t, flags=re.M)
    t = re.sub(r"^(Summary of Stage \d)\s*$", r"### \1", t, flags=re.M)
    return t.strip()


# ---- notebook --------------------------------------------------------------------------------------------------------
def notebook_pdf(student: dict, board: str, subject: str, topic: str) -> Path:
    grade = student.get("grade") or "Form 4"
    system = (f"You are an expert {board} {subject} teacher writing exam-focused revision notes. Zimbabwe uses Forms 1-6. "
              "Use markdown headings (##, ###), bullet lists, small tables, worked examples and exam tips. Be accurate and concise; no filler.")
    outline = llm.complete(system, f"List 5 to 7 section titles (one per line, no numbering, no extra text) for revision notes on '{topic}' in {subject} "
                           f"({board}, {grade}). Order them logically.", fast=True)
    titles = [re.sub(r"^[\d.\-•*\s]+", "", ln).strip() for ln in outline.splitlines() if ln.strip()][:7] or [topic]
    jobs = [(lambda t=t: llm.complete(system, f"Write the notes section '{t}' for the topic '{topic}' ({subject}, {board}, {grade}). Include: key definitions, "
                                              "explanations, at least one worked example or diagram described in words, and a short '⚡ Exam tip'. 250-400 words.")) for t in titles]
    parts = _parallel(jobs)
    quick = llm.complete(system, f"Give a 'Quick revision checklist' of 8 bullet points and 5 likely exam questions (no answers) for '{topic}' in {subject}.", fast=True)
    body = [(t, p) for t, p in zip(titles, parts)] + [("Quick revision", quick)]
    out = _out(f"Notebook_{_slug(subject)}")
    pdf.build(out, f"{topic}", f"AI Notebook · {board} {subject}", [f"Prepared for: {student.get('name') or 'Student'}", f"Level: {grade}"], body,
              cover_note="Revision notes generated by Fundo AI. Always check against your syllabus and teacher's notes.")
    return out


# ---- mock exams ------------------------------------------------------------------------------------------------------
def boards() -> list[str]:
    return list(PAPERS)


def exam_levels(board: str) -> list[str]:
    return list(PAPERS.get(board, {}))


def exam_subjects(board: str, level: str) -> list[str]:
    return sorted(PAPERS.get(board, {}).get(level, {}))


def exam_papers(board: str, level: str, subject: str) -> list[dict]:
    return PAPERS.get(board, {}).get(level, {}).get(subject, [])


def mock_exam_pdf(student: dict, board: str, level: str, subject: str, paper: dict) -> tuple[Path, Path]:
    """-> (question paper PDF, marking scheme PDF). Questions are original, written to the paper's structure."""
    name, ptype, dur, marks = paper.get("name", "Paper 1"), paper.get("type", ""), paper.get("duration", ""), paper.get("marks", 100)
    system = (f"You are a senior {board} examiner for {subject} ({level}). Write ORIGINAL exam questions in the style of the real papers. Zimbabwe uses Forms 1-6. "
              "Be accurate: every question must be answerable and the marking scheme must match it exactly. Plain text with simple markdown only.")
    spec = f"{board} {level} {subject} — {name}. Format: {ptype}. Duration: {dur}. Total marks: {marks}."
    paper_md = llm.complete(system, f"{spec}\n\nWrite the full question paper: a short instructions block, then numbered questions with marks in brackets, e.g. [3]. "
                                    f"The marks must add up to exactly {marks}. Where the format is multiple choice give options A-D. No answers.")
    scheme_md = llm.complete(system, f"Here is the question paper:\n\n{paper_md}\n\nWrite the complete marking scheme: for each question the correct answer or "
                                     "model working and a mark allocation (M/A/B style where suitable), and the total.")
    meta = [f"{board} · {level}", f"Subject: {subject}", f"{name}", f"Time allowed: {dur or '—'}", f"Total marks: {marks}", f"Candidate: {student.get('name') or '__________'}"]
    q = _out(f"Mock_{_slug(subject)}_{_slug(name)}")
    pdf.build(q, f"{subject} — {name}", "AI Mock Examination", meta, paper_md, cover_note="Practice paper generated by Fundo AI. Not an official exam paper.")
    s = _out(f"MarkingScheme_{_slug(subject)}_{_slug(name)}")
    pdf.build(s, f"{subject} — {name}", "Marking Scheme", meta[:5], scheme_md, cover_note="For self-marking only.")
    return q, s


# ---- quiz ------------------------------------------------------------------------------------------------------------
def quiz_questions(subject: str, topic: str, grade: str, n: int = 5) -> list[dict]:
    """-> [{question, options:[4], answer:int, explanation}] (validated)."""
    n = max(1, min(int(n), 10))
    data = llm.complete_json(
        "You write accurate multiple-choice quiz questions for Zimbabwean students (ZIMSEC syllabus). Exactly one option is correct. "
        'Return a JSON array of objects: {"question": str, "options": [4 short strings], "answer": 0-3 index of the correct option, "explanation": 1-2 sentences}. '
        "Keep every option under 70 characters. Shuffle the position of the correct answer.",
        f"Subject: {subject}. Topic: {topic or 'general revision'}. Level: {grade}. Number of questions: {n}.")
    out = []
    for q in data if isinstance(data, list) else data.get("questions", []):
        try:
            opts = [str(o).strip() for o in q["options"]][:4]
            ans = int(q["answer"])
            if len(opts) == 4 and 0 <= ans < 4 and str(q["question"]).strip() and len(set(opts)) == 4:
                out.append({"question": str(q["question"]).strip(), "options": opts, "answer": ans, "explanation": str(q.get("explanation", "")).strip()})
        except (KeyError, ValueError, TypeError):
            continue
    if not out:
        raise RuntimeError("Could not build a quiz this time. Please try again.")
    return out[:n]
