from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, session, jsonify
from app.extensions import db
from app.models import User
from app.services.auth_service import register_user, authenticate_user, save_avatar

auth_bp = Blueprint("auth", __name__)


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.auth_page"))
        user = db.session.get(User, session["user_id"])
        if not user:
            session.clear()
            return redirect(url_for("auth.auth_page"))
        return f(*args, **kwargs)

    return decorated


@auth_bp.route("/auth", methods=["GET"])
def auth_page():
    if "user_id" in session and db.session.get(User, session["user_id"]):
        return redirect(url_for("chat.index"))
    return render_template("auth.html")


@auth_bp.route("/api/auth/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or request.form
    user, err = register_user(
        data.get("username"), data.get("email"), data.get("password")
    )
    if err:
        return jsonify({"error": err}), 400

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"message": "Account created.", "user": user.to_dict()}), 201


@auth_bp.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or request.form
    user, err = authenticate_user(data.get("identifier"), data.get("password"))
    if err:
        return jsonify({"error": err}), 401

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"message": "Logged in.", "user": user.to_dict()}), 200


@auth_bp.route("/api/auth/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"message": "Logged out."}), 200


@auth_bp.route("/api/profile", methods=["POST"])
@login_required
def update_profile():
    user = db.session.get(User, session["user_id"])
    bio = request.form.get("bio")
    if bio is not None:
        user.bio = bio.strip()[:140]

    if "avatar" in request.files and request.files["avatar"].filename:
        _, err = save_avatar(user, request.files["avatar"])
        if err:
            return jsonify({"error": err}), 400

    db.session.commit()
    return jsonify({"user": user.to_dict()}), 200