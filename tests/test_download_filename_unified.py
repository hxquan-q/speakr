"""T04: Speakr downloads share the delivery platform document naming rules.

Original downloads (transcript txt/md, with or without templates, and the
Markdown export) and summary downloads (md/docx) use
``<title>_<date>_<people>_原文|摘要.<ext>``.  The basename is the same as the
delivery platform document for that recording; only the extension differs.
Notes, chat and audio downloads keep their previous names.
"""

import json
import os
import sys
import uuid
from datetime import datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.api.recordings as rec_module
from src.app import app, db
from src.models import Recording, User
from src.models.templates import TranscriptTemplate
from src.services.delivery_sync_documents import build_payload
from tests.support import login_client

app.config["WTF_CSRF_ENABLED"] = False

_client = partial(login_client, app)
MEETING = datetime(2026, 12, 24, 6, 0)
_PREFIX = "dlfn"
_DIARIZED = json.dumps([
    {"speaker": "Alice", "sentence": "Hello there", "start_time": 0, "end_time": 1},
])


@pytest.fixture
def world():
    state = {"users": [], "recordings": [], "templates": []}
    with app.app_context():
        suffix = uuid.uuid4().hex[:8]
        user = User(username=f"{_PREFIX}_{suffix}",
                    email=f"{_PREFIX}_{suffix}@local.test", password="x",
                    timezone="UTC")
        db.session.add(user)
        db.session.commit()
        state["users"].append(user.id)
        user_id = user.id

    def add_recording(**overrides):
        values = dict(
            user_id=user_id, status="COMPLETED",
            audio_path="local://dlfn/audio.wav", original_filename="orig.wav",
            mime_type="audio/x-wav", title="Weekly Sync",
            transcription="hello", summary="summary body",
            created_at=MEETING, meeting_date=MEETING,
        )
        values.update(overrides)
        with app.app_context():
            recording = Recording(**values)
            db.session.add(recording)
            db.session.commit()
            state["recordings"].append(recording.id)
            return recording.id

    def add_template(name, template, is_default=False):
        with app.app_context():
            row = TranscriptTemplate(user_id=user_id, name=name, template=template,
                                     is_default=is_default)
            db.session.add(row)
            db.session.commit()
            state["templates"].append(row.id)
            return row.id

    yield {"user_id": user_id, "add_recording": add_recording,
           "add_template": add_template}

    with app.app_context():
        for rid in state["recordings"]:
            Recording.query.filter_by(id=rid).delete()
        for tid in state["templates"]:
            TranscriptTemplate.query.filter_by(id=tid).delete()
        for uid in state["users"]:
            User.query.filter_by(id=uid).delete()
        db.session.commit()


def _filename(resp):
    assert resp.status_code == 200, resp.data[:200]
    header = resp.headers["Content-Disposition"]
    for marker in ("filename*=UTF-8''", "filename*=utf-8''"):
        if marker in header:
            return unquote(header.split(marker, 1)[1].split(";", 1)[0])
    return header.split('filename="', 1)[1].split('"', 1)[0]


def _transcript(client, rid, fmt):
    query = "?format=md" if fmt == "md" else ""
    return client.get(f"/recording/{rid}/download/transcript{query}")


def _summary(client, rid, fmt):
    query = "?format=md" if fmt == "md" else ""
    return client.get(f"/recording/{rid}/download/summary{query}")


@pytest.mark.parametrize("title, participants, expected", [
    ("周会", "张三, 李四", "周会_2026-12-24_张三、李四_原文"),
    ("周会", "张三，李四", "周会_2026-12-24_张三、李四_原文"),
    ("周会", None, "周会_2026-12-24_原文"),
    ("Weekly sync", "张三, 李四", "Weekly sync_2026-12-24_张三、李四_原文"),
])
def test_transcript_txt_and_md_use_unified_filename(world, title, participants, expected):
    rid = world["add_recording"](title=title, participants=participants)
    client = _client(world["user_id"])
    assert _filename(_transcript(client, rid, "txt")) == f"{expected}.txt"
    assert _filename(_transcript(client, rid, "md")) == f"{expected}.md"


def test_template_exports_keep_unified_name_without_template_name_or_formatted(world):
    world["add_template"]("DefaultTmpl", "DEF {{speaker}}={{text}}", is_default=True)
    chosen = world["add_template"]("ChosenTmpl", "PICK {{speaker}}/{{text}}")
    rid = world["add_recording"](title="周会", participants="张三, 李四",
                                 transcription=_DIARIZED)
    client = _client(world["user_id"])
    expected = "周会_2026-12-24_张三、李四_原文"
    for fmt in ("txt", "md"):
        resp = _transcript(client, rid, fmt)
        assert _filename(resp) == f"{expected}.{fmt}"
        assert "DEF Alice=Hello there" in resp.get_data(as_text=True)
        cd = resp.headers["Content-Disposition"]
        for old in ("DefaultTmpl", "ChosenTmpl", "_formatted"):
            assert old not in cd
    explicit = client.get(
        f"/recording/{rid}/download/transcript?template_id={chosen}")
    assert _filename(explicit) == f"{expected}.txt"
    assert "PICK Alice/Hello there" in explicit.get_data(as_text=True)
    cd = explicit.headers["Content-Disposition"]
    for old in ("ChosenTmpl", "_formatted"):
        assert old not in cd
    explicit_md = client.get(
        f"/recording/{rid}/download/transcript?template_id={chosen}&format=md")
    assert _filename(explicit_md) == f"{expected}.md"
    assert "PICK Alice/Hello there" in explicit_md.get_data(as_text=True)
    assert "ChosenTmpl" not in explicit_md.headers["Content-Disposition"]


def test_summary_md_and_docx_use_unified_filename(world):
    rid = world["add_recording"](title="周会", participants="张三, 李四")
    client = _client(world["user_id"])
    assert _filename(_summary(client, rid, "md")) == "周会_2026-12-24_张三、李四_摘要.md"
    docx = _summary(client, rid, "docx")
    assert _filename(docx) == "周会_2026-12-24_张三、李四_摘要.docx"
    assert "wordprocessingml" in docx.headers["Content-Type"]
    assert "summary-" not in docx.headers["Content-Disposition"]


@pytest.mark.parametrize("participants", [None, "", "   "])
def test_absent_participants_omit_the_people_segment(world, participants):
    rid = world["add_recording"](title="周会", participants=participants)
    client = _client(world["user_id"])
    assert _filename(_transcript(client, rid, "txt")) == "周会_2026-12-24_原文.txt"
    assert _filename(_summary(client, rid, "md")) == "周会_2026-12-24_摘要.md"
    assert _filename(_summary(client, rid, "docx")) == "周会_2026-12-24_摘要.docx"


@pytest.mark.parametrize("title", [None, "", "   "])
def test_empty_title_falls_back_to_recording_id(world, title):
    rid = world["add_recording"](title=title, participants="张三")
    client = _client(world["user_id"])
    fallback = f"Recording {rid}_2026-12-24_张三"
    assert _filename(_transcript(client, rid, "txt")) == f"{fallback}_原文.txt"
    assert _filename(_summary(client, rid, "md")) == f"{fallback}_摘要.md"
    assert _filename(_summary(client, rid, "docx")) == f"{fallback}_摘要.docx"


@pytest.mark.parametrize("title, expect_people_etc", [
    ("超长标题" * 43, False),
    ("周会", True),
])
def test_overlong_names_are_truncated_to_at_most_255(world, title, expect_people_etc):
    people_names = [f"参会人员{i:02d}" for i in range(40)]
    people = ", ".join(people_names)
    rid = world["add_recording"](title=title, participants=people)
    client = _client(world["user_id"])
    names = {
        "transcript.txt": _filename(_transcript(client, rid, "txt")),
        "transcript.md": _filename(_transcript(client, rid, "md")),
        "summary.md": _filename(_summary(client, rid, "md")),
        "summary.docx": _filename(_summary(client, rid, "docx")),
    }
    for key, name in names.items():
        assert len(name) <= 255, (key, name)
        assert "2026-12-24" in name
        assert name.endswith({
            "transcript.txt": "_原文.txt", "transcript.md": "_原文.md",
            "summary.md": "_摘要.md", "summary.docx": "_摘要.docx",
        }[key])
    if expect_people_etc:
        for name in names.values():
            assert "等" in name
    full = f"{title}_2026-12-24_{'、'.join(people_names)}_原文.txt"
    assert len(full) > 255
    assert len(names["transcript.txt"]) < len(full)


def test_download_basenames_match_the_delivery_platform_document_names(world):
    rid = world["add_recording"](title="周会", participants="张三, 李四",
                                 transcription="正文原文", summary="正文摘要")
    client = _client(world["user_id"])
    with app.test_request_context("/"):
        recording = db.session.get(Recording, rid)
        payload, code = build_payload(recording)
    assert code is None
    platform = {doc["kind"]: doc["filename"] for doc in payload["documents"]}
    assert platform == {
        "transcript": "周会_2026-12-24_张三、李四_原文.md",
        "summary": "周会_2026-12-24_张三、李四_摘要.md",
    }
    transcript_txt = _filename(_transcript(client, rid, "txt"))
    transcript_md = _filename(_transcript(client, rid, "md"))
    summary_md = _filename(_summary(client, rid, "md"))
    summary_docx = _filename(_summary(client, rid, "docx"))
    assert transcript_md == platform["transcript"]
    assert summary_md == platform["summary"]
    assert transcript_txt.endswith(".txt")
    assert summary_docx.endswith(".docx")
    assert os.path.splitext(transcript_txt)[0] == os.path.splitext(platform["transcript"])[0]
    assert os.path.splitext(summary_docx)[0] == os.path.splitext(platform["summary"])[0]


def test_notes_chat_and_audio_downloads_keep_their_previous_names(world):
    rid = world["add_recording"](title="Weekly Sync", notes="my notes")
    client = _client(world["user_id"])
    notes = client.get(f"/recording/{rid}/download/notes")
    assert _filename(notes) == "notes-Weekly-Sync.docx"
    assert notes.headers["Content-Disposition"] == 'attachment; filename="notes-Weekly-Sync.docx"'
    messages = [{"role": "user", "content": "hi"}]
    chat = client.post(f"/recording/{rid}/download/chat", json={"messages": messages})
    assert _filename(chat) == "chat-Weekly-Sync.docx"
    assert chat.headers["Content-Disposition"] == 'attachment; filename="chat-Weekly-Sync.docx"'
    chat_response = client.post(
        f"/recording/{rid}/download/chat",
        json={"messages": messages, "scope": "response"})
    assert _filename(chat_response) == "chat-Weekly-Sync-response.docx"

    class FakeAudioStorage:
        def get_audio_delivery(self, audio_path, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(
                mode="redirect_url", url="https://storage.example.test/audio.wav")

    storage = FakeAudioStorage()
    with patch.object(rec_module, "get_storage_service", return_value=storage):
        resp = client.get(f"/audio/{rid}?download=true")
    assert resp.status_code == 302
    assert storage.kwargs["download_name"] == "Weekly Sync.wav"
