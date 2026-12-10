from flask import Blueprint, render_template, request, session, jsonify
from app.extensions import db, socketio
from app.models import User, Conversation, ConversationMember, Message
from app.routes.auth_routes import login_required
from app.services.chat_service import (
    is_member,
    get_membership,
    get_or_create_private_conversation,
    create_group_conversation,
    serialize_conversation,
    get_user_conversations,
    mark_conversation_read,
)

chat_bp = Blueprint("chat", __name__)


@chat_bp.route("/")
@login_required
def index():
    user = db.session.get(User, session["user_id"])
    return render_template("index.html", current_user=user.to_dict())


@chat_bp.route("/api/users/search", methods=["GET"])
@login_required
def search_users():
    q = (request.args.get("q") or "").strip()
    current_id = session["user_id"]

    query = User.query.filter(User.id != current_id)
    if q:
        query = query.filter(User.username.ilike(f"%{q}%"))

    users = query.order_by(User.is_online.desc(), User.username.asc()).limit(25).all()
    return jsonify({"users": [u.to_dict() for u in users]}), 200


@chat_bp.route("/api/conversations", methods=["GET"])
@login_required
def list_conversations():
    convs = get_user_conversations(session["user_id"])
    return jsonify({"conversations": convs}), 200


@chat_bp.route("/api/conversations/private", methods=["POST"])
@login_required
def start_private_chat():
    data = request.get_json(silent=True) or {}
    target_id = data.get("user_id")
    if not target_id or not str(target_id).isdigit():
        return jsonify({"error": "Valid user_id is required."}), 400

    conv, err = get_or_create_private_conversation(session["user_id"], int(target_id))
    if err:
        return jsonify({"error": err}), 400

    serialized = serialize_conversation(conv, session["user_id"])
    return jsonify({"conversation": serialized}), 200


@chat_bp.route("/api/conversations/group", methods=["POST"])
@login_required
def create_group():
    data = request.get_json(silent=True) or {}
    conv, err = create_group_conversation(
        creator_id=session["user_id"],
        name=data.get("name"),
        description=data.get("description", ""),
        member_ids=data.get("member_ids", []),
    )
    if err:
        return jsonify({"error": err}), 400

    # Notify all members to join the room & refresh sidebar
    for m in conv.members:
        socketio.emit(
            "conversation_updated",
            serialize_conversation(conv, m.user_id),
            room=f"user_{m.user_id}",
        )

    return jsonify({"conversation": serialize_conversation(conv, session["user_id"])}), 201


@chat_bp.route("/api/conversations/<int:conv_id>/messages", methods=["GET"])
@login_required
def get_messages(conv_id):
    user_id = session["user_id"]
    if not is_member(conv_id, user_id):
        return jsonify({"error": "Access denied."}), 403

    messages = (
        Message.query.filter_by(conversation_id=conv_id)
        .order_by(Message.created_at.asc())
        .limit(200)
        .all()
    )

    read_ids = mark_conversation_read(conv_id, user_id)
    if read_ids:
        socketio.emit(
            "messages_read",
            {"conversation_id": conv_id, "message_ids": read_ids, "reader_id": user_id},
            room=f"conv_{conv_id}",
        )

    return jsonify({"messages": [m.to_dict() for m in messages]}), 200


@chat_bp.route("/api/conversations/<int:conv_id>/members", methods=["POST"])
@login_required
def add_group_member(conv_id):
    user_id = session["user_id"]
    conv = db.session.get(Conversation, conv_id)
    if not conv or not conv.is_group:
        return jsonify({"error": "Group not found."}), 404

    requester = get_membership(conv_id, user_id)
    if not requester or requester.role != "admin":
        return jsonify({"error": "Only group admins can add members."}), 403

    data = request.get_json(silent=True) or {}
    new_uid = data.get("user_id")
    if not new_uid or not str(new_uid).isdigit():
        return jsonify({"error": "Invalid user ID."}), 400
    new_uid = int(new_uid)

    target_user = db.session.get(User, new_uid)
    if not target_user:
        return jsonify({"error": "User does not exist."}), 404

    if is_member(conv_id, new_uid):
        return jsonify({"error": "User is already in this group."}), 400

    db.session.add(ConversationMember(conversation_id=conv_id, user_id=new_uid, role="member"))
    actor = db.session.get(User, user_id)
    sys_msg = Message(
        conversation_id=conv_id,
        sender_id=user_id,
        content=f"{actor.username} added {target_user.username}",
        msg_type="system",
        status="read",
    )
    db.session.add(sys_msg)
    db.session.commit()

    socketio.emit("new_message", sys_msg.to_dict(), room=f"conv_{conv_id}")
    for m in conv.members:
        socketio.emit(
            "conversation_updated",
            serialize_conversation(conv, m.user_id),
            room=f"user_{m.user_id}",
        )

    return jsonify({"conversation": serialize_conversation(conv, user_id)}), 200


@chat_bp.route("/api/conversations/<int:conv_id>/members/<int:target_id>", methods=["DELETE"])
@login_required
def remove_group_member(conv_id, target_id):
    user_id = session["user_id"]
    conv = db.session.get(Conversation, conv_id)
    if not conv or not conv.is_group:
        return jsonify({"error": "Group not found."}), 404

    requester = get_membership(conv_id, user_id)
    if not requester:
        return jsonify({"error": "Access denied."}), 403

    # Allow admin to kick, or a member to leave voluntarily
    if requester.role != "admin" and user_id != target_id:
        return jsonify({"error": "Only admins can remove other members."}), 403

    target_membership = get_membership(conv_id, target_id)
    if not target_membership:
        return jsonify({"error": "Member not found in group."}), 404

    target_user = db.session.get(User, target_id)
    actor = db.session.get(User, user_id)
    db.session.delete(target_membership)

    action_text = (
        f"{actor.username} left the group"
        if user_id == target_id
        else f"{actor.username} removed {target_user.username}"
    )
    sys_msg = Message(
        conversation_id=conv_id,
        sender_id=user_id,
        content=action_text,
        msg_type="system",
        status="read",
    )
    db.session.add(sys_msg)
    db.session.commit()

    socketio.emit(
        "removed_from_conversation",
        {"conversation_id": conv_id},
        room=f"user_{target_id}",
    )
    socketio.emit("new_message", sys_msg.to_dict(), room=f"conv_{conv_id}")

    for m in conv.members:
        socketio.emit(
            "conversation_updated",
            serialize_conversation(conv, m.user_id),
            room=f"user_{m.user_id}",
        )

    return jsonify({"message": "Member removed."}), 200