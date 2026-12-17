"""Shared chat message serialization and WebSocket broadcasting.

Used by the chat, approvals, and calendar routers so approval cards stay in
sync across every surface.
"""
from __future__ import annotations

from app.models.chat_message import ChatMessage
from app.utils.connection_manager import connection_manager


def serialize_chat_message(message: ChatMessage) -> dict:
    return {
        "id": str(message.id),
        "thread_id": str(message.thread_id),
        "sender_user_id": str(message.sender_user_id),
        "message_text": message.message_text,
        "file_id": str(message.file_id) if message.file_id else None,
        "message_type": message.message_type,
        "approval_status": message.approval_status,
        "approval_request_id": str(message.approval_request_id) if message.approval_request_id else None,
        "is_read": message.is_read,
        "created_at": message.created_at.isoformat() if message.created_at else None,
    }


async def broadcast_new_message(message: ChatMessage) -> None:
    await connection_manager.broadcast_to_thread(
        thread_id=str(message.thread_id),
        payload={"type": "new_message", "message": serialize_chat_message(message)},
    )


async def broadcast_message_updated(message: ChatMessage) -> None:
    await connection_manager.broadcast_to_thread(
        thread_id=str(message.thread_id),
        payload={"type": "message_updated", "message": serialize_chat_message(message)},
    )
