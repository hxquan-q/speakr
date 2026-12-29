"""The prompt module owns the title/summary prompt contract.

These are pure tests: they pin the two builders and the shared prefix without
Flask, a database or an LLM. The end-to-end prefix-cache behaviour (that
processing.py wires the flag and the cache breakpoints correctly) stays covered
by tests/test_prefix_cache_prompts.py.
"""

import re

import pytest

import src.transcription_prompts as prompts
from src.config.prompts import DEFAULT_SUMMARY_PROMPT

TRANSCRIPT = "Alice: Let's lock the launch date.\nBob: The 14th works."
CUSTOM_INSTRUCTIONS = "List the decisions only."
CONTEXT_SECTION = "Context:\n- none"


def _assert_heading_rule_note(text):
    """F1: a language directive must keep the section headings on the prompt's
    heading rule instead of letting the output language translate them. Accepts
    either the concrete rule (Chinese headings for Chinese, English headings for
    any other language) or a conditional rule that defers to the instructions."""
    lower = text.lower()
    assert "heading" in lower, (
        "the output-language instruction must mention the section headings"
    )
    assert re.search(
        r"headings?[^.\n]{0,180}(?:"
        r"not\s+(?:be\s+)?translat|untranslat|do\s+not\s+translat|"
        r"never\s+translat|don't\s+translat|"
        r"follow[^.\n]{0,80}(?:heading\s+)?rules?|"
        r"as\s+(?:given|specified|written|defined)\s+in\s+the\s+prompt|"
        r"(?:stay|remain|keep|kept)[^.\n]{0,60}"
        r"(?:as|fixed|unchanged|given|specified))",
        lower,
    ) or re.search(
        r"(?:do\s+not|never|don't)\s+translate[^.\n]{0,80}headings?", lower
    ) or re.search(
        r"heading\s+rules?[^.\n]{0,80}(?:not\s+translat|fixed|prompt)", lower
    ), (
        "the language instruction must say section headings follow the prompt's "
        "heading rule (Chinese or English) and are not translated"
    )


def _assert_body_language_directive(text, language):
    """R1-F1: the output-language directive must ask for the summary/body in the
    language, but must not demand the 'entire response/entire summary' in that
    language without exempting the fixed section headings."""
    lower = text.lower()
    assert language in text, f"the output language {language!r} must be stated"
    assert re.search(
        r"(?:summary|body|content)[^.\n]{0,120}(?:in|into|use|written in)\s+"
        + re.escape(language.lower()),
        lower,
    ) or re.search(
        r"(?:in|into)\s+" + re.escape(language.lower())
        + r"[^.\n]{0,120}(?:summary|body|content)",
        lower,
    ) or re.search(
        r"(?:provide|write|give|generate|answer|respond)[^.\n]{0,80}"
        r"(?:in|into)\s+" + re.escape(language.lower()),
        lower,
    ), f"the directive must require the summary/body in {language}"
    assert not re.search(
        r"(?:entire|whole|full)\s+(?:response|summary)\s+(?:must|should|needs? to)\s+be\s+in\s+"
        + re.escape(language.lower()),
        lower,
    ), (
        "the directive must not demand the 'entire response/summary' in the "
        "output language (that conflicts with the fixed section headings)"
    )


def _assert_custom_prompt_not_given_default_headings(text):
    """R1-F2: a custom summary prompt (with no seven-section heading rule) must
    not be told to follow the default Chinese/English headings or seven-section
    names."""
    lower = text.lower()
    assert "chinese headings" not in lower, (
        "the default heading rule must not be imposed on a custom summary prompt"
    )
    for translated_heading in (
        "Meeting Time", "Meeting Topic", "Key Points", "Next Steps", "Speakers",
        "会议时间", "会议主题", "要点", "结论", "下一步", "建议", "发言人",
    ):
        assert translated_heading not in text, (
            f"the default seven-section heading {translated_heading!r} must not be "
            "imposed on a custom summary prompt"
        )
    # A conditional note ("if the instructions define fixed section headings")
    # is allowed: it only asks to keep whatever the custom prompt defines.
    if "heading" in lower:
        assert re.search(
            r"(?:if|when|where)\s+(?:the\s+)?(?:instructions|prompt|summarization)"
            r"[^.\n]{0,120}headings?|covered\s+by\s+the\s+instructions",
            lower,
        ), (
            "a heading note on a custom prompt may only be the conditional form, "
            "not the default Chinese/English heading rule"
        )



def _shared_region(user_prompt):
    """Substring up to and including the closing transcript fence."""
    marker = '"""\n\n'
    idx = user_prompt.find(marker)
    assert idx != -1, "prompt does not contain the shared transcript block"
    return user_prompt[: idx + len(marker)]


def test_title_and_summary_share_system_message_and_prefix():
    title_system, title_user = prompts.build_title_prompt(
        TRANSCRIPT, "Be specific.", "Spanish", True
    )
    summary_system, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, "Context:\n- none", "Summarize.", "Spanish", True
    )

    assert title_system == summary_system == prompts.SHARED_LLM_SYSTEM_MSG
    assert _shared_region(title_user) == _shared_region(summary_user)
    assert _shared_region(title_user) == prompts.shared_user_prefix(TRANSCRIPT)


def test_task_specific_content_stays_after_the_transcript_block():
    _, title_user = prompts.build_title_prompt(
        TRANSCRIPT, "Be specific.", "Spanish", True
    )
    _, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, "Context:\n- context-only-token", "Summarize.", "Spanish", True
    )
    prefix_len = len(prompts.shared_user_prefix(TRANSCRIPT))

    assert "Spanish" not in title_user[:prefix_len]
    assert "context-only-token" not in summary_user[:prefix_len]
    assert "Be specific." in title_user[prefix_len:]
    assert "context-only-token" in summary_user[prefix_len:]


def test_flag_off_keeps_the_upstream_layout():
    title_system, title_user = prompts.build_title_prompt(
        TRANSCRIPT, "Be specific.", None, False
    )
    summary_system, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, "Context:\n- none", "Summarize.", None, False
    )

    assert title_user.startswith("Create a short title for this conversation:")
    assert summary_user.startswith("Transcription:")
    assert "You are an AI assistant that summarizes meeting transcripts." in summary_system
    assert "comprehensive" not in summary_system.lower()
    assert title_system != summary_system


def test_build_user_content_marks_only_the_shared_prefix():
    _, user = prompts.build_title_prompt(TRANSCRIPT, "Be specific.", None, True)

    parts = prompts.build_user_content(user, TRANSCRIPT, True, True)

    assert isinstance(parts, list)
    assert len(parts) == 2
    assert parts[0]["cache_control"] == {"type": "ephemeral"}
    assert parts[0]["text"] == prompts.shared_user_prefix(TRANSCRIPT)
    assert "".join(part["text"] for part in parts) == user


def test_build_user_content_is_a_noop_without_both_flags():
    _, user = prompts.build_title_prompt(TRANSCRIPT, "Be specific.", None, True)

    assert prompts.build_user_content(user, TRANSCRIPT, False, True) is user
    assert prompts.build_user_content(user, TRANSCRIPT, True, False) is user


def test_transcript_prompt_shares_the_prefix_when_prefix_caching_is_on():
    suffix = "Task: classify the exchange.\n"

    system, user = prompts.build_transcript_prompt_parts(
        TRANSCRIPT, suffix, True, system_message="caller system message"
    )

    assert system == prompts.SHARED_LLM_SYSTEM_MSG
    assert user == prompts.shared_user_prefix(TRANSCRIPT) + suffix


def test_transcript_prompt_keeps_the_callers_layout_when_prefix_caching_is_off():
    suffix = "Task: classify the exchange.\n"

    system, user = prompts.build_transcript_prompt_parts(
        TRANSCRIPT, suffix, False, system_message="caller system message"
    )

    assert system == "caller system message"
    assert user.startswith('Transcript:\n"""\n')
    assert user.endswith(suffix)
    assert user.index(TRANSCRIPT) < user.index(suffix)


def test_transcript_prompt_requires_a_system_message_without_prefix_caching():
    with pytest.raises(ValueError):
        prompts.build_transcript_prompt_parts(TRANSCRIPT, "Task.\n", False)


def test_transcript_prompt_marks_the_shared_prefix_for_cache_breakpoints():
    suffix = "Task: classify the exchange.\n"

    _, user = prompts.build_transcript_prompt_parts(
        TRANSCRIPT, suffix, True, cache_breakpoints=True
    )

    assert isinstance(user, list)
    assert len(user) == 2
    assert user[0]["cache_control"] == {"type": "ephemeral"}
    assert user[0]["text"] == prompts.shared_user_prefix(TRANSCRIPT)
    assert "".join(part["text"] for part in user) == (
        prompts.shared_user_prefix(TRANSCRIPT) + suffix
    )


def test_incognito_summary_keeps_the_upstream_layout():
    system_message, user_message = prompts.build_incognito_summary_prompt(
        TRANSCRIPT, DEFAULT_SUMMARY_PROMPT, "French"
    )

    assert system_message.startswith(
        "You are an AI assistant that summarizes meeting transcripts."
    )
    assert "comprehensive" not in system_message.lower()
    assert "Respond only with the summary in Markdown format." in system_message
    # R1-F1: no unqualified "entire summary in French" demand.
    assert not re.search(
        r"(?:entire|whole)\s+summary\s+in\s+french(?![\s\S]{0,80}heading)",
        system_message,
        re.IGNORECASE,
    )
    assert user_message.startswith("Transcription:\n\"\"\"\n")
    assert f"Summarization Instructions:\n{DEFAULT_SUMMARY_PROMPT}\n" in user_message
    assert "IMPORTANT: You MUST provide the summary in French." in user_message


def test_prefix_cached_summary_suffix_is_neutral_about_length():
    _, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, "Context:\n- none", "Summarize.", None, True
    )

    assert (
        "Task: produce a Markdown summary of the transcript above following "
        "the Summarization Instructions exactly."
    ) in summary_user
    assert "comprehensive" not in summary_user.lower()


def test_prefix_cached_language_requirement_keeps_headings_fixed():
    """F1: with prefix caching ON the language requirement in the user suffix
    must still tell the model the section headings follow the prompt's fixed
    heading rule and are not translated into the output language."""
    _, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, CONTEXT_SECTION, DEFAULT_SUMMARY_PROMPT, "French", True
    )

    assert "French" in summary_user
    _assert_body_language_directive(summary_user, "French")
    _assert_heading_rule_note(summary_user)


def test_upstream_language_requirement_keeps_headings_fixed():
    """F1 / R1-F1: with prefix caching OFF the summary system/user messages
    must keep section headings fixed AND the user language directive must not
    demand the 'entire response' in the output language."""
    system, user = prompts.build_summary_prompt(
        TRANSCRIPT, CONTEXT_SECTION, DEFAULT_SUMMARY_PROMPT, "French", False
    )

    assert "French" in system or "French" in user
    _assert_body_language_directive(system + "\n" + user, "French")
    _assert_heading_rule_note(system + "\n" + user)
    # The conflicting user directive must be gone from the off-mode user message.
    assert "entire response" not in user.lower()
    assert "entire response" not in system.lower()


def test_incognito_language_directive_keeps_headings_fixed():
    """F1 / R1-F1: the incognito summary language directive must keep section
    headings fixed, not translated; the system message must not demand the
    'entire summary' in the output language."""
    system, user = prompts.build_incognito_summary_prompt(
        TRANSCRIPT, DEFAULT_SUMMARY_PROMPT, "French"
    )

    assert "French" in system or "French" in user
    _assert_body_language_directive(system + "\n" + user, "French")
    _assert_heading_rule_note(system + "\n" + user)
    assert "entire summary" not in system.lower()
    assert "entire summary" not in user.lower()


def test_prefix_cached_custom_prompt_does_not_get_default_heading_rule():
    """R1-F2: with a custom summary prompt (no seven-section heading rule) and
    prefix caching ON, the language directive must not impose the default
    Chinese/English headings; it may only keep whatever headings the custom
    prompt defines."""
    _, summary_user = prompts.build_summary_prompt(
        TRANSCRIPT, CONTEXT_SECTION, CUSTOM_INSTRUCTIONS, "French", True
    )

    assert CUSTOM_INSTRUCTIONS in summary_user
    assert "French" in summary_user
    _assert_custom_prompt_not_given_default_headings(summary_user)


def test_upstream_custom_prompt_does_not_get_default_heading_rule():
    """R1-F2: same as above with prefix caching OFF (system + user)."""
    system, user = prompts.build_summary_prompt(
        TRANSCRIPT, CONTEXT_SECTION, CUSTOM_INSTRUCTIONS, "French", False
    )

    assert CUSTOM_INSTRUCTIONS in user
    assert "French" in system or "French" in user
    _assert_custom_prompt_not_given_default_headings(system + "\n" + user)


def test_incognito_custom_prompt_does_not_get_default_heading_rule():
    """R1-F2: same as above for the incognito summary builder."""
    system, user = prompts.build_incognito_summary_prompt(
        TRANSCRIPT, CUSTOM_INSTRUCTIONS, "French"
    )

    assert CUSTOM_INSTRUCTIONS in user
    assert "French" in system or "French" in user
    _assert_custom_prompt_not_given_default_headings(system + "\n" + user)


def test_default_prompt_keeps_heading_rule_concrete_or_conditional():
    """R1-F2: for the shipped default prompt (which does define the seven
    section headings), the heading rule stays present in the language directive
    on both prefix-cache branches and in incognito."""
    for prefix_cache in (True, False):
        system, user = prompts.build_summary_prompt(
            TRANSCRIPT, CONTEXT_SECTION, DEFAULT_SUMMARY_PROMPT, "French",
            prefix_cache,
        )
        text = (system + "\n" + user).lower()
        assert "heading" in text, f"prefix_cache={prefix_cache}"
        _assert_heading_rule_note(system + "\n" + user)

    system, user = prompts.build_incognito_summary_prompt(
        TRANSCRIPT, DEFAULT_SUMMARY_PROMPT, "French"
    )
    assert "heading" in (system + "\n" + user).lower()
    _assert_heading_rule_note(system + "\n" + user)



