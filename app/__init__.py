import os
from flask import Flask, jsonify
from app.config import Config
from app.extensions import db, socketio, csrf


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    socketio.init_app(app, async_mode="threading")

    from app.routes.auth_routes import auth_bp
    from app.routes.chat_routes import chat_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(chat_bp)

    from app.sockets import events  # noqa: F401

    with app.app_context():
        db.create_all()

    @app.errorhandler(400)
    def bad_request(e):
        return jsonify({"error": "Bad request or invalid CSRF token."}), 400

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Resource not found."}), 404

    @app.errorhandler(413)
    def file_too_large(e):
        return jsonify({"error": "File exceeds 2MB size limit."}), 413

    return app