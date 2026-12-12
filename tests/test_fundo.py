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
        assert "shell" not in tools.select("build me a website")
        assert "LOCKED" in tools.execute("shell", {"command": "echo hi"})["error"]
        assert {"make_project_pdf", "quiz"} <= tools.select("make me a quiz and a project")
        plans.activate(p, "PRO")
        assert "shell" in tools.select("build me a website")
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


def test_mock_exam_makes_paper_and_scheme(monkeypatch, tmp_path):
    stub_llm(monkeypatch, lambda s, u: "1. What is 2+2? [2]" if "question paper" in u and "Here is" not in u else "1. 4 [2]")
    monkeypatch.setattr(study, "OUT", tmp_path)
    subs = study.exam_subjects("ZIMSEC", "O-Level")
    assert "Mathematics" in subs and len(subs) > 20
    paper = study.exam_papers("ZIMSEC", "O-Level", "Mathematics")[0]
    q, s = study.mock_exam_pdf({"name": "T"}, "ZIMSEC", "O-Level", "Mathematics", paper)
    assert q.is_file() and s.is_file() and q != s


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
