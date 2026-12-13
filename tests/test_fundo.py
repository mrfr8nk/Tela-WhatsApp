"""Fundo AI layer: plans/credits, referrals, gift codes, library, PDFs, study generators (model stubbed), flows, tool gating."""
import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import settings
from agent import tools
from context import current_chat_id
from fundo import flows, library, llm, media, payments, pdf, plans, store, study, tools as ftools


def phone() -> str:
    return "2637" + str(uuid.uuid4().int)[:8]


# ---------------------------------------------------------------------------------------------- plans and credits
def test_free_plan_limits_then_bonus_then_blocked():
    p = phone()
    for _ in range(25):
        assert plans.check(p, "chat")[0]
        plans.consume(p, "chat")
    ok, msg = plans.check(p, "chat")
    assert not ok and "25" in msg and "FREE" in msg
    plans.grant_bonus(p, chats=2)
    assert plans.check(p, "chat")[0]
    plans.consume(p, "chat")
    plans.consume(p, "chat")
    assert store.user(p)["extra_messages"] == 0 and not plans.check(p, "chat")[0]


def test_daily_reset_at_new_day(monkeypatch):
    p = phone()
    for _ in range(3):
        plans.consume(p, "image")
    assert not plans.check(p, "image")[0]
    monkeypatch.setattr(plans, "today", lambda: "2099-01-01")
    assert plans.check(p, "image")[0]


def test_activate_adds_credits_monthly_limits_and_expires():
    p = phone()
    u = plans.activate(p, "starter")
    assert u["plan"] == "STARTER" and u["credits"] == 200 and u["plan_expires_at"] > time.time() + 29 * 86400
    assert plans.remaining(plans.refresh(p), "chat") == 2000
    plans.consume(p, "chat", 5)
    assert plans.remaining(plans.refresh(p), "chat") == 1995
    store.update(p, next_reset=time.time() - 1)                       # monthly cycle rolls over
    assert plans.remaining(plans.refresh(p), "chat") == 2000
    store.update(p, plan_expires_at=time.time() - 1)                  # plan ran out
    assert plans.refresh(p)["plan"] == "FREE"
    assert plans.PLAN_CREDITS["PREMIUM"] == 20000 and plans.limit_of("PREMIUM", "chat")[0] == float("inf")


def test_owner_global_flag_and_blocked(monkeypatch):
    p, o = phone(), phone()
    monkeypatch.setattr(settings, "OWNER_IDS", {o})
    for _ in range(40):
        plans.consume(o, "chat")
    assert plans.check(o, "chat")[0]
    store.update(p, blocked=1)
    assert "restricted" in plans.check(p, "chat")[1]
    store.set_flag("unlimited_all", True)
    try:
        assert plans.check(phone(), "image")[0]
    finally:
        store.set_flag("unlimited_all", False)


def test_referral_rewards_once_and_not_self():
    a, b = phone(), phone()
    code = store.new_referral_code(a)
    assert code.startswith("FUN") and store.new_referral_code(a) == code
    assert plans.apply_referral(a, code) is None                      # not yourself
    assert plans.apply_referral(b, code) == a
    assert plans.apply_referral(b, code) is None                      # only once
    ua = store.user(a)
    assert (ua["extra_messages"], ua["extra_images"], ua["extra_projects"], ua["referral_count"]) == (5, 2, 1, 1) and b in ua["referred_users"]


def test_gift_codes_single_use_per_person():
    code = store.make_gift("BASIC", max_uses=1)
    a, b = phone(), phone()
    assert store.redeem_gift(code, a) == ("BASIC", "ok")
    assert store.redeem_gift(code, a)[0] is None and store.redeem_gift(code, b)[0] is None and store.redeem_gift("NOPE", b)[0] is None


def test_upload_reward_every_third_approval():
    p = phone()
    assert plans.reward_upload(p) is None and plans.reward_upload(p) is None
    assert "Reward" in plans.reward_upload(p) and store.user(p)["extra_projects"] == 1
    assert plans.reward_upload(p) is None


def test_builder_gate(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_BUILDER_MIN_PLAN", "PRO")
    p = phone()
    assert not plans.builder_allowed(p)
    plans.activate(p, "BASIC")
    assert not plans.builder_allowed(p)
    plans.activate(p, "PRO")
    assert plans.builder_allowed(p)


def test_usage_and_plans_text():
    p = phone()
    t = plans.usage_text(p)
    assert "FREE" in t and "25" in t and "Credits" not in t
    assert "PREMIUM" in plans.plans_text() and "$10/mo" in plans.plans_text()


# ---------------------------------------------------------------------------------------------- tool gating
def test_heavy_tools_locked_for_free_users_and_hidden(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_BUILDER_MIN_PLAN", "PRO")
    p = phone()
    tok = current_chat_id.set(p)
    try:
        assert "shell" in tools.select("build me a website")                       # shell is open to every plan
        assert "preview" not in tools.select("build me a website with a live preview")
        assert "LOCKED" in tools.execute("preview", {"action": "start"})["error"]
        assert {"make_project_pdf", "quiz"} <= tools.select("make me a quiz and a project")
        plans.activate(p, "PRO")
        assert "preview" in tools.select("build me a website with a live preview")
    finally:
        current_chat_id.reset(tok)


# ---------------------------------------------------------------------------------------------- PDFs and generators
def test_pdf_builds_with_unicode_tables_and_cover(tmp_path):
    out = pdf.build(tmp_path / "x.pdf", "Water Pollution", "Sub", ["Student: Tendai"], [("Stage 1", "## A\nx² × 3 = $\\frac{1}{2}$ **b**\n- a\n| A | B |\n|---|---|\n| 1 | 2 |")])
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 5000


def stub_llm(monkeypatch, handler):
    monkeypatch.setattr(llm, "complete", lambda system, user, fast=False, retries=1: handler(system, user))
    monkeypatch.setattr(llm, "complete_json", lambda system, user, fast=False: json.loads(handler(system, user)))


def test_project_pdf_has_all_stages_and_survives_missing_poster(monkeypatch, tmp_path):
    seen = []

    def h(system, user):
        seen.append(user)
        if "cover section" in user:
            return "PROJECT TITLE: Water Pollution and Community Health\n\nSYLLABUS TOPICS\n• a\n\nPROJECT OBJECTIVE\nx\n\nPROJECT DESCRIPTION\ny"
        return "STAGE X\n1.1 Description of the Problem\nSome text."
    stub_llm(monkeypatch, h)
    monkeypatch.setattr(media, "generate_image", lambda p, reference=None: (_ for _ in ()).throw(media.MediaError("no key")))
    monkeypatch.setattr(study, "OUT", tmp_path)
    out = study.project_pdf({"name": "Tendai", "school": "Prince Edward", "grade": "Form 3"}, "Geography", "Water")
    assert out.is_file() and out.read_bytes().startswith(b"%PDF")
    assert len(seen) == 7 and sum("INTERMEDIATE" in u for u in seen) == 7        # cover + 6 stages, Form 3 rules everywhere
    assert any("community-based" in u for u in seen)


def test_level_rules_follow_fundo():
    assert study.level_rules("Grade 2")[2] == "school" and "VERY SIMPLE" in study.level_rules("Grade 2")[0]
    assert "SIMPLE: Grade 5-7" in study.level_rules("Grade 6")[0]
    assert "BASIC" in study.level_rules("Form 1")[0] and study.level_rules("Form 6")[2] == "community"


def test_mock_exam_combines_bank_questions_then_fills_with_ai(monkeypatch, tmp_path):
    def h(system, user):
        if "Write the correct answer" in system or "correct answer / marking" in system:
            return json.dumps({"1": "x=3 [2]", "2": "y [3]", "3": "z [3]", "4": "w [3]", "5": "v [2]"})
        return json.dumps([{"text": f"AI question {i}", "marks": 5, "qtype": "structured", "answer": "model [5]"} for i in range(6)])
    stub_llm(monkeypatch, h)
    monkeypatch.setattr(study, "OUT", tmp_path)
    subj = "Physics"
    for i in range(1, 4):
        store.add_question(board="ZIMSEC", level="O-Level", subject=subj, year="2022", paper="Paper 2", qnum=i, text=f"Past question {i} about electricity {uuid.uuid4().hex[:5]}",
                           marks=4, topic="Electricity")
    q, s_, info = study.mock_exam_pdf({"name": "T"}, "ZIMSEC", "O-Level", subj, spec={"topics": ["Electricity"], "marks": 20})
    assert q.is_file() and s_.is_file() and info["from_bank"] >= 3 and info["generated"] >= 1 and 18 <= info["total"] <= 22
    q2, _, info2 = study.mock_exam_pdf({"name": "T"}, "ZIMSEC", "O-Level", "Mathematics", spec={"marks": 20})
    assert info2["from_bank"] == 0 and info2["generated"] >= 1                                       # empty bank: still works


def test_bank_parse_request_and_subject_matching(monkeypatch):
    from fundo import bank
    stub_llm(monkeypatch, lambda s, u: json.dumps({"board": "Cambridge", "level": "A-Level", "subject": "maths", "paper": "Paper 1", "topics": ["algebra"], "marks": 50}))
    spec = bank.parse_request("maths paper 1 algebra 50 marks cambridge a level", {"level": "O-Level", "board": "ZIMSEC", "subject": ""})
    assert (spec["board"], spec["level"], spec["marks"]) == ("Cambridge", "A-Level", 50)
    assert bank.match_subject("maths", "ZIMSEC", "O-Level") == "Mathematics"


def test_exam_pdfs_look_like_exams(tmp_path):
    qs = [{"n": 1, "text": "Solve 2x+3=9", "marks": 3, "qtype": "structured", "options": [], "answer": "x=3"},
          {"n": 2, "text": "Capital?", "marks": 1, "qtype": "mcq", "options": ["Harare", "Bulawayo", "Mutare", "Gweru"], "answer": "A"}]
    a = pdf.build_exam(tmp_path / "a.pdf", "ZIMSEC", "O-Level", "Maths", "Paper 1", "2h", 4, qs, "Ann")
    b = pdf.build_exam(tmp_path / "b.pdf", "ZIMSEC", "O-Level", "Maths", "Paper 1", "2h", 4, qs, scheme=True)
    assert a.read_bytes().startswith(b"%PDF") and b.read_bytes().startswith(b"%PDF")


def test_quiz_questions_are_validated(monkeypatch):
    good = {"question": "2+2?", "options": ["3", "4", "5", "6"], "answer": 1, "explanation": "Add."}
    bad = [{"question": "x", "options": ["a", "a", "b", "c"], "answer": 0}, {"question": "y", "options": ["a", "b"], "answer": 0}, {"question": "z", "options": list("abcd"), "answer": 9}]
    stub_llm(monkeypatch, lambda s, u: json.dumps([good] + bad))
    assert study.quiz_questions("Maths", "Algebra", "Form 2") == [good]
    stub_llm(monkeypatch, lambda s, u: json.dumps(bad))
    with pytest.raises(RuntimeError):
        study.quiz_questions("Maths", "Algebra", "Form 2")


def test_extract_json_handles_fences():
    assert llm.extract_json('Sure!\n```json\n[{"a": 1}]\n```') == [{"a": 1}]


def test_tts_pcm_becomes_ogg(tmp_path):
    import subprocess
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-f", "s16le", "-ar", "24000", "-ac", "1", "-"],
                         capture_output=True).stdout
    out = media.pcm_to_ogg(pcm, tmp_path / "v.ogg")
    assert out.read_bytes()[:4] == b"OggS"


def test_media_without_gemini_keys_is_a_friendly_error(monkeypatch):
    from agent import vision
    monkeypatch.setattr(vision, "_pool", None)
    monkeypatch.setattr(vision, "GEMINI_API_KEYS", [])
    with pytest.raises(media.MediaError, match="GEMINI_API_KEYS"):
        media.generate_image("a cat")


# ---------------------------------------------------------------------------------------------- library
def test_library_upload_dedupe_approve_and_free_download_cap(tmp_path):
    src = tmp_path / "Maths P1 2023.pdf"
    src.write_bytes(b"%PDF-1.4 unique " + uuid.uuid4().bytes)
    meta = library.guess_meta(src.name, "ZIMSEC Maths P1 2023", '{"subject": "Mathematics", "category": "paper"}')
    assert meta["category"] == "paper" and meta["year"] == "2023" and meta["subject"] == "Mathematics"
    up = phone()
    mid, msg = library.add_upload(up, src, src.name, meta)
    assert mid and library.search("Mathematics") == [] or mid not in [m["id"] for m in library.search("Mathematics")]   # pending is hidden
    assert library.add_upload(up, src, src.name, meta)[0] is None                                                      # duplicate
    library.approve(mid)
    assert mid in [m["id"] for m in library.search("maths")]
    p = phone()
    for _ in range(library.FREE_DAILY):
        assert library.can_download(p)[0]
        library.count_download(p, mid)
    assert not library.can_download(p)[0]
    plans.activate(p, "STARTER")
    assert library.can_download(p)[0]


# ---------------------------------------------------------------------------------------------- payments
def test_paynow_hash_is_uppercase_sha512_and_off_without_keys(monkeypatch):
    monkeypatch.setattr(settings, "PAYNOW_KEY", "secret")
    h = payments.sign(["a", "b"])
    assert h == h.upper() and len(h) == 128
    monkeypatch.setattr(settings, "PAYNOW_ID", "")
    assert payments.start(phone(), "BASIC", "0771234567")[0] is False


def test_paynow_paid_activates_plan(monkeypatch):
    p = phone()
    monkeypatch.setattr(settings, "PAYNOW_ID", "1")
    monkeypatch.setattr(settings, "PAYNOW_KEY", "k")
    monkeypatch.setattr(payments, "POLL_EVERY", 0)
    monkeypatch.setattr(payments.requests, "post", lambda url, **kw: NS(text="status=Ok&pollurl=https%3A%2F%2Fp&browserurl=&hash=X") if "remote" in url else NS(text="status=Paid"))
    ok, msg, pay = payments.start(p, "BASIC", "0771234567")
    assert ok and pay["poll_url"] == "https://p"
    got = []
    payments.watch(pay["id"], p, "BASIC", pay["poll_url"], lambda ph, t: got.append(t))
    end = time.time() + 5
    while not got and time.time() < end:
        time.sleep(0.05)
    assert store.user(p)["plan"] == "BASIC" and "Payment received" in got[0]


# ---------------------------------------------------------------------------------------------- flows
class FakeWA:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        if name.startswith("send_") or name == "upload_media":
            return lambda *a, **k: self.log.append((name, a, k)) or "id"
        raise AttributeError(name)


class FakeBot:
    def __init__(self):
        self.wa, self.said, self.delivered = FakeWA(), [], []

    def reply(self, chat, text, quote=None):
        self.said.append((chat, text))

    def deliver(self, chat, text):
        self.delivered.append((chat, text))


def msg(chat, text, mtype="text"):
    return NS(chat_id=chat, text=text, type=mtype, name="Ann", media=None)


def test_onboarding_end_to_end_with_referral(monkeypatch):
    monkeypatch.setenv("FUNDO_ONBOARDING", "1")
    monkeypatch.setattr(flows.media if hasattr(flows, "media") else media, "generate_image", media.generate_image)
    ref_owner, chat = phone(), phone()
    code = store.new_referral_code(ref_owner)
    bot = FakeBot()
    assert flows.handle(bot, msg(chat, f"Hi {code}"), f"Hi {code}")                       # welcome + accept button, nothing else yet
    assert any(c[0] == "send_buttons" and "Accept" in str(c[1]) for c in bot.wa.log) and not store.user(chat)["welcomed"]
    flows.handle(bot, msg(chat, "/fd accept"), "/fd accept")
    assert store.user(chat)["welcomed"] and store.user(chat)["referred_by"] == ref_owner and any("friend joined" in t for _, t in bot.delivered)
    flows.handle(bot, msg(chat, "Tendai Moyo"), "Tendai Moyo")
    flows.handle(bot, msg(chat, "/fd lvl:olevel"), "/fd lvl:olevel")
    flows.handle(bot, msg(chat, "/fd grade:2"), "/fd grade:2")
    assert store.user(chat)["name"] == "Tendai Moyo" and store.user(chat)["grade"] == "Form 3"
    flows.handle(bot, msg(chat, "prince edward"), "prince edward")
    pick = [c for c in bot.wa.log if c[0] == "send_list" and "school" in str(c[1])][-1]
    assert "Prince Edward" in str(pick[1])
    flows.handle(bot, msg(chat, "/fd sch:0"), "/fd sch:0")
    assert "Prince Edward" in store.user(chat)["school"] and any("All set" in t for _, t in bot.said)
    assert not flows.handle(bot, msg(chat, "what is photosynthesis?"), "what is photosynthesis?")   # normal questions go to the agent


def test_account_plans_redeem_and_admin(monkeypatch):
    a, owner = phone(), phone()
    monkeypatch.setattr(settings, "OWNER_IDS", {owner})
    monkeypatch.setattr(flows, "OWNER_IDS", {owner})
    bot = FakeBot()
    assert flows.handle(bot, msg(a, "plans"), "plans") and "STARTER" in bot.said[-1][1]
    assert flows.handle(bot, msg(a, "usage"), "usage") and "Your plan: FREE" in bot.said[-1][1]
    flows.handle(bot, msg(owner, "/gift PRO 1"), "/gift PRO 1")
    code = bot.said[-1][1].split("*")[1]
    flows.handle(bot, msg(a, f"redeem {code}"), f"redeem {code}")
    assert store.user(a)["plan"] == "PRO"
    assert not flows.handle(bot, msg(a, "/gift BASIC"), "/gift BASIC")           # students cannot use admin commands (falls through to the agent)
    flows.handle(bot, msg(owner, f"/block {a}"), f"/block {a}")
    assert store.user(a)["blocked"] == 1
    n = len(bot.said)
    assert flows.handle(bot, msg(a, "hello"), "hello") and len(bot.said) == n          # blocked: swallowed, no reply
    flows.handle(bot, msg(owner, f"/unblock {a}"), f"/unblock {a}")
    flows.handle(bot, msg(owner, f"/grant {a} STARTER 10"), f"/grant {a} STARTER 10")
    assert store.user(a)["plan"] == "STARTER" and bot.delivered[-1][0] == a
    flows.handle(bot, msg(owner, "/broadcast Exams start soon"), "/broadcast Exams start soon")
    assert any(c == a and "Exams start soon" in t for c, t in bot.delivered)


def test_mock_exam_menu_paginates_subjects(monkeypatch):
    monkeypatch.setenv("FUNDO_ONBOARDING", "0")
    chat, bot = phone(), FakeBot()
    flows.handle(bot, msg(chat, "/fd mock"), "/fd mock")
    flows.handle(bot, msg(chat, "/fd mb:ZIMSEC"), "/fd mb:ZIMSEC")
    flows.handle(bot, msg(chat, "/fd ml:O-Level"), "/fd ml:O-Level")
    lists = [c for c in bot.wa.log if c[0] == "send_list"]
    rows = lists[-1][1][3]
    assert len(rows) <= 10 and rows[-1][1].startswith("More")
    flows.handle(bot, msg(chat, f"/fd {rows[-1][0][3:]}"), f"/fd {rows[-1][0][3:]}")
    assert [c for c in bot.wa.log if c[0] == "send_list"][-1][1][3][0][0] == "fd:ms:8"


def test_limit_reached_blocks_study_tools(monkeypatch):
    chat, bot = phone(), FakeBot()
    plans.consume(chat, "pdf")                                                  # FREE: 1 PDF a day
    flows.handle(bot, msg(chat, "/fd project"), "/fd project")
    assert "used all" in bot.said[-1][1]
    tok = current_chat_id.set(chat)
    try:
        assert "LIMIT REACHED" in ftools.make_project_pdf({"subject": "History"})["error"]
    finally:
        current_chat_id.reset(tok)


def test_no_secrets_from_the_old_bot_are_shipped():
    root = Path(__file__).resolve().parents[1]
    blob = "".join(p.read_text(errors="ignore") for p in root.rglob("*") if p.is_file() and p.suffix in (".py", ".md", ".json", ".env", ".example", ".yaml", ".yml") and "tests" not in p.parts)
    for needle in ("darex@123", "darexmucheri", "cluster0.uwf6z"):
        assert needle not in blob


# ---------------------------------------------------------------------------------------------- the "arguments must be valid JSON" bug
def test_broken_tool_call_arguments_are_repaired_everywhere():
    from agent import memory
    assert memory.valid_args('{"a": 1}') == '{"a": 1}' and memory.valid_args('{"a": ') == "{}" and memory.valid_args("[1]") == "{}" and memory.valid_args(None) == "{}"
    msgs = [{"role": "user", "content": "x"}, {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {"name": "shell", "arguments": '{"command": "ec'}}]},
            {"role": "tool", "tool_call_id": "1", "content": "bad args"}]
    fixed = memory.repair(msgs)
    assert fixed[1]["tool_calls"][0]["function"]["arguments"] == "{}" and msgs[1]["tool_calls"][0]["function"]["arguments"].startswith('{"command')


def test_poisoned_chat_heals_itself_without_reset(monkeypatch):
    from agent import core, memory
    chat = phone()
    memory.append_many(chat, [{"role": "user", "content": "build"}, {"role": "assistant", "content": "old"}])
    calls = {"n": 0}

    def fake_call(messages, tools, model=None, patient=True):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Error code: 400 - BadRequestError: Assistant tool call arguments must be valid JSON")
        assert len(messages) == 2                                              # system + the user's message only: poisoned history dropped
        return NS(content="All good now.", tool_calls=None)
    monkeypatch.setattr(core, "_call_model", fake_call)
    out = core.agent("hello again", chat, "Ann", route=False)
    assert out == "All good now." and calls["n"] == 2


# ---------------------------------------------------------------------------------------------- MongoDB mirror
class FakeColl:
    def __init__(self):
        self.docs = {}

    def replace_one(self, filt, doc, upsert=False):
        key = next(iter(filt.values()))
        self.docs[str(key)] = dict(doc)

    def find(self, q):
        return [{"_id": k, **v} if "_id" not in v else v for k, v in self.docs.items()]


class FakeMongo(dict):
    def __missing__(self, k):
        self[k] = FakeColl()
        return self[k]


@pytest.fixture
def fake_mongo(monkeypatch):
    from fundo import mongo
    db = FakeMongo()
    monkeypatch.setattr(mongo, "_db", lambda: db)
    monkeypatch.setattr(mongo, "URI", "mongodb://fake")
    return db


def test_mongo_mirrors_users_library_payments_and_restores(fake_mongo):
    from fundo import mongo
    p = phone()
    plans.activate(p, "BASIC")
    store.update(p, name="Tendai", grade="Form 3")
    mid = store.add_material(category="paper", board="ZIMSEC", level="olevel", subject="Maths", year="2022", title="Maths P1 2022", url="https://cdn.example/x.pdf", status="approved")
    pid = store.add_payment(p, "ref", "BASIC", 3, "manual", "", status="proof")
    mongo.flush()
    doc = fake_mongo["users"].docs[p]
    assert doc["plan"] == "BASIC" and doc["name"] == "Tendai" and doc["credits"] == 1000 and doc["planExpiresAt"] is not None
    mdoc = next(iter(fake_mongo["materials"].docs.values()))
    assert mdoc["approved"] is True and mdoc["url"] == "https://cdn.example/x.pdf" and mdoc["level"] == "olevel"
    assert str(pid) in fake_mongo["fundo_payments"].docs
    # round trip: what comes back from Mongo equals what we stored
    back = mongo.doc_to_user(doc)
    assert back["plan"] == "BASIC" and back["usage"] == store.user(p)["usage"] and abs(back["plan_expires_at"] - store.user(p)["plan_expires_at"]) < 1


def test_mongo_imports_old_fundo_documents(fake_mongo):
    from fundo import mongo
    old_user = {"_id": "u1", "phone": "263771110001", "plan": "PRO", "credits": 5000, "extraMessages": 7, "name": "Old Student", "grade": "Form 4", "welcomed": True,
                "usage": {"chatToday": 4, "chatMonth": 90, "lastDayReset": "2026-12-01"}, "referredUsers": ["x"]}
    old_mat = {"_id": "m1", "category": "marking_scheme", "level": "olevel", "grade": "Form 4", "subject": "Physics", "title": "Physics MS 2021", "url": "https://cdn.example/p.pdf", "approved": True}
    old_q = {"_id": "q1", "subject": "Physics", "level": "O-Level", "questionText": "State Ohm's law in full", "marks": 2, "topic": "Electricity", "questionType": "structured", "year": 2021}
    fake_mongo["users"].docs["u1"], fake_mongo["materials"].docs["m1"], fake_mongo["examquestions"].docs["q1"] = old_user, old_mat, old_q
    assert mongo.pull(("users", "materials", "questions")) == 3
    u = store.user("263771110001")
    assert u["plan"] == "PRO" and u["extra_messages"] == 7 and u["welcomed"] == 1 and u["usage"]["m"]["chat"] == 90
    m = next(x for x in store.materials("approved", subject="Physics") if x["title"] == "Physics MS 2021")
    assert m["category"] == "marking" and m["url"].endswith("p.pdf") and m["ref"] == "m1"
    assert any("Ohm" in q["text"] for q in store.questions(subject="Physics"))
    assert mongo.pull(("users", "materials", "questions")) == 0                      # idempotent


# ---------------------------------------------------------------------------------------------- library: CDN files, requests, natural language
def test_cdn_material_downloads_on_first_use(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "DIR", tmp_path)
    mid = store.add_material(category="textbook", board="ZIMSEC", level="olevel", subject="Biology", title=f"Biology Form 3 {uuid.uuid4().hex[:4]}", url="https://cdn.example/bio.pdf", status="approved")
    import requests

    class R:
        def raise_for_status(self): pass
        def iter_content(self, n): yield b"%PDF-1.4 fake"
        def __enter__(self): return self
        def __exit__(self, *a): pass
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **k: calls.append(url) or R())
    m = store.material(mid)
    f = library.path_of(m)
    assert f.read_bytes().startswith(b"%PDF") and library.path_of(m) == f and len(calls) == 1      # cached afterwards


def test_smart_search_is_forgiving():
    tag = uuid.uuid4().hex[:6]
    store.add_material(category="textbook", board="ZIMSEC", level="olevel", grade="Form 3", subject="Mathematics", title=f"Mathematics Form 3 Textbook {tag}", url="https://x/y.pdf", status="approved")
    store.add_material(category="paper", board="ZIMSEC", level="olevel", subject="Mathematics", year="2021", title=f"Mathematics Paper 1 2021 {tag}", url="https://x/z.pdf", status="approved")
    hits = library.smart_search(f"I want the maths form 3 textbook {tag}")
    assert hits and "Textbook" in hits[0]["title"]
    assert library.smart_search("zzzzzz-nothing") == [] or all("zzzzzz" not in h["title"] for h in library.smart_search("zzzzzz-nothing"))


def test_student_asks_for_a_book_gets_it_or_a_request(monkeypatch):
    chat, bot = phone(), FakeBot()
    sent = []
    monkeypatch.setattr(flows.send, "file", lambda c, path, caption="", kind=None: sent.append((c, str(path))) or True)
    monkeypatch.setattr(library, "path_of", lambda m: Path("/tmp/" + m["title"]))
    tag = uuid.uuid4().hex[:8]
    store.add_material(category="textbook", board="ZIMSEC", level="olevel", grade="Form 2", subject="Geography", title=f"Geography Form 2 Textbook {tag}", url="https://x/g.pdf", status="approved")
    assert flows.handle(bot, msg(chat, f"i want the geography form 2 textbook {tag}"), f"i want the geography form 2 textbook {tag}")
    assert sent and tag in sent[0][1]
    owner = phone()
    monkeypatch.setattr(flows, "OWNER_IDS", {owner})
    notified = []
    monkeypatch.setattr(flows, "notify_owners", lambda t: notified.append(t))
    assert flows.handle(bot, msg(chat, "send me the quantum basket weaving textbook"), "send me the quantum basket weaving textbook")
    assert "request" in bot.said[-1][1] and notified and "basket" in notified[0]
    assert store.requests() and store.requests()[0]["phone"] == chat


def test_numbered_menu_and_number_selection(monkeypatch):
    chat, bot = phone(), FakeBot()
    flows.send_menu(bot, chat)
    body = [c for c in bot.wa.log if c[0] == "send_list"][-1][1][1]
    assert "*1.*" in body and "*18.*" in body and len(body) <= 1024 and "Past exam papers" in body
    flows.handle(bot, msg(chat, "9"), "9")
    assert any("Past exam papers" in t for _, t in bot.said)                          # 9 = past papers
    flows.handle(bot, msg(chat, "9"), "9")                                              # no longer in menu mode: a plain number is not a command


def test_mock_exam_natural_language_runs_the_exam_builder(monkeypatch):
    chat, bot = phone(), FakeBot()
    ran = []
    monkeypatch.setattr(flows, "_run_mockreq", lambda b, m, t: ran.append(t))
    flows.handle(bot, msg(chat, "make me a mock exam for maths paper 1 algebra"), "make me a mock exam for maths paper 1 algebra")
    assert ran


# ---------------------------------------------------------------------------------------------- payments by proof of payment
def test_manual_payment_proof_goes_to_admin_and_approval_activates(monkeypatch):
    owner, chat = phone(), phone()
    monkeypatch.setattr(flows, "OWNER_IDS", {owner})
    monkeypatch.setattr(settings, "OWNER_IDS", {owner})
    monkeypatch.setattr(settings, "PAYNOW_ID", "")
    bot = FakeBot()
    bot.wa.download_media = lambda mid, cap: (b"\x89PNG fake", "image/png")
    flows.handle(bot, msg(chat, "/fd buy:BASIC"), "/fd buy:BASIC")                    # Paynow off -> manual instructions
    assert any("screenshot" in t for _, t in bot.said) and flows._state(chat)["step"] == "proof"
    m = msg(chat, "", "image")
    m.media = {"kind": "image", "id": "MID"}
    assert flows.handle_media(bot, m)
    pid = store.payments("proof")[-1]["id"]
    assert any(c == owner and "Payment proof" in t for c, t in bot.delivered)
    flows.handle(bot, msg(owner, f"/approvepay {pid}"), f"/approvepay {pid}")
    assert store.user(chat)["plan"] == "BASIC" and any(c == chat and "Payment confirmed" in t for c, t in bot.delivered)
    pid2 = store.add_payment(chat, "r2", "PRO", 10, "manual", "", status="proof")
    flows.handle(bot, msg(owner, f"/rejectpay {pid2} blurry"), f"/rejectpay {pid2} blurry")
    assert store.user(chat)["plan"] == "BASIC" and any("blurry" in t for _, t in bot.delivered)


def test_paynow_failure_falls_back_to_proof(monkeypatch):
    chat, bot = phone(), FakeBot()
    monkeypatch.setattr(flows.payments, "start", lambda *a, **k: (False, "Paynow is down", {}))
    flows._set(chat, "pay", plan="STARTER")
    flows.handle(bot, msg(chat, "0771234567"), "0771234567")
    assert flows._state(chat)["step"] == "proof"


def test_free_users_get_upgrade_nudges_paid_do_not():
    a, b = phone(), phone()
    assert "STARTER" in plans.upsell_text(store.user(a), "pdf")
    assert plans.upsell_text(store.user(a), "pdf") is None                              # rate limited
    plans.activate(b, "PRO")
    assert plans.upsell_text(store.user(b), "pdf") is None
    for _ in range(21):
        plans.consume(a, "chat")
    assert "4 chats" in plans.low_usage_warning(a) and plans.low_usage_warning(a) is None
    assert "STARTER" in plans.limit_message(store.user(a), "chat") and "$1" in plans.limit_message(store.user(a), "chat")
