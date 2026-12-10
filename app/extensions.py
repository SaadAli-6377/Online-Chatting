from flask_sqlalchemy import SQLAlchemy
from flask_socketio import SocketIO
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
socketio = SocketIO(cors_allowed_origins="*", manage_session=False)
csrf = CSRFProtect()