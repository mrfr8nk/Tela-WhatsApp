"""Fundo's WhatsApp conversation flows: welcome + onboarding, menu, study tools, library, plans/payments, referral, admin.

`handle(bot, m, text)` is called first for every message; it returns True when it consumed the message. Taps on menu rows arrive as
'/fd <action>'. Short multi-step dialogues keep their place in memory (`STATE`); they expire after 15 minutes.
"""
import json
import re
import tempfile
import threading
import time
from pathlib import Path

import wa
import wa_state
from agent import ask, vision
from settings import BOT_PHONE, OWNER_IDS, norm_id

from . import library, media, payments, plans, send, store, study, theme
from .textclean import plain

SCHOOLS: list[str] = json.loads((Path(__file__).parent / "data" / "schools.json").read_text(encoding="utf-8"))
STATE: dict[str, dict] = {}
TTL = 900

MENU_ROWS = [
    ("fd:chat", "Chat with Fundo AI", "Ask anything, any subject"), ("fd:image", "Generate image", "Describe it, I draw it"),
    ("fd:project", "Project PDF", "ZIMSEC school-based project"), ("fd:notebook", "AI Notebook", "Revision notes PDF"),
    ("fd:mock", "Mock exam", "Practice paper + marking scheme"), ("fd:quiz", "Flash quiz", "Test yourself"),
    ("fd:library", "Library", "Papers, syllabuses, textbooks"), ("fd:voice", "Voice reply", "I read my answer out"),
    ("fd:build", "Build apps", "Websites and apps (Pro)"), ("fd:account", "Account and plans", "Usage, upgrade, invite"),
]
OWNER_CMDS = {"stats", "broadcast", "grant", "gift", "block", "unblock", "unlimited", "pending", "approve", "reject", "users"}
USER_CMDS = {"plans", "upgrade", "usage", "invite", "redeem", "support", "speak", "about", "account", "profile", "cancel", "fd"}


def owners() -> list[str]:
    return sorted({norm_id(o) for o in OWNER_IDS})


def _state(chat) -> dict | None:
    s = STATE.get(chat)
    if s and time.time() - s["ts"] > TTL:
        STATE.pop(chat, None)
        return None
    return s


def _set(chat, step, **kw):
    STATE[chat] = {"step": step, "ts": time.time(), **kw}


def send_menu(bot, chat, intro: str = "What would you like to do? Or just type your question.") -> None:
    bot.wa.send_list(chat, f"🤖 *{theme.NAME}*\n{intro}", "Open menu", MENU_ROWS, title="Fundo menu")


def _guard(bot, chat, feature) -> bool:
    ok, msg = plans.check(chat, feature)
    if not ok:
        bot.reply(chat, msg)
    return ok


def _busy(bot, chat, text):
    try:
        bot.wa.send_text(chat, text, preview_url=False)
    except Exception as e:  # noqa: BLE001
        print(f"[fundo] status failed: {e!r}")


# ---- onboarding ------------------------------------------------------------------------------------------------------
def welcome(bot, m, text: str) -> None:
    chat = m.chat_id
    store.user(chat)
    code = re.search(r"\bFUN[A-Z0-9]{5}\b", text.upper())
    if code:
        store.update(chat, pending_referral=code.group())
    try:
        mid = wa.get_client().upload_media(Path(__file__).parent / "assets" / "logo.png", "image/png")
        bot.wa.send_media(chat, "image", media_id=mid)
    except Exception as e:  # noqa: BLE001
        print(f"[fundo] logo failed: {e!r}")
    bot.wa.send_buttons(chat, theme.WELCOME, [("fd:accept", "✅ Accept"), ("fd:about", "ℹ️ About")])


def _ask_level(bot, chat):
    bot.wa.send_list(chat, "📚 Which level are you at?", "Choose level", [(f"fd:lvl:{k}", lab) for k, lab, _ in study.LEVELS])


def onboarding(bot, chat, text: str, action: str) -> bool:
    s = _state(chat) or {}
    if action == "accept":
        u = store.user(chat)
        if not u["welcomed"]:
            store.update(chat, welcomed=1)
            ref = plans.apply_referral(chat, u["pending_referral"])
            if ref:
                bot.deliver(ref, f"🎉 A friend joined {theme.NAME} with your link! You earned +5 chats, +2 images and +1 PDF.")
            store.new_referral_code(chat)
        _set(chat, "name")
        bot.reply(chat, "👋 Welcome! First, what is your *name*?")
        return True
    if action.startswith("lvl:"):
        key = action[4:]
        lab, grades = next(((lb, g) for k, lb, g in study.LEVELS if k == key), (None, None))
        if not lab:
            return True
        store.update(chat, level_type=key, level_label=lab)
        _set(chat, "grade", grades=grades)
        bot.wa.send_list(chat, "🎓 Which grade/form are you in?", "Choose", [(f"fd:grade:{i}", g) for i, g in enumerate(grades)])
        return True
    if action.startswith("grade:") and s.get("grades"):
        store.update(chat, grade=s["grades"][int(action[6:])])
        _set(chat, "school")
        bot.reply(chat, "🏫 Type the *name of your school* (I'll search for it), or send *skip*.")
        return True
    if action.startswith("sch:") and s.get("schools"):
        store.update(chat, school=s["schools"][int(action[4:])].title())
        return _finish_onboarding(bot, chat)
    step = s.get("step")
    if step == "name":
        store.update(chat, name=re.sub(r"\s+", " ", text)[:40])
        _ask_level(bot, chat)
        return True
    if step == "school":
        if text.lower() in ("skip", "none", "-"):
            return _finish_onboarding(bot, chat)
        q = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1]
        hits = [x for x in SCHOOLS if q and all(w in x.lower() for w in q)][:9]
        if not hits:
            store.update(chat, school=text[:60])
            return _finish_onboarding(bot, chat)
        _set(chat, "school_pick", schools=hits)
        bot.wa.send_list(chat, "🔎 Is your school one of these?", "Pick school", [(f"fd:sch:{i}", h.title()[:24], h.title()[:72]) for i, h in enumerate(hits)] + [("fd:sch_none", "None of these")])
        return True
    if action == "sch_none":
        _set(chat, "school")
        bot.reply(chat, "No problem, type your school's name again, or send *skip*.")
        return True
    return False


def _finish_onboarding(bot, chat) -> bool:
    STATE.pop(chat, None)
    u = store.user(chat)
    bot.reply(chat, f"✅ All set, *{u['name']}*! {u['level_label']} · {u['grade']}" + (f" · {u['school']}" if u["school"] else "") + "\nSend *profile* any time to change this.")
    send_menu(bot, chat)
    return True


# ---- menu actions ----------------------------------------------------------------------------------------------------
def action(bot, m, act: str) -> bool:
    chat = m.chat_id
    if act == "menu":
        send_menu(bot, chat)
    elif act == "chat":
        bot.reply(chat, "💬 Go ahead, ask me anything. Send a photo of a question, a voice note, or a PDF and I'll help.")
    elif act == "image":
        if _guard(bot, chat, "image"):
            _set(chat, "image")
            bot.reply(chat, "🖼️ Describe the image you want (e.g. *a diagram of the water cycle, colourful, for Grade 5*).")
    elif act in ("project", "notebook"):
        if _guard(bot, chat, "pdf"):
            _set(chat, act)
            ex = "Geography - Water pollution" if act == "project" else "Biology - Photosynthesis"
            bot.reply(chat, f"{'📚' if act == 'project' else '📓'} Send the *subject and topic*, like: *{ex}*\n(For Cambridge, add the word Cambridge.)")
    elif act == "mock":
        if _guard(bot, chat, "mock"):
            _set(chat, "mock_board")
            bot.wa.send_buttons(chat, "🎓 Which exam board?", [(f"fd:mb:{b}", b) for b in study.boards()][:3])
    elif act == "quiz":
        _set(chat, "quiz")
        bot.reply(chat, "❓ Send the *subject and topic* for your quiz, like: *Mathematics - Algebra*")
    elif act == "library":
        bot.wa.send_list(chat, "📚 What are you looking for?", "Choose", [(f"fd:lib:{k}", v) for k, v in library.CATEGORIES.items()] + [("fd:upload", "Upload a file", "Share and earn rewards")])
    elif act == "voice":
        _set(chat, "speak")
        bot.reply(chat, "🎧 Send the text you want me to read out, or just ask me a question and add *voice* at the end.")
    elif act == "build":
        if plans.builder_allowed(chat):
            bot.reply(chat, "💻 App builder unlocked. Tell me what to build (e.g. *a website for my school's maths club*) and I'll build it and send you a live link.")
        else:
            bot.reply(chat, "💻 Building apps and running code is part of the *PRO* plan ($10/month).\nSend *plans* to see everything.")
    elif act in ("account", "usage"):
        bot.reply(chat, plans.usage_text(chat))
        bot.wa.send_buttons(chat, "What next?", [("fd:plans", "⭐ Plans"), ("fd:invite", "🎁 Invite friends"), ("fd:upgrade", "⬆️ Upgrade")])
    elif act == "plans":
        bot.reply(chat, plans.plans_text())
        bot.wa.send_buttons(chat, "Ready to upgrade?", [("fd:upgrade", "⬆️ Upgrade"), ("fd:menu", "Menu")])
    elif act == "upgrade":
        rows = [(f"fd:buy:{n}", f"{n} - ${p['price']}/mo", f"{plans._fmt(p['chat'][0])} chats · {plans._fmt(p['image'][0])} images") for n, p in plans.PLANS.items() if p["price"]]
        bot.wa.send_list(chat, "⬆️ Choose a plan (30 days). Pay with EcoCash.", "Choose plan", rows)
    elif act.startswith("buy:"):
        plan = act[4:]
        if plan in plans.PLANS and plans.PLANS[plan]["price"]:
            _set(chat, "pay", plan=plan)
            bot.reply(chat, f"💳 *{plan}* costs ${plans.PLANS[plan]['price']}. Send the *EcoCash number* to pay from (e.g. 0771234567). I'll send a payment prompt to that phone.")
    elif act == "invite":
        code = store.new_referral_code(chat)
        link = f"https://wa.me/{BOT_PHONE}?text={code}" if BOT_PHONE else ""
        bot.reply(chat, f"🎁 *Invite friends, earn rewards!*\nYou get +5 chats, +2 images and +1 PDF for every friend who joins with your code.\n\nYour code: *{code}*\n"
                        + (f"Share this link: {link}" if link else "Tell them to message me and send your code as their first message."))
    elif act == "about":
        bot.reply(chat, f"🤖 *{theme.NAME}* — {theme.TAGLINE}\n👨‍💻 Created by {theme.CREATOR}\n🤝 Co-owner: {theme.PARTNER}\n🌐 {theme.SITE}\n📢 {theme.CHANNEL_URL}")
    elif act == "profile":
        _set(chat, "name")
        bot.reply(chat, "✏️ Let's update your profile. What is your *name*?")
    elif act == "upload":
        _set(chat, "upload")
        bot.reply(chat, "📤 Send the PDF (or image) now. Add a caption like *Maths P1 2023 ZIMSEC*. Every 3 approved uploads earn a bonus!")
    elif act.startswith("lib:"):
        cat = act[4:]
        _set(chat, "libsearch", cat=cat)
        rows = library.search("", cat, 10)
        bot.reply(chat, f"📚 *{library.CATEGORIES.get(cat, cat)}*: " + ("pick one below, or type a subject/year to search." if rows else "nothing here yet. Type a subject to search, or upload one with *Upload a file* in the library menu."))
        if rows:
            _lib_list(bot, chat, rows)
    elif act.startswith("mat:"):
        _send_material(bot, chat, int(act[4:]))
    elif act.startswith("mb:"):
        b = act[3:]
        _set(chat, "mock_level", board=b)
        bot.wa.send_buttons(chat, "Which level?", [(f"fd:ml:{l}", l) for l in study.exam_levels(b)][:3])
    elif act.startswith("ml:"):
        s = _state(chat) or {}
        _subject_page(bot, chat, s.get("board", "ZIMSEC"), act[3:], 0)
    elif act.startswith("mp:"):
        _, page = act.split(":")[0], int(act.split(":")[1])
        s = _state(chat) or {}
        _subject_page(bot, chat, s.get("board"), s.get("level"), page)
    elif act.startswith("ms:"):
        s = _state(chat) or {}
        subs = study.exam_subjects(s.get("board"), s.get("level"))
        subject = subs[int(act[3:])]
        papers = study.exam_papers(s["board"], s["level"], subject)
        _set(chat, "mock_paper", board=s["board"], level=s["level"], subject=subject, papers=papers)
        bot.wa.send_list(chat, f"📄 {subject}: which paper?", "Choose paper", [(f"fd:mq:{i}", (p.get("name") or "Paper")[:24], f"{p.get('type', '')} {p.get('duration', '')}".strip()[:70]) for i, p in enumerate(papers[:10])])
    elif act.startswith("mq:"):
        s = _state(chat) or {}
        if s.get("papers"):
            _run_mock(bot, m, s, s["papers"][int(act[3:])])
    else:
        return False
    return True


def _subject_page(bot, chat, board, level, page):
    subs = study.exam_subjects(board, level)
    _set(chat, "mock_subject", board=board, level=level)
    per = 8 if len(subs) > 10 else 10
    chunk = subs[page * per:(page + 1) * per]
    rows = [(f"fd:ms:{page * per + i}", s[:24]) for i, s in enumerate(chunk)]
    if (page + 1) * per < len(subs):
        rows = rows[:9] + [(f"fd:mp:{page + 1}", "More subjects ➡️")] if len(rows) == 10 else rows + [(f"fd:mp:{page + 1}", "More subjects ➡️")]
    bot.wa.send_list(chat, f"📚 {board} {level}: choose a subject", "Choose subject", rows[:10])


def _lib_list(bot, chat, rows):
    bot.wa.send_list(chat, "Tap one to get the file:", "Results", [(f"fd:mat:{r['id']}", library.label(r) or "Material", f"{r['board']} {r['level']} {r['category']}".strip()[:70]) for r in rows[:10]])


def _send_material(bot, chat, mid: int):
    mat = store.material(mid)
    if not mat or mat["status"] != "approved":
        return bot.reply(chat, "That file isn't available any more.")
    ok, msg = library.can_download(chat)
    if not ok:
        return bot.reply(chat, msg)
    try:
        send.file(chat, library.path_of(mat), caption=mat["title"][:200])
        library.count_download(chat, mid)
    except Exception as e:  # noqa: BLE001
        print(f"[library] send failed: {e!r}")
        bot.reply(chat, "I couldn't send that file right now. Please try again.")


# ---- long jobs ---------------------------------------------------------------------------------------------------------
def _split_subject(text: str) -> tuple[str, str]:
    parts = re.split(r"\s*[-–—:,]\s*", text.strip(), maxsplit=1)
    return parts[0].strip()[:60], (parts[1].strip()[:100] if len(parts) > 1 else "")


def _run_project(bot, chat, text, kind):
    subject, topic = _split_subject(text)
    u = store.user(chat)
    board = "Cambridge" if re.search(r"cambridge|igcse|caie", text, re.I) else "ZIMSEC"
    subject = re.sub(r"cambridge|igcse|caie|zimsec", "", subject, flags=re.I).strip() or subject
    _busy(bot, chat, "📝 Working on it. This takes about 1-2 minutes, I'll send the PDF here. You can keep chatting meanwhile." if kind == "project" else "📓 Writing your notes… about a minute.")
    try:
        if kind == "project":
            path = study.project_pdf(u, subject, topic)
        else:
            path = study.notebook_pdf(u, board, subject, topic or subject)
    except Exception as e:  # noqa: BLE001
        print(f"[study] {kind} failed: {e!r}")
        return bot.reply(chat, f"⚠️ I couldn't finish that: {e}\nNothing was counted against your limit. Try again in a moment.")
    plans.consume(chat, "pdf")
    _deliver(bot, chat, path, f"{'📚 Your project is ready!' if kind == 'project' else '📓 Your revision notes are ready!'}\n{theme.SIGNATURE}")


def _deliver(bot, chat, path, caption):
    try:
        send.file(chat, path, caption)
    except wa.WAError as e:
        bot.reply(chat, "⚠️ I couldn't deliver the file: " + str(e)[:120])


def _run_mock(bot, m, s, paper):
    chat = m.chat_id
    STATE.pop(chat, None)
    if not _guard(bot, chat, "mock"):
        return
    _busy(bot, chat, f"🎓 Setting your {s['subject']} {paper.get('name', '')} paper… about a minute.")
    try:
        q, ms = study.mock_exam_pdf(store.user(chat), s["board"], s["level"], s["subject"], paper)
    except Exception as e:  # noqa: BLE001
        print(f"[study] mock failed: {e!r}")
        return bot.reply(chat, f"⚠️ I couldn't finish that: {e}")
    plans.consume(chat, "mock")
    _deliver(bot, chat, q, f"🎓 Question paper\n{theme.SIGNATURE}")
    _deliver(bot, chat, ms, "✅ Marking scheme (no peeking until you're done!)")


def _run_quiz(bot, chat, text):
    subject, topic = _split_subject(text)
    u = store.user(chat)
    if not _guard(bot, chat, "chat"):
        return
    _busy(bot, chat, "❓ Preparing your quiz…")
    try:
        qs = study.quiz_questions(subject, topic, u["grade"] or "Form 3", 5)
    except Exception as e:  # noqa: BLE001
        return bot.reply(chat, f"⚠️ {e}")
    plans.consume(chat, "chat")
    score = 0
    for i, q in enumerate(qs, 1):
        opts = [f"{'ABCD'[j]}" for j in range(4)]
        r = ask.ask(chat, f"Q{i}/{len(qs)}: {q['question']}"[:900], opts, timeout=300, details=[o[:70] for o in q["options"]])
        if r.get("answer") is None:
            return bot.reply(chat, "⏱ Quiz stopped (no answer). Send *menu* → Flash quiz to try again.")
        right = "ABCD"[q["answer"]]
        good = r["answer"] == right
        score += good
        bot.reply(chat, ("✅ Correct! " if good else f"❌ The answer is *{right}) {q['options'][q['answer']]}*. ") + q["explanation"])
    bot.reply(chat, f"🏁 You scored *{score}/{len(qs)}*. " + ("Excellent! 🔥" if score >= 4 else "Keep practising, you'll get there! 💪") + f"\n{theme.SIGNATURE}")


def _run_image(bot, chat, text):
    if not _guard(bot, chat, "image"):
        return
    _busy(bot, chat, "🎨 Drawing…")
    try:
        path = media.generate_image(text)
    except Exception as e:  # noqa: BLE001
        return bot.reply(chat, f"⚠️ {e}")
    plans.consume(chat, "image")
    _deliver(bot, chat, path, theme.SIGNATURE)


def _run_speak(bot, chat, text):
    if not _guard(bot, chat, "voice"):
        return
    try:
        path = media.speak(text)
    except Exception as e:  # noqa: BLE001
        return bot.reply(chat, f"⚠️ {e}")
    plans.consume(chat, "voice")
    try:
        send.file(chat, path, kind="audio")
    except wa.WAError as e:
        bot.reply(chat, "⚠️ I couldn't send the audio: " + str(e)[:100])


def _run_pay(bot, chat, text, plan):
    num = re.sub(r"\D", "", text)
    if not re.fullmatch(r"(263|0)?7[1-9]\d{7}", num):
        return bot.reply(chat, "That doesn't look like an EcoCash number. Send it like *0771234567*, or *cancel*.")
    num = "0" + num[-9:]
    ok, msg, pay = payments.start(chat, plan, num)
    if not ok:
        STATE.pop(chat, None)
        return bot.reply(chat, "⚠️ " + msg)
    STATE.pop(chat, None)
    bot.reply(chat, f"📲 Check your phone ({num}) and enter your EcoCash PIN to pay ${plans.PLANS[plan]['price']}. I'll confirm here as soon as it goes through.")
    payments.watch(pay["id"], chat, plan, pay["poll_url"], bot.deliver)


def _upload(bot, m, media_info) -> bool:
    chat = m.chat_id
    STATE.pop(chat, None)
    try:
        data, mime = bot.wa.download_media(media_info["id"], 25 * 1024 * 1024)
    except Exception as e:  # noqa: BLE001
        bot.reply(chat, f"⚠️ I couldn't download that file ({str(e)[:80]}).")
        return True
    name = media_info.get("filename") or f"upload_{int(time.time())}{'.pdf' if 'pdf' in mime else '.jpg'}"
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / re.sub(r"[^\w.\- ]", "_", name)
        src.write_bytes(data)
        ai = ""
        try:
            if vision.supported(mime.split(";")[0]):
                ai = vision.analyze(src, 'Reply with ONLY JSON: {"category": "syllabus|paper|marking|textbook|notes", "board": "ZIMSEC|Cambridge", "level": str, '
                                         '"subject": str, "year": str, "paper": str, "title": str} describing this exam/study material.')
        except Exception as e:  # noqa: BLE001
            print(f"[library] metadata detection skipped: {e!r}")
        meta = library.guess_meta(name, media_info.get("caption") or "", ai)
        is_owner = plans.is_owner(chat)
        mid, msg = library.add_upload(chat, src, name, meta, owner_upload=is_owner)
    if mid is None:
        bot.reply(chat, msg)
        return True
    if is_owner:
        bot.reply(chat, f"✅ Added to the library (#{mid}): {meta['title']}")
    else:
        bot.reply(chat, "📥 Thanks! Your upload is waiting for approval. You'll get a reward after every 3 approved uploads.")
        for o in owners():
            bot.deliver(o, f"📥 New upload #{mid} from {m.name} ({chat}): {meta['title']} [{meta['category']}, {meta['board']}, {meta['subject']} {meta['year']}]\nReply */approve {mid}* or */reject {mid}*")
    return True


# ---- admin -----------------------------------------------------------------------------------------------------------
def admin(bot, m, cmd: str, arg: str) -> None:
    chat = m.chat_id
    args = arg.split()
    if cmd == "stats":
        us = store.users()
        by = {}
        for u in us:
            by[u["plan"]] = by.get(u["plan"], 0) + 1
        bot.reply(chat, f"📊 *Fundo stats*\nStudents: {len(us)}\nPlans: {by}\nLibrary: {store.count_materials()}\nPaid payments: {len(store.payments('paid'))}\nUnlimited-for-all: {plans.unlimited_for_all()}")
    elif cmd == "users":
        bot.reply(chat, "\n".join(f"{u['phone']} · {u['name'] or '-'} · {u['plan']} · {u['grade'] or '-'}" for u in store.users(30)) or "No students yet.")
    elif cmd == "broadcast":
        if not arg:
            return bot.reply(chat, "Usage: /broadcast <message>")
        n = 0
        for u in store.users():
            if u["welcomed"] and not u["blocked"]:
                bot.deliver(u["phone"], f"📢 {arg}\n{theme.SIGNATURE}")
                n += 1
        bot.reply(chat, f"📢 Sent to {n} students (those outside WhatsApp's 24h window get it when they next write).")
    elif cmd == "grant":
        if len(args) < 2 or args[1].upper() not in plans.PLANS:
            return bot.reply(chat, "Usage: /grant <number> <PLAN> [days]")
        u = plans.activate(norm_id(args[0]), args[1], int(args[2]) if len(args) > 2 and args[2].isdigit() else 30)
        bot.reply(chat, f"✅ {args[0]} is now {u['plan']} until {plans.fmt_date(u['plan_expires_at'])}.")
        bot.deliver(norm_id(args[0]), f"🎁 You have been upgraded to *{u['plan']}*! Send *usage* to see your limits.")
    elif cmd == "gift":
        if not args or args[0].upper() not in plans.PLANS:
            return bot.reply(chat, "Usage: /gift <PLAN> [uses]")
        code = store.make_gift(args[0].upper(), int(args[1]) if len(args) > 1 and args[1].isdigit() else 1)
        bot.reply(chat, f"🎁 Gift code for {args[0].upper()}: *{code}*\nStudents redeem it with: redeem {code}")
    elif cmd in ("block", "unblock"):
        if not args:
            return bot.reply(chat, f"Usage: /{cmd} <number>")
        store.update(norm_id(args[0]), blocked=1 if cmd == "block" else 0)
        bot.reply(chat, f"✅ {args[0]} {'blocked' if cmd == 'block' else 'unblocked'}.")
    elif cmd == "unlimited":
        on = (args[:1] or [""])[0].lower() in ("on", "1", "yes")
        store.set_flag("unlimited_all", on)
        bot.reply(chat, f"♾️ Unlimited for everyone: {'ON' if on else 'OFF'}")
    elif cmd == "pending":
        rows = store.materials("pending", limit=20)
        bot.reply(chat, "\n".join(f"#{r['id']} {r['title']} [{r['category']} {r['subject']} {r['year']}] from {r['uploader']}" for r in rows) or "Nothing waiting for approval.")
    elif cmd in ("approve", "reject"):
        if not (args and args[0].isdigit()):
            return bot.reply(chat, f"Usage: /{cmd} <id>")
        mat = library.approve(int(args[0])) if cmd == "approve" else library.reject(int(args[0]))
        if not mat:
            return bot.reply(chat, "No such upload.")
        bot.reply(chat, f"✅ #{args[0]} {cmd}d.")
        if cmd == "approve":
            note = plans.reward_upload(mat["uploader"])
            bot.deliver(mat["uploader"], f"✅ Your upload *{mat['title']}* was approved and is now in the library. Thank you!" + (f"\n{note}" if note else ""))
        else:
            bot.deliver(mat["uploader"], f"Your upload *{mat['title']}* wasn't accepted this time (unclear, duplicate or not exam material).")


# ---- entry -----------------------------------------------------------------------------------------------------------
def handle(bot, m, text: str) -> bool:
    """True if Fundo consumed this text message."""
    chat = m.chat_id
    low = text.strip().lower()
    if m.type != "text" and not text:
        return False
    u = store.user(chat)
    if u["blocked"] and not plans.is_owner(chat):
        return True
    cmd, _, arg = (text[1:] if text.startswith("/") else text).partition(" ")
    cmd = cmd.lower()
    act = arg.strip() if cmd == "fd" and text.startswith("/") else ""
    if cmd in OWNER_CMDS and text.startswith("/") and plans.is_owner(chat):
        admin(bot, m, cmd, arg.strip())
        return True
    if not u["welcomed"] and not onboarding_on():
        store.update(chat, welcomed=1)
        store.new_referral_code(chat)
        u["welcomed"] = 1
    if not u["welcomed"] and act not in ("accept", "about"):
        welcome(bot, m, text)
        return True
    if act:
        if onboarding(bot, chat, text, act):
            return True
        return action(bot, m, act)
    if low in ("cancel", "/cancel"):
        STATE.pop(chat, None)
        bot.reply(chat, "👌 Cancelled.")
        return True
    word = low.lstrip("/")
    if word in ("plans", "usage", "invite", "upgrade", "about", "account", "profile", "menu") and len(low) < 12:
        return action(bot, m, word)
    if cmd in ("redeem", "support", "speak") and arg.strip():
        a = arg.strip()
        if cmd == "redeem":
            plan, msg = store.redeem_gift(a, chat)
            if plan:
                x = plans.activate(chat, plan)
                bot.reply(chat, f"🎉 Gift code accepted! You are now on *{plan}* until {plans.fmt_date(x['plan_expires_at'])}.")
            else:
                bot.reply(chat, "❌ " + msg)
        elif cmd == "support":
            rid = store.add_report(chat, a)
            bot.reply(chat, f"✅ Message sent to support (ref #{rid}). We'll reply here.")
            for o in owners():
                bot.deliver(o, f"🆘 Support #{rid} from {m.name} ({chat}): {a[:500]}")
        else:
            _run_speak(bot, chat, a)
        return True
    s = _state(chat)
    if s and not text.startswith("/"):
        step = s["step"]
        if step in ("name", "school", "school_pick", "grade"):
            return onboarding(bot, chat, text, "")
        STATE.pop(chat, None)
        if step == "image":
            _run_image(bot, chat, text)
        elif step in ("project", "notebook"):
            _run_project(bot, chat, text, step)
        elif step == "quiz":
            _run_quiz(bot, chat, text)
        elif step == "speak":
            _run_speak(bot, chat, text)
        elif step == "pay":
            _set(chat, "pay", plan=s["plan"])
            _run_pay(bot, chat, text, s["plan"])
        elif step == "libsearch":
            rows = library.search(text, s.get("cat"))
            _set(chat, "libsearch", cat=s.get("cat"))
            if rows:
                _lib_list(bot, chat, rows)
            else:
                bot.reply(chat, "🔎 Nothing found yet. Try a different word, or upload it yourself from the library menu.")
        else:
            return False
        return True
    return False


def handle_media(bot, m) -> bool:
    """Photos/documents sent while a file upload is expected. True if consumed."""
    s = _state(m.chat_id)
    if s and s["step"] == "upload" and m.media and m.media.get("kind") in ("document", "image"):
        return _upload(bot, m, m.media)
    return False


def onboarding_on() -> bool:
    import os
    return os.getenv("FUNDO_ONBOARDING", "1") != "0"      # 0 = skip the welcome/terms gate (private deployments, tests)


def needs_welcome(chat) -> bool:
    return onboarding_on() and not store.user(chat)["welcomed"]
