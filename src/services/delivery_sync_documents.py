"""The delivery platform documents: metadata, bodies and file names.

Only the recording's original transcript and LLM summary are used (never a
translation).  The payload carries a stable recording_uid and a date_dir; both
are derived without touching S3.
"""

import re
from datetime import datetime, timezone

from src.models import OssAutoImportObject
from src.services import oss_key_dates
from src.services.document import absolutize_markdown_links, link_base_url
from src.utils.error_formatting import is_transcription_error
from src.utils.timezones import to_user_local

MAX_FILENAME_CHARS = 180
FIXED_EPOCH_UID = '19700101T000000000000Z'
_LABELS = {'transcript': '原文', 'summary': '摘要'}
# Placeholder summaries stored when summarization fails or is skipped.  Matched
# without the trailing colon so "[Summary skipped due to short transcription]"
# is caught too; recording_filters.SUMMARY_NEEDS_PREFIXES is for the SQL filter.
_SUMMARY_PLACEHOLDER_PREFIXES = (
    '[Summary generation failed',
    '[Summary skipped',
    '[Summary not generated]',
)
_ILLEGAL_FILENAME_CHARS = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f]')
_WHITESPACE = re.compile(r'\s+')
_PEOPLE_SEPARATORS = re.compile(r'\s*[,，;；]\s*')


def _utc_naive(moment):
    if moment.tzinfo is not None:
        return moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def recording_uid(recording):
    """Stable identity: r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>."""
    if recording.created_at is None:
        stamp = FIXED_EPOCH_UID
    else:
        stamp = _utc_naive(recording.created_at).strftime('%Y%m%dT%H%M%S%fZ')
    return f'r{recording.id}-{stamp}'


def _title(recording):
    return (recording.title or '').strip() or f'Recording {recording.id}'


def _participants(recording):
    value = (recording.participants or '').strip()
    return value or None


def _meeting_date(recording):
    if recording.meeting_date is None:
        return None
    return _utc_naive(recording.meeting_date).strftime('%Y-%m-%dT%H:%M:%SZ')


def _owner_local_date(recording):
    moment = recording.meeting_date or recording.created_at
    if moment is not None:
        local = to_user_local(moment, recording.owner)
        if local is not None:
            return local.strftime('%Y-%m-%d')
    return datetime.utcnow().strftime('%Y-%m-%d')


def _imported_oss_key(recording):
    row = (OssAutoImportObject.query
           .filter_by(recording_id=recording.id, status='imported')
           .order_by(OssAutoImportObject.id.desc())
           .first())
    return row.key if row is not None else None


def _transcript_body(recording):
    raw = recording.transcription
    stripped = (raw or '').strip()
    if not stripped or is_transcription_error(stripped):
        return None
    if recording.owner is not None:
        from src.file_exporter import format_transcription_with_template
        return format_transcription_with_template(raw, recording.owner)
    from src.utils.transcript_render import BASIC_TEMPLATE_FORMAT, parse_segments, render_segments
    segments = parse_segments(raw)
    if segments is None:
        return raw
    return render_segments(segments, BASIC_TEMPLATE_FORMAT)


def _summary_body(recording):
    raw = (recording.summary or '').strip()
    if not raw or is_transcription_error(raw) or raw.startswith(_SUMMARY_PLACEHOLDER_PREFIXES):
        return None
    return absolutize_markdown_links(raw, link_base_url())


def _metadata_lines(recording, date_str, participants):
    lines = [f'- 录音日期: {date_str}']
    if participants:
        lines.append(f'- 参会人: {participants}')
    lines.append(f'- 录音 ID: {recording.id}')
    return lines


def _document_content(title, metadata, body):
    return f'# {title}\n\n' + '\n'.join(metadata) + f'\n\n{body}\n'


def _safe_segment(value):
    cleaned = _ILLEGAL_FILENAME_CHARS.sub('', value or '')
    cleaned = _WHITESPACE.sub(' ', cleaned)
    return cleaned.strip(' .')


def _people_names(participants):
    if not participants:
        return []
    normalized = _PEOPLE_SEPARATORS.sub('、', participants)
    names = []
    for part in normalized.split('、'):
        name = _safe_segment(part)
        if name:
            names.append(name)
    return names


def _truncate_people(names, available):
    """The longest prefix of names that fits with 等 in available characters."""
    if available < 2:
        return ''
    for count in range(len(names) - 1, 0, -1):
        candidate = '、'.join(names[:count]) + '等'
        if len(candidate) <= available:
            return candidate
    return ''


def _truncate_title(title, recording_id, limit):
    trimmed = title[:limit].rstrip(' .')
    return trimmed or f'Recording {recording_id}'


def _document_stem(title, date_str, names, label, recording_id):
    """<title>_<date>_<people>_<label> sized so the .md form is at most 180."""
    safe_title = _safe_segment(title) or f'Recording {recording_id}'
    people = ''
    if names:
        full_people = '、'.join(names)
        parts = [safe_title, date_str, full_people, label]
        if len('_'.join(parts) + '.md') <= MAX_FILENAME_CHARS:
            people = full_people
        else:
            # title_date_people_label.md: 18 fixed characters beyond title+people
            available = MAX_FILENAME_CHARS - 18 - len(safe_title)
            people = _truncate_people(names, available)
    if not people:
        max_title = MAX_FILENAME_CHARS - 17
        if len(safe_title) > max_title:
            safe_title = _truncate_title(safe_title, recording_id, max_title)
    parts = [safe_title, date_str]
    if people:
        parts.append(people)
    parts.append(label)
    return '_'.join(parts)


def _document_filename(title, date_str, names, label, recording_id):
    """<title>_<date>_<people>_<label>.md, at most 180 characters."""
    return _document_stem(title, date_str, names, label, recording_id) + '.md'


def download_filename(recording, kind, ext='md'):
    """<title>_<date>_<people>_<label>.<ext> with the platform naming rules."""
    stem = _document_stem(
        recording.title, _owner_local_date(recording),
        _people_names(_participants(recording)), _LABELS[kind], recording.id)
    return f'{stem}.{ext}'


def _document(recording, kind, content_md, raw_title, date_str, names):
    return {
        'kind': kind,
        'filename': _document_filename(raw_title, date_str, names, _LABELS[kind], recording.id),
        'content_md': content_md,
    }


def build_payload(recording):
    """(payload, None), or (None, error_code) when there is nothing to send."""
    title = _title(recording)
    participants = _participants(recording)
    date_str = _owner_local_date(recording)
    names = _people_names(participants)
    metadata = _metadata_lines(recording, date_str, participants)
    oss_key = _imported_oss_key(recording)
    date_dir = oss_key_dates.date_dir_of_key(oss_key) or date_str
    documents = []
    transcript = _transcript_body(recording)
    if transcript is not None:
        content = _document_content(title, metadata, transcript)
        documents.append(_document(recording, 'transcript', content,
                                   recording.title, date_str, names))
    summary = _summary_body(recording)
    if summary is not None:
        content = _document_content(title, metadata, summary)
        documents.append(_document(recording, 'summary', content,
                                   recording.title, date_str, names))
    if not documents:
        return None, 'delivery_sync_no_content'
    payload = {
        'source': 'speakr',
        'recording_id': recording.id,
        'recording_uid': recording_uid(recording),
        'oss_key': oss_key,
        'title': title,
        'meeting_date': _meeting_date(recording),
        'date_dir': date_dir,
        'participants': participants,
        'documents': documents,
    }
    return payload, None
