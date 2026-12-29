"""Guards for the consolidated default summary prompt.

The default summary prompt used to be copy-pasted in four places (init_db seed,
two processing.py fallbacks, the account-page render). They now all reference
src.config.prompts.DEFAULT_SUMMARY_PROMPT. These tests make sure the constant
stays meaningful and that a fresh database seeds exactly that value, so the
single source of truth can't silently drift from what installs actually get.
"""

import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config.prompts import DEFAULT_SUMMARY_PROMPT


def test_default_summary_prompt_is_meaningful():
    """The constant must be non-trivial markdown with the new seven sections,
    in order, so an accidental empty/garbled edit is caught."""
    assert isinstance(DEFAULT_SUMMARY_PROMPT, str)
    assert DEFAULT_SUMMARY_PROMPT.strip(), "default summary prompt must not be empty"

    headings = (
        "## Meeting Time", "## Topic", "## Key Points", "## Conclusions",
        "## Next Steps", "## Suggestions", "## Speakers",
    )
    positions = []
    for heading in headings:
        assert heading in DEFAULT_SUMMARY_PROMPT, f"missing expected section: {heading}"
        positions.append(DEFAULT_SUMMARY_PROMPT.index(heading))
    assert positions == sorted(positions), "sections are not in the required order"

    for stale in ("### Minutes", "Key Issues Discussed", "responsible party"):
        assert stale not in DEFAULT_SUMMARY_PROMPT, f"stale section still present: {stale}"


def test_chinese_and_english_headings_are_pinned():
    """AC-1 / F1: the heading rule is fixed by the heading language, independent
    of the body language. Chinese output pins the Chinese headings; any other
    language (English, French, ...) pins the English headings; the arbitrary
    output language must not be allowed to translate the headings."""
    prompt = DEFAULT_SUMMARY_PROMPT
    assert (
        "会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人" in prompt
    )
    assert (
        "Meeting Time / Topic / Key Points / Conclusions / Next Steps / "
        "Suggestions / Speakers"
    ) in prompt
    lower = prompt.lower()
    assert "chinese" in lower
    assert "other language" in lower
    # F1: headings must follow the fixed rule, not an arbitrary output language
    # (e.g. French headings). Only the body follows the output language.
    assert not re.search(
        r"write\s+(?:the\s+)?headings\s+(?:and\s+content\s+)?in\s+the\s+"
        r"(?:output|user'?s?)\s+language",
        lower,
    ), "headings must follow the fixed rule, not the arbitrary output language"
    assert "output language" in lower
    assert "language of the transcript" in lower


def test_meeting_time_comes_from_context_and_is_never_invented():
    """AC-1 / F2: the meeting time is read from the context's Recording date /
    Recording time (local) fields (never Current date); a date without a time
    is written as the date only; when neither is present the summary says the
    meeting time is not given; dates and times are never invented."""
    prompt = DEFAULT_SUMMARY_PROMPT
    match = re.search(r"## Meeting Time\s*\n(.*?)(?:\n## |\Z)", prompt, re.DOTALL)
    assert match, "missing Meeting Time section"
    section = match.group(1)

    assert re.search(r"Recording date\b", prompt), (
        "Meeting Time must reference the context's Recording date field"
    )
    assert re.search(r"Recording time \(local\)", prompt), (
        "Meeting Time must reference the context's Recording time (local) field"
    )

    # Current date may only be mentioned to exclude it, never as the source.
    for found in re.finditer(r"current date", prompt, re.IGNORECASE):
        window = prompt[max(0, found.start() - 60): found.end() + 60]
        assert re.search(
            r"\b(?:not|never|instead|rather|don't|do not|exclude|excluding)\b",
            window, re.IGNORECASE,
        ), (
            "meeting time must come from Recording date / Recording time "
            "(local), not from Current date"
        )

    # Date-only: write the date and omit the time.
    assert re.search(
        r"only\s+(?:the\s+|a\s+)?date|date[\s-]only|just\s+(?:the\s+)?date|"
        r"without\s+(?:a\s+)?time|no\s+time|omit(?:ting)?\s+(?:the\s+)?time",
        section, re.IGNORECASE,
    ), "missing date-only rule (write only the date, without a time)"

    # Neither date nor time given: state that it is not specified/given.
    assert re.search(
        r"(?:state|say|write)[^.\n]{0,100}"
        r"(?:not\s+(?:specified|given|provided|available|mentioned)|missing)",
        section, re.IGNORECASE,
    ), "missing rule for when no meeting time is given"

    # Never invent dates or times.
    assert re.search(
        r"(?:never|do not|don't)\s+(?:invent|make up|fabricate|guess)"
        r"[^.\n]{0,60}(?:date|time)",
        prompt, re.IGNORECASE,
    ), "missing rule: never invent dates or times"


def test_only_transcript_facts_are_used():
    """AC-1: the prompt must forbid inventing details, decisions, owners,
    tasks or dates."""
    prompt = DEFAULT_SUMMARY_PROMPT
    assert re.search(r"use only what the transcript and context say", prompt, re.IGNORECASE)
    assert re.search(r"never invent", prompt, re.IGNORECASE)
    for item in ("details", "decisions", "owners", "tasks", "dates"):
        assert item in prompt.lower(), f"missing no-invention item: {item}"


def test_suggestions_are_advice_not_meeting_facts():
    """AC-1 / F3: Suggestions give practical advice based on the discussion,
    are never presented as meeting facts or decisions, and say in one line when
    the discussion has nothing to base suggestions on."""
    match = re.search(
        r"## Suggestions\s*\n(.*?)(?:\n## |\nRules:|\Z)",
        DEFAULT_SUMMARY_PROMPT, re.DOTALL,
    )
    assert match, "missing Suggestions section"
    section = match.group(1)
    assert "discussion" in section.lower(), (
        "suggestions must be based on the discussion"
    )
    assert re.search(
        r"(?:not|never|do not|don't)[^.\n]{0,80}"
        r"(?:facts?|decisions?|decided|resolutions?|conclusions?)",
        section, re.IGNORECASE,
    ), "suggestions must not be presented as meeting facts or decisions"
    assert re.search(r"one line|single line", section, re.IGNORECASE), (
        "missing the one-line note for when there is nothing to suggest"
    )
    assert re.search(
        r"not\s+(?:mentioned|discussed|enough|sufficient)|nothing|"
        r"no\s+(?:content|suggestions?|basis)|insufficient",
        section, re.IGNORECASE,
    ), "missing rule for when the discussion does not support suggestions"


def test_short_recording_allows_one_or_two_sentences():
    """AC-1 / F4: a very short recording with little content is summarized in
    one or two sentences instead of the seven sections: no section headings and
    no padding."""
    prompt = DEFAULT_SUMMARY_PROMPT
    assert re.search(r"one or two sentences", prompt, re.IGNORECASE)

    # Replaces the seven sections instead of filling them in.
    assert re.search(
        r"(?:instead of|rather than)[^.\n]{0,80}sections?|"
        r"(?:replace|skip|omit)[^.\n]{0,80}(?:seven|all)\s*(?:seven)?\s*sections?",
        prompt, re.IGNORECASE,
    ), "short-recording rule must replace the seven sections"

    # No section headings for the one-or-two-sentence summary.
    assert re.search(
        r"(?:no|without|omit|skip|do not\s+(?:use|include|write|add))"
        r"[^.\n]{0,40}(?:section\s+)?headings?",
        prompt, re.IGNORECASE,
    ), "short-recording summary must not use section headings"

    # Do not pad.
    assert re.search(
        r"\bpad(?:ding|ded)?\b|"
        r"do not\s+(?:add|fill|stretch)[^.\n]{0,40}(?:content|filler|words?)",
        prompt, re.IGNORECASE,
    ), "short-recording rule must forbid padding"

    # F4: the opening allows the short-recording exception.
    opening = prompt.split("## Meeting Time")[0]
    assert re.search(
        r"(?:unless|except|if)[^.\n]{0,100}short", opening, re.IGNORECASE
    ), "the opening must allow the short-recording exception"


def test_substantial_meeting_must_not_be_summarized_too_short():
    """AC-1: when the content is substantial the prompt forbids dropping
    content and requires enough detail in every section."""
    assert "do not make the summary too short" in DEFAULT_SUMMARY_PROMPT
    assert re.search(
        r"do not (?:drop|omit|cut) content to keep it brief", DEFAULT_SUMMARY_PROMPT
    )
    for detail in (
        "goals and background",
        "key facts/figures/nuances",
        "conclusions",
        "next steps",
        "suggestions",
    ):
        assert detail in DEFAULT_SUMMARY_PROMPT, f"missing required detail: {detail}"


def test_no_word_limit_and_output_language_follows_the_system_or_transcript():
    """AC-1 / AC-4: the prompt sets no word limit of its own (actual length is
    capped by SUMMARY_MAX_TOKENS) and defers the output language instead of
    hardcoding Chinese or English output."""
    prompt = DEFAULT_SUMMARY_PROMPT
    assert "there is no word limit in this prompt" in prompt.lower()
    assert re.search(r"output language[^.\n]{0,80}system", prompt, re.IGNORECASE)
    assert "language of the transcript" in prompt.lower()
    # The output-language instruction itself is added by the existing code path.
    assert "Language Requirement" not in prompt


def test_speakers_lists_each_speaker_with_a_brief_summary():
    """AC-1 / R1-F6 / R1-F7: the Speakers section lists each speaker (name if
    known, otherwise the label) and then gives, under each speaker, a brief one
    or two sentence summary of what that speaker mainly said or argued."""
    match = re.search(r"## Speakers\s*\n(.*?)(?:\nRules:|\Z)", DEFAULT_SUMMARY_PROMPT, re.DOTALL)
    assert match, "missing Speakers section"
    section = match.group(1)
    lower = section.lower()

    # Still lists every speaker, names if known otherwise labels.
    assert re.search(r"list each speaker|each speaker", lower), (
        "Speakers must list each speaker in the transcript"
    )
    assert re.search(
        r"names? if known[^.\n]{0,60}(?:otherwise|else)[^.\n]{0,40}labels?",
        lower,
    ), "Speakers must use names if known, otherwise labels"

    # NEW (R1-F6): per-speaker summary of what they mainly said/argued.
    assert re.search(r"under each speaker|each speaker[^.\n]{0,60}summar", lower), (
        "Speakers must summarize each speaker under their entry"
    )
    assert re.search(r"one or two sentences|1 or 2 sentences|one or two lines", lower), (
        "each speaker summary must be one or two sentences"
    )
    assert re.search(
        r"(?:what (?:that|each) speaker|what they)[^.\n]{0,40}(?:said|argued|proposed|expressed)",
        lower,
    ), "the speaker summary must say what that speaker mainly said or argued"
    assert re.search(r"briefly|short|brief", lower), (
        "the speaker summary must stay brief"
    )


def test_key_points_are_short_paragraphs_not_bullets():
    """AC-1 / R1-F8 / R1-F9: Key Points is the body of the meeting summary,
    written as short paragraphs (one per point: a statement sentence plus two or
    three sentences of background/facts/figures/disagreements), not short
    bullet phrases; no word floor is added; the Rules keep the
    substantial-meeting length rule."""
    match = re.search(r"## Key Points\s*\n(.*?)(?:\n## |\nRules:|\Z)", DEFAULT_SUMMARY_PROMPT, re.DOTALL)
    assert match, "missing Key Points section"
    section = match.group(1)
    lower = section.lower()

    assert "short paragraphs" in lower, "Key Points must be written as short paragraphs"
    assert re.search(r"one per point|one point per paragraph|each point[^.\n]{0,40}paragraph", lower), (
        "Key Points: one short paragraph per point"
    )
    assert re.search(
        r"two or three sentences|2 or 3 sentences", lower,
    ), "Key Points: each point expands with two or three sentences"
    assert re.search(r"background", lower), "Key Points: background is part of each point"
    assert re.search(r"key facts|facts|figures|data", lower), (
        "Key Points: key facts/figures are part of each point"
    )
    assert re.search(r"disagreements?|dissent|differences", lower), (
        "Key Points: disagreements are part of each point"
    )
    assert re.search(r"start each point with a sentence|first sentence[^.\n]{0,40}state", lower), (
        "Key Points: each point starts with a sentence stating it"
    )
    assert re.search(
        r"as many points[^.\n]{0,80}(?:content|needs)|as much length[^.\n]{0,80}(?:content|needs)|"
        r"content needs|as the content requires",
        lower,
    ), "Key Points: number of points and length scale with the content"
    assert "short bullets" not in lower, "the old 'short bullets' instruction must be gone"
    assert "as short bullets" not in DEFAULT_SUMMARY_PROMPT.lower()
    # No word floor is introduced for Key Points.
    assert not re.search(r"(?:at least|minimum of|no fewer than)\s+\d+\s+words?", lower), (
        "Key Points must not add a word-count floor"
    )
    # The Rules keep the substantial-meeting length rule.
    assert "do not make the summary too short" in DEFAULT_SUMMARY_PROMPT


def test_fresh_install_seeds_the_constant():
    """initialize_database (run once by conftest) must seed
    admin_default_summary_prompt with exactly the shared constant — i.e. a fresh
    install ships the constant, not a stale hardcoded copy."""
    from src.app import app
    from src.models import SystemSetting

    with app.app_context():
        seeded = SystemSetting.get_setting('admin_default_summary_prompt', None)
        assert seeded == DEFAULT_SUMMARY_PROMPT, (
            "the seeded admin_default_summary_prompt drifted from "
            "src.config.prompts.DEFAULT_SUMMARY_PROMPT"
        )


def test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set():
    """AC-2: with no admin_default_summary_prompt row, the fallback paths —
    resolve_summary_prompt_detail's default branch, the Regenerate dialog's
    option list and the account page's default-prompt display — all show the
    same DEFAULT_SUMMARY_PROMPT constant."""
    import uuid

    from src.app import app, db
    from src.models import Recording, SystemSetting, User
    from src.services.summary_prompt import describe_summary_prompt
    from src.tasks.processing import resolve_summary_prompt_detail
    from tests.support import login_client

    with app.app_context():
        saved = SystemSetting.query.filter_by(key='admin_default_summary_prompt').first()
        assert saved is not None, (
            "the database must have an admin_default_summary_prompt row to restore"
        )
        saved_value = saved.value
        saved_type = saved.setting_type
        SystemSetting.query.filter_by(key='admin_default_summary_prompt').delete()
        suffix = uuid.uuid4().hex[:8]
        user = User(username=f'def_{suffix}', email=f'def_{suffix}@local.test', password='x')
        db.session.add(user)
        db.session.commit()
        rec = Recording(
            user_id=user.id, title='Fallback check', original_filename='fallback.wav',
            status='COMPLETED', transcription='Alice: Let us ship it.',
        )
        db.session.add(rec)
        db.session.commit()
        user_id, rec_id = user.id, rec.id
        try:
            prompt, source, _ = resolve_summary_prompt_detail(rec)
            assert (prompt, source) == (DEFAULT_SUMMARY_PROMPT, 'default')

            info = describe_summary_prompt(rec, user)
            assert info['prompt'] == DEFAULT_SUMMARY_PROMPT
            default_options = [o for o in info['start_from'] if o['key'] == 'default']
            assert len(default_options) == 1
            assert default_options[0]['prompt'] == DEFAULT_SUMMARY_PROMPT

            response = login_client(app, user).get('/account')
            assert response.status_code == 200
            assert DEFAULT_SUMMARY_PROMPT.encode('utf-8') in response.data
        finally:
            SystemSetting.set_setting(
                'admin_default_summary_prompt', saved_value, setting_type=saved_type)
            Recording.query.filter_by(id=rec_id).delete()
            User.query.filter_by(id=user_id).delete()
            db.session.commit()
