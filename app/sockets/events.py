from datetime import datetime, timezone
from flask import session, request
from flask_socketio import emit, join_room, disconnect
from app.extensions import db, socketio
from app.models import User, Conversation, ConversationMember, Message
from app.services.chat_service import (
    is_member,
    save_message,
    mark_conversation_read,
    serialize_conversation,
)

# Track active socket connections per user_id so multi-tab sessions behave accurately
active_user_sockets: dict[int, set[str]] = {}


def _broadcast_presence(user: User, is_online: bool):
    user.is_online = is_online
    user.last_seen = datetime.now(timezone.utc)
    db.session.commit()

    emit(
        "user_presence",
        {
            "user_id": user.id,
            "is_online": is_online,
            "last_seen": user.last_seen.isoformat(),
        },
        broadcast=True,
    )


@socketio.on("connect")
def handle_connect():
    user_id = session.get("user_id")
    if not user_id:
        disconnect()
        return False

    user = db.session.get(User, user_id)
    if not user:
        disconnect()
        return False

    sid = request.sid
    was_offline = user_id not in active_user_sockets or len(active_user_sockets[user_id]) == 0
    active_user_sockets.setdefault(user_id, set()).add(sid)

    # Personal room for notifications & sidebar updates
    join_room(f"user_{user_id}")

    # Join all rooms for user's existing conversations
    memberships = ConversationMember.query.filter_by(user_id=user_id).all()
    for m in memberships:
        join_room(f"conv_{m.conversation_id}")

        # Mark any 'sent' messages from others in these conversations as 'delivered'
        undelivered = Message.query.filter(
            Message.conversation_id == m.conversation_id,
            Message.sender_id != user_id,
            Message.status == "sent",
        ).all()
        if undelivered:
            ids = []
            for msg in undelivered:
                msg.status = "delivered"
                ids.append(msg.id)
            db.session.commit()
            emit(
                "messages_delivered",
                {"conversation_id": m.conversation_id, "message_ids": ids},
                room=f"conv_{m.conversation_id}",
            )

    if was_offline:
        _broadcast_presence(user, True)


@socketio.on("disconnect")
def handle_disconnect():
    user_id = session.get("user_id")
    if not user_id:
        return

    sid = request.sid
    if user_id in active_user_sockets:
        active_user_sockets[user_id].discard(sid)
        if not active_user_sockets[user_id]:
            del active_user_sockets[user_id]
            user = db.session.get(User, user_id)
            if user:
                _broadcast_presence(user, False)


@socketio.on("join_conversation")
def handle_join_conversation(data):
    user_id = session.get("user_id")
    if not user_id:
        return
    conv_id = data.get("conversation_id")
    if conv_id and is_member(int(conv_id), user_id):
        join_room(f"conv_{int(conv_id)}")


@socketio.on("send_message")
def handle_send_message(data):
    user_id = session.get("user_id")
    if not user_id:
        return {"error": "Unauthorized"}

    conv_id = data.get("conversation_id")
    content = data.get("content", "")
    if not conv_id:
        return {"error": "Missing conversation_id"}

    conv_id = int(conv_id)
    msg, err = save_message(conv_id, user_id, content)
    if err:
        emit("error_event", {"error": err})
        return

    msg_dict = msg.to_dict()
    conv = db.session.get(Conversation, conv_id)

    # Ensure all online members are joined to the room and emit message
    emit("new_message", msg_dict, room=f"conv_{conv_id}")

    # Update sidebar preview & unread counts for every participant
    for member in conv.members:
        emit(
            "conversation_updated",
            serialize_conversation(conv, member.user_id),
            room=f"user_{member.user_id}",
        )


@socketio.on("typing")
def handle_typing(data):
    user_id = session.get("user_id")
    if not user_id:
        return

    conv_id = data.get("conversation_id")
    is_typing = bool(data.get("is_typing"))
    if not conv_id or not is_member(int(conv_id), user_id):
        return

    user = db.session.get(User, user_id)
    emit(
        "user_typing",
        {
            "conversation_id": int(conv_id),
            "user_id": user_id,
            "username": user.username,
            "is_typing": is_typing,
        },
        room=f"conv_{int(conv_id)}",
        include_self=False,
    )


@socketio.on("mark_read")
def handle_mark_read(data):
    user_id = session.get("user_id")
    if not user_id:
        return

    conv_id = data.get("conversation_id")
    if not conv_id or not is_member(int(conv_id), user_id):
        return

    conv_id = int(conv_id)
    updated_ids = mark_conversation_read(conv_id, user_id)
    if updated_ids:
        emit(
            "messages_read",
            {
                "conversation_id": conv_id,
                "message_ids": updated_ids,
                "reader_id": user_id,
            },
            room=f"conv_{conv_id}",
        )