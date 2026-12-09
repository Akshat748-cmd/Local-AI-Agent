"""SQLite-backed conversation and chat message persistence."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select

from app.database.engine import DatabaseManager
from app.database.models import ConversationModel, MessageModel
from app.schemas.chat import ConversationMessage, ConversationSummary


class ConversationNotFoundError(Exception):
    """Raised when a requested conversation ID does not exist."""

    def __init__(self, conversation_id: str) -> None:
        super().__init__(f"Conversation '{conversation_id}' was not found.")
        self.conversation_id = conversation_id


class ChatStore:
    """Persists chat conversations and messages in SQLite."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def add_user_message(self, conversation_id: str, content: str) -> ConversationMessage:
        """Ensure conversation row exists and persist the user's message."""
        now = datetime.now(timezone.utc)
        msg_id = uuid4().hex
        title = " ".join(content.split())[:80] or "Conversation"

        with self._db.session_scope() as session:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                conv = ConversationModel(
                    conversation_id=conversation_id,
                    title=title,
                    created_at=now,
                    updated_at=now,
                )
                session.add(conv)
                session.flush()
            else:
                conv.updated_at = now
                if not conv.title:
                    conv.title = title

            row = MessageModel(
                message_id=msg_id,
                conversation_id=conversation_id,
                role="user",
                content=content,
                created_at=now,
            )
            session.add(row)
            session.flush()

            return ConversationMessage(
                message_id=row.message_id,
                conversation_id=row.conversation_id,
                role="user",
                content=row.content,
                model=None,
                duration_ms=None,
                created_at=row.created_at,
            )

    def add_assistant_message(
        self,
        conversation_id: str,
        *,
        content: str,
        model: str,
        duration_ms: int | None,
    ) -> ConversationMessage:
        """Persist assistant response returned by local Ollama."""
        now = datetime.now(timezone.utc)
        msg_id = uuid4().hex

        with self._db.session_scope() as session:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                conv = ConversationModel(
                    conversation_id=conversation_id,
                    title="Conversation",
                    created_at=now,
                    updated_at=now,
                )
                session.add(conv)
                session.flush()
            else:
                conv.updated_at = now

            row = MessageModel(
                message_id=msg_id,
                conversation_id=conversation_id,
                role="assistant",
                content=content,
                model=model,
                duration_ms=duration_ms,
                created_at=now,
            )
            session.add(row)
            session.flush()

            return ConversationMessage(
                message_id=row.message_id,
                conversation_id=row.conversation_id,
                role="assistant",
                content=row.content,
                model=row.model,
                duration_ms=row.duration_ms,
                created_at=row.created_at,
            )

    def list_conversations(self) -> list[ConversationSummary]:
        """Return persisted conversations ordered by most recently updated."""
        with self._db.session_scope() as session:
            convs = session.scalars(
                select(ConversationModel).order_by(ConversationModel.updated_at.desc())
            ).all()
            summaries: list[ConversationSummary] = []
            for conv in convs:
                count = session.scalar(
                    select(func.count(MessageModel.message_id)).where(
                        MessageModel.conversation_id == conv.conversation_id
                    )
                )
                summaries.append(
                    ConversationSummary(
                        conversation_id=conv.conversation_id,
                        title=conv.title or "Conversation",
                        message_count=count or 0,
                        created_at=conv.created_at,
                        updated_at=conv.updated_at,
                    )
                )
            return summaries

    def get_messages(self, conversation_id: str) -> list[ConversationMessage]:
        """Return persisted messages for a conversation in chronological order."""
        with self._db.session_scope() as session:
            conv = session.get(ConversationModel, conversation_id)
            if conv is None:
                raise ConversationNotFoundError(conversation_id)

            rows = session.scalars(
                select(MessageModel)
                .where(MessageModel.conversation_id == conversation_id)
                .order_by(MessageModel.created_at.asc())
            ).all()
            return [
                ConversationMessage(
                    message_id=row.message_id,
                    conversation_id=row.conversation_id,
                    role=row.role,  # type: ignore[arg-type]
                    content=row.content,
                    model=row.model,
                    duration_ms=row.duration_ms,
                    created_at=row.created_at,
                )
                for row in rows
            ]

    def build_context_messages(
        self,
        conversation_id: str,
        *,
        current_user_message: str,
        system_prompt: str,
        max_messages: int,
        max_chars: int,
    ) -> list[dict[str, str]]:
        """Assemble bounded multi-turn Ollama messages isolated to conversation_id."""
        selected_history: list[dict[str, str]] = []
        base_chars = len(system_prompt) + len(current_user_message)
        remaining_budget = max(0, max_chars - base_chars)

        if max_messages > 0 and remaining_budget > 0:
            with self._db.session_scope() as session:
                rows = session.scalars(
                    select(MessageModel)
                    .where(
                        MessageModel.conversation_id == conversation_id,
                        MessageModel.role.in_(("user", "assistant")),
                    )
                    .order_by(MessageModel.created_at.desc(), MessageModel.message_id.desc())
                    .limit(max_messages)
                ).all()

            for row in rows:
                msg_len = len(row.content)
                if msg_len <= remaining_budget:
                    selected_history.append(
                        {"role": row.role, "content": row.content}
                    )
                    remaining_budget -= msg_len
                else:
                    break

            selected_history.reverse()

        return [
            {"role": "system", "content": system_prompt},
            *selected_history,
            {"role": "user", "content": current_user_message},
        ]
