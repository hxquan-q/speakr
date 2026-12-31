"""Automatic speaker naming for new recordings (scheduled OSS auto summary).

Called once from the transcription pipeline, after the transcript is stored
and before the title step (src/tasks/processing.py). Only for administrator
account recordings created at or after the scheduled baseline, only while
OSS_AUTO_IMPORT_SCHEDULED is on, and only once per recording: the marker
``Recording.auto_speaker_named_at`` is written even when naming fails or finds
nothing, so a later pass never asks again.

The model is asked through identify_speakers_from_transcript without a
candidate list. Its answer is kept only after checks that make a guess
unlikely to stick:

- the name appears in the transcript: a CJK name as a substring, any other
  name between characters that are not letters or digits (so "Tom" is found
  in "我叫Tom，今天开会" but not in "tomorrow"), ignoring case;
- the name is not given to two different speakers;
- the name is not already a real name of another speaker in the transcript
  (a voice match or a service-named voice keeps its name);
- the name is not blank and not a diarization label.

A speaker that fails a check, or whose value is the empty string, gets a
numbered placeholder (the locale's transcription.speaker template, e.g.
"Speaker {{number}}" / "发言人 {{number}}"), numbered in the order the
speaker labels first appear. A speaker missing from the answer keeps its
SPEAKER_xx label; an empty answer or a failed call renames nobody.

Only the transcript speaker field and, for real names, participants are
written. Voice profiles are not trained, no saved speaker is created, speaker
usage is not counted and no snippets are made; the recording's label map
follows the rename so a later manual correction can still reach the voice
embeddings. Logs hold the recording id and exception class names only.
"""

import json
import logging
import re
from datetime import datetime

from flask import current_app, has_app_context

from src.database import db
from src.utils.speaker_labels import is_generic_speaker_label, is_real_speaker_name

logger = logging.getLogger(__name__)

DEFAULT_PLACEHOLDER_TEMPLATE = '发言人 {{number}}'
_CJK_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')


def _log():
    return current_app.logger if has_app_context() else logger


def _normalized(name):
    """A name compared without whitespace and case (one person, one spelling)."""
    return re.sub(r'\s+', '', str(name)).casefold()


def _owner_if_admin(recording):
    from src.models import User
    if not recording.user_id:
        return None
    owner = db.session.get(User, recording.user_id)
    return owner if owner is not None and owner.is_admin else None


def _eligible(recording):
    """The administrator owner when auto naming applies to this recording, else None."""
    from src.services import scheduled_oss_autosummary as scheduled
    if not scheduled.load_config().enabled:
        return None
    since = scheduled.get_since()
    if since is None or recording.created_at is None or recording.created_at < since:
        return None
    if recording.auto_speaker_named_at is not None:
        return None
    return _owner_if_admin(recording)


def _segments_and_labels(recording):
    """(segments, generic labels) of a segmented transcript, or (None, [])."""
    try:
        data = json.loads(recording.transcription or '')
    except (TypeError, ValueError):
        return None, []
    if not isinstance(data, list) or not data:
        return None, []
    labels = []
    for segment in data:
        if not isinstance(segment, dict):
            continue
        speaker = segment.get('speaker')
        if speaker and isinstance(speaker, str) and is_generic_speaker_label(speaker) \
                and speaker not in labels:
            labels.append(speaker)
    return data, labels


def _placeholder_template(owner):
    """The locale's transcription.speaker template, falling back to Chinese."""
    from src.utils.language import normalize_language_code
    from src.utils.localization import load_locale, match_language
    for raw in (getattr(owner, 'output_language', None), getattr(owner, 'ui_language', None)):
        if not raw:
            continue
        code = normalize_language_code(raw) or match_language(raw)
        locale_code = match_language(code) if code else None
        template = None
        if locale_code:
            template = load_locale(locale_code).get('transcription', {}).get('speaker')
        if isinstance(template, str) and '{{number}}' in template:
            return template
    return DEFAULT_PLACEHOLDER_TEMPLATE


def _appears_in(name, transcript_text):
    """True when the name occurs in the transcript (case ignored).

    A CJK name is looked for as a substring; any other name must stand on its
    own: the character before and after it is not a letter or a digit of a
    non-CJK script (Python ``\\b`` counts CJK text as word characters, so
    "我叫Tom，开会" would fail it; a narrow Latin check let a Cyrillic name pass
    inside a longer Cyrillic word).
    """
    if _CJK_RE.search(name):
        return name.casefold() in transcript_text.casefold()

    def _glued(char):
        return char.isalnum() and not _CJK_RE.match(char)

    haystack, needle = transcript_text.casefold(), name.casefold()
    start = 0
    while True:
        index = haystack.find(needle, start)
        if index < 0:
            return False
        end = index + len(needle)
        before_ok = index == 0 or not _glued(haystack[index - 1])
        after_ok = end == len(haystack) or not _glued(haystack[end])
        if before_ok and after_ok:
            return True
        start = index + 1


def _identified_real_name(value, transcript_text, existing_names):
    """The real name when value passes every check, else None (unidentified)."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or is_generic_speaker_label(name):
        return None
    if _normalized(name) in existing_names:
        return None
    if not _appears_in(name, transcript_text):
        return None
    return name


def _outcomes(generic, identified_map, segments):
    """{label: real name or placeholder number token or None (keep label)}."""
    transcript_text = ' '.join(
        str(segment.get('sentence') or '') for segment in segments if isinstance(segment, dict))
    existing_names = {_normalized(segment.get('speaker')) for segment in segments
                      if isinstance(segment, dict) and is_real_speaker_name(segment.get('speaker'))}
    tentative = {}
    for label in generic:
        if label not in identified_map:
            tentative[label] = None
        else:
            tentative[label] = _identified_real_name(identified_map[label], transcript_text, existing_names)
    counts = {}
    for name in tentative.values():
        if name:
            counts[_normalized(name)] = counts.get(_normalized(name), 0) + 1
    outcomes = {}
    for label in generic:
        name = tentative[label]
        if name and counts.get(_normalized(name), 0) > 1:
            name = None
        if name:
            outcomes[label] = name
        elif label in identified_map:
            outcomes[label] = ''  # needs a placeholder
        else:
            outcomes[label] = None  # keep SPEAKER_xx
    return outcomes


def _placeholder_names(generic, outcomes, template, segments):
    """Turn each placeholder marker into a distinct unused placeholder name."""
    taken = {_normalized(segment.get('speaker')) for segment in segments
             if isinstance(segment, dict) and segment.get('speaker')}
    taken |= {_normalized(value) for value in outcomes.values() if value}
    for index, label in enumerate(generic):
        if outcomes.get(label) != '':
            continue
        number = index + 1
        name = template.replace('{{number}}', str(number))
        while _normalized(name) in taken:
            number += 1
            name = template.replace('{{number}}', str(number))
        taken.add(_normalized(name))
        outcomes[label] = name
    return outcomes


def _still_own_row(recording, loaded_created_at, log):
    """True when the recording row is still this upload (not deleted nor reused).

    Called after the pending writes are flushed (which takes the write lock)
    and before the commit, as processing._check_recording_before_commit does.
    A deleted or reused row is rolled back and skipped.
    """
    from src.tasks.processing import _check_recording_before_commit, RecordingDeletedDuringJob
    try:
        _check_recording_before_commit(recording.id, loaded_created_at)
    except RecordingDeletedDuringJob:
        log.info("[Auto-Speaker-Naming] Recording %s was deleted or replaced during naming", recording.id)
        return False
    return True


def _mark_only(recording, loaded_created_at, log):
    """Write the one-time marker on an eligible recording with nothing to name."""
    recording.auto_speaker_named_at = datetime.utcnow()
    if _still_own_row(recording, loaded_created_at, log):
        db.session.commit()
    return False


def _participants_with_real_names(recording, segments):
    """The recording's participants plus the real names now in the transcript.

    Names a caller supplied at upload (the v1 upload API accepts a participants
    field independent of the diarization) are kept, and a name already present
    is not repeated; the join keeps the column width (join_participants).
    """
    from src.services.speaker import participants_from_segments
    from src.utils.speaker_labels import clean_participants, join_participants
    existing = clean_participants(recording.participants) or ''
    names = [name.strip() for name in existing.split(',') if name.strip()]
    seen = {_normalized(name) for name in names}
    for name in participants_from_segments(segments).split(','):
        name = name.strip()
        if name and _normalized(name) not in seen:
            names.append(name)
            seen.add(_normalized(name))
    return join_participants(names) or None


def _write(recording, segments, generic, outcomes, loaded_created_at, log):
    renames = {label: name for label, name in outcomes.items() if name}
    if renames:
        for segment in segments:
            if isinstance(segment, dict) and segment.get('speaker') in renames:
                segment['speaker'] = renames[segment['speaker']]
        recording.transcription = json.dumps(segments, ensure_ascii=False)
        if any(not is_generic_speaker_label(name) for name in renames.values()):
            recording.participants = _participants_with_real_names(recording, segments)
        from src.services import voice_profiles
        voice_profiles.record_label_names(recording, renames)
    recording.auto_speaker_named_at = datetime.utcnow()
    if not _still_own_row(recording, loaded_created_at, log):
        return False
    db.session.commit()
    log.info("[Auto-Speaker-Naming] Recording %s: speakers=%d renamed=%d",
             recording.id, len(generic), len(renames))
    return bool(renames)


def auto_name_speakers(recording):
    """Name the speakers of a new administrator recording once. Never raises.

    Returns True when at least one speaker changed, False otherwise (including
    when skipped). The marker is set for every eligible recording that is
    examined, so the LLM is asked at most once.
    """
    log = _log()
    recording_id = getattr(recording, 'id', None)
    try:
        owner = _eligible(recording)
        if owner is None:
            return False
        # M15: read the owner before the transaction ends; owner.id on the expired
        # owner object would reopen a short read transaction around the LLM call.
        owner_id = owner.id
        template = _placeholder_template(owner)
        loaded_created_at = recording.created_at
        segments, generic = _segments_and_labels(recording)
        if segments is None:
            return False
        if not generic:
            return _mark_only(recording, loaded_created_at, log)
        from src.services import speaker_identification
        # The SDK LLM call can be long: end the read transaction first (#405)
        # and reload the recording afterwards, so a dropped connection cannot
        # undo the marker or the rename and ask the model again.
        from src.tasks.processing import _end_transaction_before_external_call, _recording_deleted
        _end_transaction_before_external_call(recording)
        try:
            from src.services import summary_log_quiet
            with summary_log_quiet.quiet_summary_logs(), speaker_identification.quiet_speaker_logs():
                identified_map = speaker_identification.identify_speakers_from_transcript(
                    segments, owner_id)
        except Exception as exc:
            log.warning("[Auto-Speaker-Naming] Identification failed for recording %s: %s",
                        recording_id, type(exc).__name__)
            return _mark_only(recording, loaded_created_at, log)
        if _recording_deleted(recording_id, loaded_created_at):
            return False
        fresh = db.session.get(type(recording), recording_id)
        if fresh is None:
            return False
        if not isinstance(identified_map, dict) or not identified_map:
            return _mark_only(fresh, loaded_created_at, log)
        outcomes = _outcomes(generic, identified_map, segments)
        outcomes = _placeholder_names(generic, outcomes, template, segments)
        return _write(fresh, segments, generic, outcomes, loaded_created_at, log)
    except Exception as exc:
        db.session.rollback()
        log.warning("[Auto-Speaker-Naming] Recording %s failed: %s", recording_id, type(exc).__name__)
        return False
