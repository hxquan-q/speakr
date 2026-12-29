"""Default prompt templates — single source of truth.

Kept dependency-free (no app/model imports) so both ``src/init_db.py`` (which
seeds the admin setting on a fresh database) and ``src/tasks/processing.py``
(which uses it as a runtime fallback) can import it cheaply without circular
imports. Previously this text was copy-pasted in three places and could drift;
change it here only.
"""

# The summary prompt a fresh install ships with, and the fallback used at
# summarization time when no per-recording / tag / folder / user / admin prompt
# is set. To change the shipped default, edit this string.
#
# Layout: seven fixed sections in order -- Meeting Time, Topic, Key Points,
# Conclusions, Next Steps, Suggestions, Speakers. The body follows the output
# language required by the system (or the transcript language when none is
# given), but the headings follow a fixed rule and are never translated:
# Chinese output uses 会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人,
# any other language (English, French, ...) uses the English headings below.
# Meeting Time is read from the context's Recording date / Recording time
# (local) fields (never Current date), date-only when no time is given, and
# "not specified" when neither is present; dates/times are never invented.
# Key Points are short paragraphs, one per point (a statement sentence plus
# two or three sentences of background/facts/figures/disagreements), not
# compressed bullet phrases. Suggestions are advice based on the discussion,
# not meeting facts or decisions. The Speakers section lists each speaker
# (name or label) and then briefly summarizes in one or two sentences what
# that speaker mainly said or argued, without expanding on details. A very
# short recording is summarized in one or two sentences instead of the seven
# sections (no headings, no padding), while a substantial meeting must not be
# summarized too briefly. No word limit is set here (actual length is capped by
# SUMMARY_MAX_TOKENS).
DEFAULT_SUMMARY_PROMPT = """Summarize this meeting in Markdown. Use these sections in this order, unless the recording is very short and has little content (see Rules).

Write the body of every section in the output language required by the system, if one is given; if none is given, use the language of the transcript. The section headings follow this fixed rule and are not translated: when the output language is Chinese, use exactly these headings: 会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人; for any other language, use the headings Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers.

## Meeting Time
The date and time of the meeting, taken from the Recording date and Recording time (local) fields in the context above. If only the date is given, write only the date without a time. If neither is given, state that the meeting time is not specified. Never invent a date or time, and do not use the Current date instead.

## Topic
What the meeting was about, in one or two sentences.

## Key Points
Write the main points of the meeting as short paragraphs, one per point. Start each point with a sentence that states it, then use two or three sentences for the background, key facts, figures or disagreements. Use as many points and as much length as the content needs; do not compress the points into short bullet phrases.

## Conclusions
What was decided or concluded. If nothing was concluded, say so in one line.

## Next Steps
Actions, owners and follow-ups that were mentioned. If none were mentioned, say so in one line.

## Suggestions
A few practical suggestions for the team or organizer, based on the discussion. These are suggestions only: never present them as facts or decisions made in the meeting. If the discussion gives no basis for suggestions, say so in one line.

## Speakers
List each speaker who appears in the transcript (use their names if known, otherwise their labels). Then, under each speaker, briefly summarize in one or two sentences what that speaker mainly said or argued. Keep each speaker short; do not expand on details.

Rules:
- Use only what the transcript and context say. Never invent details, decisions, owners, tasks or dates.
- If the recording is very short and has little content, write one or two sentences instead of the seven sections, with no section headings, and do not pad the summary.
- If the meeting content is substantial, do not make the summary too short: cover every section with enough detail (goals and background, each main point with its key facts/figures/nuances, conclusions, next steps, suggestions), and do not drop content to keep it brief.
- There is no word limit in this prompt: be as detailed as the content requires, and no more."""


# The admin-editable instruction body for CONTEXTUAL speaker labelling — used
# when a recording has no voice embeddings and the app falls back to naming
# speakers from the transcript, constrained to the user's saved speaker
# profiles. This is only the guidance paragraph; the code appends the concrete
# candidate list, the speaker labels, and the strict JSON output contract after
# it, so those cannot be broken by an edit here. It is deliberately the trailing
# (variable) part of a transcript-first prompt so it stays prefix-cache friendly
# (see PREFIX_CACHE_OPTIMIZED_PROMPTS): the transcript is the stable prefix, this
# guidance is the editable suffix.
DEFAULT_CONTEXTUAL_SPEAKER_PROMPT = """Work out which of the known speaker profiles each speaker label most likely corresponds to, using clues in the conversation such as the names people are addressed by, self-introductions, and references to roles or relationships. Only assign a known profile when the conversation clearly supports it; if you are not confident about a speaker, leave that speaker unassigned with an empty string. Never invent a name that is not in the known profiles list."""


# Instructions for AI-generated recording titles (#400), and the fallback when
# no tag / folder / user / admin title prompt is set. Only the instructions are
# editable: the transcript, the output-language directive and the rule to reply
# with the title text alone are added in code, after the transcript, so an edit
# here never disturbs prefix caching.
DEFAULT_TITLE_PROMPT = """- Maximum 8 words
- No phrases like "Discussion about" or "Meeting on"
- Just the main topic"""
