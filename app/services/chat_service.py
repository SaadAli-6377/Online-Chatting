from datetime import datetime, timezone
from app.extensions import db
from app.models import User, Conversation, ConversationMember, Message


def is_member(conversation_id: int, user_id: int) -> bool:
    return (
        ConversationMember.query.filter_by(
            conversation_id=conversation_id, user_id=user_id
        ).first()
        is not None
    )


def get_membership(conversation_id: int, user_id: int):
    return ConversationMember.query.filter_by(
        conversation_id=conversation_id, user_id=user_id
    ).first()


def get_or_create_private_conversation(user_a_id: int, user_b_id: int):
    if user_a_id == user_b_id:
        return None, "Cannot start a conversation with yourself."

    other_user = db.session.get(User, user_b_id)
    if not other_user:
        return None, "Target user does not exist."

    # Find existing 1-to-1 conversation containing both users
    user_a_convs = (
        db.session.query(Conversation.id)
        .join(ConversationMember)
        .filter(
            Conversation.is_group.is_(False),
            ConversationMember.user_id == user_a_id,
        )
        .subquery()
    )

    existing = (
        db.session.query(Conversation)
        .join(ConversationMember)
        .filter(
            Conversation.id.in_(user_a_convs),
            ConversationMember.user_id == user_b_id,
        )
        .first()
    )

    if existing:
        return existing, None

    conv = Conversation(is_group=False, created_by=user_a_id)
    db.session.add(conv)
    db.session.flush()

    db.session.add(ConversationMember(conversation_id=conv.id, user_id=user_a_id, role="member"))
    db.session.add(ConversationMember(conversation_id=conv.id, user_id=user_b_id, role="member"))
    db.session.commit()
    return conv, None


def create_group_conversation(creator_id: int, name: str, description: str, member_ids: list):
    name = (name or "").strip()
    description = (description or "").strip()

    if len(name) < 2 or len(name) > 80:
        return None, "Group name must be between 2 and 80 characters."

    unique_ids = set(int(uid) for uid in member_ids if str(uid).isdigit())
    unique_ids.discard(creator_id)

    if len(unique_ids) < 1:
        return None, "Select at least 1 other member to create a group."

    valid_users = User.query.filter(User.id.in_(unique_ids)).all()
    if not valid_users:
        return None, "No valid users selected."

    conv = Conversation(
        is_group=True,
        name=name,
        description=description[:250],
        created_by=creator_id,
    )
    db.session.add(conv)
    db.session.flush()

    db.session.add(
        ConversationMember(conversation_id=conv.id, user_id=creator_id, role="admin")
    )
    for u in valid_users:
        db.session.add(
            ConversationMember(conversation_id=conv.id, user_id=u.id, role="member")
        )

    creator = db.session.get(User, creator_id)
    sys_msg = Message(
        conversation_id=conv.id,
        sender_id=creator_id,
        content=f"{creator.username} created the group \"{name}\"",
        msg_type="system",
        status="read",
    )
    db.session.add(sys_msg)
    db.session.commit()
    return conv, None


def serialize_conversation(conv: Conversation, current_user_id: int) -> dict:
    membership = get_membership(conv.id, current_user_id)
    last_read_id = membership.last_read_message_id if membership else 0

    last_msg = (
        Message.query.filter_by(conversation_id=conv.id)
        .order_by(Message.id.desc())
        .first()
    )

    unread_count = Message.query.filter(
        Message.conversation_id == conv.id,
        Message.id > last_read_id,
        Message.sender_id != current_user_id,
    ).count()

    members_data = []
    other_user = None
    for m in conv.members:
        u_dict = m.user.to_dict()
        u_dict["role"] = m.role
        members_data.append(u_dict)
        if not conv.is_group and m.user_id != current_user_id:
            other_user = m.user

    if conv.is_group:
        title = conv.name
        avatar_url = ""
        is_online = any(m.user.is_online and m.user_id != current_user_id for m in conv.members)
        subtitle = f"{len(conv.members)} members"
    else:
        title = other_user.username if other_user else "Unknown User"
        avatar_url = other_user.avatar_url if other_user else ""
        is_online = other_user.is_online if other_user else False
        subtitle = "Online" if is_online else (other_user.bio if other_user else "")

    return {
        "id": conv.id,
        "is_group": conv.is_group,
        "title": title,
        "description": conv.description,
        "avatar_url": avatar_url,
        "is_online": is_online,
        "subtitle": subtitle,
        "other_user_id": other_user.id if other_user else None,
        "my_role": membership.role if membership else "member",
        "members": members_data,
        "unread_count": unread_count,
        "last_message": last_msg.to_dict() if last_msg else None,
        "updated_at": (last_msg.created_at if last_msg else conv.updated_at).isoformat(),
    }


def get_user_conversations(user_id: int) -> list:
    convs = (
        db.session.query(Conversation)
        .join(ConversationMember)
        .filter(ConversationMember.user_id == user_id)
        .all()
    )
    serialized = [serialize_conversation(c, user_id) for c in convs]
    serialized.sort(key=lambda x: x["updated_at"], reverse=True)
    return serialized


def save_message(conversation_id: int, sender_id: int, content: str):
    content = (content or "").strip()
    if not content:
        return None, "Message cannot be empty."
    if len(content) > 4000:
        return None, "Message exceeds 4000 characters."

    if not is_member(conversation_id, sender_id):
        return None, "Unauthorized: You are not a member of this conversation."

    conv = db.session.get(Conversation, conversation_id)
    # Check if any recipient is currently online to mark as 'delivered' immediately
    recipients_online = any(
        m.user.is_online and m.user_id != sender_id for m in conv.members
    )
    initial_status = "delivered" if recipients_online else "sent"

    msg = Message(
        conversation_id=conversation_id,
        sender_id=sender_id,
        content=content,
        msg_type="text",
        status=initial_status,
    )
    conv.updated_at = datetime.now(timezone.utc)
    db.session.add(msg)
    db.session.flush()

    # Sender has implicitly read their own message
    sender_membership = get_membership(conversation_id, sender_id)
    if sender_membership:
        sender_membership.last_read_message_id = msg.id

    db.session.commit()
    return msg, None


def mark_conversation_read(conversation_id: int, user_id: int) -> list:
    membership = get_membership(conversation_id, user_id)
    if not membership:
        return []

    latest_msg = (
        Message.query.filter_by(conversation_id=conversation_id)
        .order_by(Message.id.desc())
        .first()
    )
    if not latest_msg:
        return []

    membership.last_read_message_id = latest_msg.id

    unread_from_others = Message.query.filter(
        Message.conversation_id == conversation_id,
        Message.sender_id != user_id,
        Message.status != "read",
    ).all()

    updated_ids = []
    for m in unread_from_others:
        m.status = "read"
        updated_ids.append(m.id)

    db.session.commit()
    return updated_ids