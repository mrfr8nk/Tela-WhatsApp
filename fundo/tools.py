"""Fundo's study tools for the agent (so the model can start a project PDF, quiz, image, voice reply, library lookup on its own)."""
from agent.tools.base import schema
from context import current_chat_id

from . import library, media, plans, send, store, study

HEAVY = {"shell", "project", "process", "preview", "browser", "create_tool", "delete_tool", "meowdl_download"}  # need the builder plan


def _chat():
    c = current_chat_id.get()
    return None if c is None else str(c)


def _gate(feature):
    c = _chat()
    if c is None:
        return None, {"error": "No active chat"}
    ok, msg = plans.check(c, feature)
    return (c, None) if ok else (None, {"error": "LIMIT REACHED. Tell the student exactly this: " + msg})


def _send(c, path, caption=""):
    try:
        send.file(c, path, caption)
        return None
    except Exception as e:  # noqa: BLE001
        return {"error": f"Could not send the file: {e}"}


def generate_image(a):
    c, err = _gate("image")
    if err:
        return err
    try:
        p = media.generate_image(a.get("prompt", ""))
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    plans.consume(c, "image")
    return _send(c, p) or {"ok": True, "sent": p.name}


def make_project_pdf(a):
    c, err = _gate("pdf")
    if err:
        return err
    try:
        p = study.project_pdf(store.user(c), a["subject"], a.get("topic", ""))
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    plans.consume(c, "pdf")
    return _send(c, p, "📚 Your ZIMSEC school-based project") or {"ok": True, "sent": p.name}


def make_notebook_pdf(a):
    c, err = _gate("pdf")
    if err:
        return err
    try:
        p = study.notebook_pdf(store.user(c), a.get("board", "ZIMSEC"), a["subject"], a["topic"])
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    plans.consume(c, "pdf")
    return _send(c, p, "📓 Your revision notes") or {"ok": True, "sent": p.name}


def make_mock_exam_pdf(a):
    c, err = _gate("mock")
    if err:
        return err
    board, level, subject = a.get("board", "ZIMSEC"), a.get("level", "O-Level"), a["subject"]
    subs = {s.lower(): s for s in study.exam_subjects(board, level)}
    real = subs.get(subject.lower())
    if not real:
        return {"error": f"Unknown subject for {board} {level}. Available: {', '.join(sorted(subs.values()))}"}
    papers = study.exam_papers(board, level, real)
    paper = next((p for p in papers if a.get("paper", "").lower() in p.get("name", "").lower()), papers[0] if papers else {"name": "Paper 1", "marks": 100})
    try:
        q, s = study.mock_exam_pdf(store.user(c), board, level, real, paper)
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    plans.consume(c, "mock")
    return _send(c, q, "🎓 Question paper") or _send(c, s, "✅ Marking scheme") or {"ok": True}


def quiz(a):
    c, err = _gate("chat")
    if err:
        return err
    from agent import ask
    try:
        qs = study.quiz_questions(a["subject"], a.get("topic", ""), store.user(c)["grade"] or "Form 3", int(a.get("count", 5)))
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    score, log = 0, []
    for i, q in enumerate(qs, 1):
        r = ask.ask(c, f"Q{i}/{len(qs)}: {q['question']}"[:900], list("ABCD"), timeout=300, details=[o[:70] for o in q["options"]])
        if r.get("answer") is None:
            return {"stopped": True, "score": score, "note": "Student stopped answering."}
        good = r["answer"] == "ABCD"[q["answer"]]
        score += good
        log.append({"q": i, "correct": good, "answer": f"{'ABCD'[q['answer']]}) {q['options'][q['answer']]}", "explanation": q["explanation"]})
    return {"score": f"{score}/{len(qs)}", "results": log, "note": "Tell the student their score and briefly encourage them."}


def speak(a):
    c, err = _gate("voice")
    if err:
        return err
    try:
        p = media.speak(a["text"])
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    plans.consume(c, "voice")
    try:
        send.file(c, p, kind="audio")
    except Exception as e:  # noqa: BLE001
        return {"error": f"Could not send the audio: {e}"}
    return {"ok": True}


def library_search(a):
    rows = library.search(a.get("query", ""), a.get("category"), 8)
    return {"results": [{"id": r["id"], "title": r["title"], "category": r["category"], "board": r["board"], "subject": r["subject"], "year": r["year"]} for r in rows]
            or "nothing found; suggest the student uploads it from the library menu"}


def library_send(a):
    c = _chat()
    m = store.material(int(a["id"]))
    if not c or not m or m["status"] != "approved":
        return {"error": "No such material"}
    ok, msg = library.can_download(c)
    if not ok:
        return {"error": "LIMIT REACHED. Tell the student exactly this: " + msg}
    err = _send(c, library.path_of(m), m["title"][:200])
    if not err:
        library.count_download(c, m["id"])
    return err or {"ok": True}


def my_account(a):
    c = _chat()
    return {"summary": plans.usage_text(c)} if c else {"error": "No active chat"}


def _s(name, desc, props, req=()):
    return schema(name, desc, props, req)


TOOLS = {
    "generate_image": (_s("generate_image", "Create an image from a description and send it to the student (counts against their image limit).", {"prompt": {"type": "string"}}, ["prompt"]), generate_image),
    "make_project_pdf": (_s("make_project_pdf", "Write a full ZIMSEC school-based project (6 stages, 50 marks) as a branded PDF and send it. Takes 1-2 minutes.",
                            {"subject": {"type": "string"}, "topic": {"type": "string"}}, ["subject"]), make_project_pdf),
    "make_notebook_pdf": (_s("make_notebook_pdf", "Write exam-board revision notes on a topic as a PDF and send it.",
                             {"board": {"type": "string", "enum": ["ZIMSEC", "Cambridge"]}, "subject": {"type": "string"}, "topic": {"type": "string"}}, ["subject", "topic"]), make_notebook_pdf),
    "make_mock_exam_pdf": (_s("make_mock_exam_pdf", "Create a mock exam paper and marking scheme (two PDFs) for a ZIMSEC/Cambridge subject and send them.",
                              {"board": {"type": "string", "enum": ["ZIMSEC", "Cambridge"]}, "level": {"type": "string", "enum": ["Primary", "O-Level", "A-Level"]},
                               "subject": {"type": "string"}, "paper": {"type": "string", "description": "e.g. 'Paper 1'"}}, ["subject"]), make_mock_exam_pdf),
    "quiz": (_s("quiz", "Run an interactive multiple-choice quiz (tap-to-answer) with scoring.", {"subject": {"type": "string"}, "topic": {"type": "string"},
                                                                                                "count": {"type": "integer"}}, ["subject"]), quiz),
    "speak": (_s("speak", "Read text aloud as a WhatsApp voice note.", {"text": {"type": "string"}}, ["text"]), speak),
    "library_search": (_s("library_search", "Search the materials library (past papers, syllabuses, marking schemes, textbooks, notes).",
                          {"query": {"type": "string"}, "category": {"type": "string", "enum": list(library.CATEGORIES)}}), library_search),
    "library_send": (_s("library_send", "Send a library file (id from library_search) to the student.", {"id": {"type": "integer"}}, ["id"]), library_send),
    "my_account": (_s("my_account", "Show the student's plan, remaining usage, bonuses and credits.", {}), my_account),
}

KEYWORDS = (r"image|picture|draw|poster|project|notebook|notes|revision|mock|exam|paper|quiz|test me|practice|voice|read (it )?out|speak|audio|library|"
            r"syllabus|marking|textbook|past paper|plan|credit|usage|limit|account|upgrade")
