"""Import ledger for OSS inbox recordings (oss_auto_import_object).

One row per OSS object version, keyed by (bucket, key, etag): a key whose
content is replaced gets a new etag and therefore a new row.  A row is
written as a placeholder (``importing``) before the file is downloaded and
stored, so two requests for the same object cannot both create a recording.
Rows are kept after their recording is deleted (recording_id is cleared),
so the object is not offered again.
"""

from datetime import datetime

from src.database import db

IMPORT_STATUSES = ('importing', 'imported', 'failed')


class OssAutoImportObject(db.Model):
    __tablename__ = 'oss_auto_import_object'
    __table_args__ = (
        db.UniqueConstraint('bucket', 'key', 'etag', name='uq_oss_auto_import_object'),
        db.Index('ix_oss_auto_import_object_bucket_key', 'bucket', 'key'),
    )

    id = db.Column(db.Integer, primary_key=True)
    bucket = db.Column(db.String(255), nullable=False)
    key = db.Column(db.String(1024), nullable=False)
    etag = db.Column(db.String(128), nullable=False)
    # importing (placeholder held) | imported | failed
    status = db.Column(db.String(20), nullable=False, default='importing')
    recording_id = db.Column(db.Integer, db.ForeignKey('recording.id', ondelete='SET NULL'),
                             nullable=True, index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    # Short summary of the last failure; never credentials or endpoints.
    error = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow,
                           nullable=False)
