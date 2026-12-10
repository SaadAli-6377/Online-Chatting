import os
import re
import uuid
from werkzeug.utils import secure_filename
from flask import current_app
from app.extensions import db
from app.models import User

USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,24}$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def register_user(username: str, email: str, password: str):
    username = (username or "").strip()
    email = (email or "").strip().lower()

    if not USERNAME_REGEX.match(username):
        return None, "Username must be 3-24 characters (letters, numbers, underscores)."
    if not EMAIL_REGEX.match(email):
        return None, "Please enter a valid email address."
    if not password or len(password) < 6:
        return None, "Password must be at least 6 characters long."

    if User.query.filter_by(username=username).first():
        return None, "Username is already taken."
    if User.query.filter_by(email=email).first():
        return None, "An account with this email already exists."

    user = User(username=username, email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user, None


def authenticate_user(identifier: str, password: str):
    identifier = (identifier or "").strip()
    if not identifier or not password:
        return None, "Please provide both username/email and password."

    user = User.query.filter(
        (User.username == identifier) | (User.email == identifier.lower())
    ).first()

    if not user or not user.check_password(password):
        return None, "Invalid credentials."

    return user, None


def save_avatar(user: User, file_storage):
    if not file_storage or not file_storage.filename:
        return None, "No file selected."

    filename = secure_filename(file_storage.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in current_app.config["ALLOWED_EXTENSIONS"]:
        return None, "Allowed image types: PNG, JPG, JPEG, WEBP, GIF."

    unique_name = f"user_{user.id}_{uuid.uuid4().hex[:8]}.{ext}"
    save_path = os.path.join(current_app.config["UPLOAD_FOLDER"], unique_name)
    file_storage.save(save_path)

    user.avatar_url = f"/static/uploads/{unique_name}"
    db.session.commit()
    return user.avatar_url, None