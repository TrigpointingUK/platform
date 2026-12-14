"""
SQLAlchemy model for photo_hidden_object - the ledger of hidden photo S3 objects.
"""

from sqlalchemy import Column, DateTime, Integer, String, func

from api.db.database import Base


class PhotoHiddenObject(Base):
    """One S3 object hidden by the state=deleted tag.

    Rows are written when a photo is hidden, and closed by restored_at (the tag was
    removed) or erased_at (the object was deleted by the hard-delete job). There are
    no foreign keys, so entries outlive the photo, log and user rows, and keys with
    no tphoto row at all (files left behind by old deletions) can be recorded too.
    """

    __tablename__ = "photo_hidden_object"

    id = Column(Integer, primary_key=True)
    bucket = Column(String(63), nullable=False)
    s3_key = Column(String(255), nullable=False)
    photo_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=True)
    reason = Column(String(40), nullable=False)
    hidden_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    restored_at = Column(DateTime(timezone=True), nullable=True)
    erased_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<PhotoHiddenObject(bucket={self.bucket!r}, s3_key={self.s3_key!r})>"
