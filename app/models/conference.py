import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utcnow
from app.models.user import User


class ConferenceStatus(StrEnum):
    scheduled = "scheduled"
    live = "live"
    ended = "ended"


class ConferenceParticipant(Base):
    __tablename__ = "conference_participants"

    conference_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conferences.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Conference(Base):
    __tablename__ = "conferences"
    __table_args__ = (
        Index("ix_conferences_status_start_at", "status", "start_at"),
        Index("ix_conferences_host_id", "host_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    host_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime)
    end_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    status: Mapped[ConferenceStatus] = mapped_column(
        Enum(
            ConferenceStatus,
            native_enum=False,
            length=16,
            values_callable=lambda e: [m.value for m in e],
        ),
        default=ConferenceStatus.scheduled,
    )
    reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    host: Mapped[User] = relationship(lazy="joined", innerjoin=True)
    participant_links: Mapped[list[ConferenceParticipant]] = relationship(
        order_by=ConferenceParticipant.joined_at,
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    @property
    def participant_ids(self) -> list[uuid.UUID]:
        return [link.user_id for link in self.participant_links]

    @property
    def host_name(self) -> str:
        return self.host.name
