# PulseChat — Real-Time Messaging Web Application

A full-stack, real-time messaging platform built with **Python Flask**, **Flask-SocketIO**, **SQLAlchemy (SQLite)**, and **Vanilla JavaScript**, featuring a modern dark UI inspired by WhatsApp Web, Telegram, and Discord.

## Features
- **Authentication & Security:** Session-based auth, Werkzeug PBKDF2 password hashing, CSRF protection (`Flask-WTF`), strict room membership verification, and XSS-safe rendering.
- **Real-Time 1-to-1 & Group Messaging:** Instant bidirectional WebSocket message delivery, persistent SQLite history, timestamps, and live typing indicators.
- **Delivery & Read Receipts:** Single checkmark (`✓` Sent), double checkmark (`✓✓` Delivered when recipient connects), and blue double checkmark (`✓✓` Read when opened).
- **Presence & Directory:** Live online/offline green status dots, user search, unread message counters, and profile avatar uploads.
- **Group Administration:** Create groups, view group details, add/remove members (admin-enforced), and leave groups with system audit messages.

## Installation & Running Locally

1. **Create and activate a virtual environment:**
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS/Linux:
   source venv/bin/activate