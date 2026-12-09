import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import Flask, jsonify, request, send_file, session

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import auth
from fire_detector import FireModelUnavailable, FireSmokeDetector
from network_camera import NetworkCameraError, NetworkCameraStream
from person_detector import PersonDetector, PersonModelUnavailable


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "local-development-key"),
        DATABASE_PATH=os.environ.get(
            "DATABASE_PATH", str(APP_DIR / "users.db")
        ),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        MAX_MONITORED_CAMERAS=8,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    app.teardown_appcontext(auth.close_db)
    Path(app.config["DATABASE_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        auth.init_db()

    with sqlite3.connect(app.config["DATABASE_PATH"]) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS cameras (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                camera_type TEXT NOT NULL,
                connected INTEGER NOT NULL DEFAULT 1,
                monitoring INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS threats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                type TEXT NOT NULL,
                severity TEXT NOT NULL,
                description TEXT NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            );
            """
        )
        db.execute("UPDATE cameras SET connected = 0, monitoring = 0")

    app.extensions["monitoring_state"] = {"cameras": {}}
    app.extensions["network_camera_streams"] = {}
    app.extensions["fire_detector"] = FireSmokeDetector()
    app.extensions["person_detector"] = PersonDetector()

    @contextmanager
    def database():
        db = sqlite3.connect(app.config["DATABASE_PATH"])
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def login_required(view):
        from functools import wraps

        @wraps(view)
        def wrapped(*args, **kwargs):
            if not auth.is_authenticated(session):
                return jsonify({"error": "Authentication required"}), 401
            return view(*args, **kwargs)

        return wrapped

    @app.get("/")
    def index():
        return send_file(APP_DIR / "index.html")

    @app.get("/login")
    def login_page():
        return send_file(APP_DIR / "index.html")

    @app.get("/cameraConnect.js")
    def camera_connect_script():
        return send_file(APP_DIR / "cameraConnect.js", mimetype="text/javascript")

    @app.post("/api/register")
    def register():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        username = data.get("username")
        email = data.get("email")
        password = data.get("password", "")
        if not all(isinstance(value, str) and value.strip() for value in (username, email, password)):
            return jsonify({"error": "Username, email, and password are required"}), 400

        result = auth.register_user(username.strip(), password, email.strip())
        if not result["success"]:
            return jsonify({"error": result["error"]}), 400
        return jsonify({"status": "registered"}), 201

    @app.post("/api/login")
    def login():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        username = data.get("username")
        password = data.get("password", "")
        if not isinstance(username, str) or not username.strip():
            return jsonify({"error": "Username and password are required"}), 400
        if not isinstance(password, str) or not password:
            return jsonify({"error": "Username and password are required"}), 400

        result = auth.authenticate_user(username.strip(), password)
        if not result["success"]:
            return jsonify({"error": result.get("error", "Invalid credentials")}), 401

        session.clear()
        session["user_id"] = result["user_id"]
        session["username"] = result["username"]
        session["authenticated"] = True
        return jsonify({"status": "authenticated", "username": result["username"]})

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify({"status": "logged_out"})

    @app.get("/api/auth/status")
    def auth_status():
        if not auth.is_authenticated(session):
            return jsonify({"authenticated": False})
        return jsonify(
            {"authenticated": True, "username": session.get("username")}
        )

    @app.post("/api/start")
    @login_required
    def start_monitoring():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        camera_name = data.get("camera_name", "Home webcam")
        if not isinstance(camera_name, str) or not camera_name.strip():
            return jsonify({"error": "Camera name cannot be empty"}), 400
        camera_name = camera_name.strip()[:80]
        if len(app.extensions["monitoring_state"]["cameras"]) >= app.config["MAX_MONITORED_CAMERAS"]:
            return jsonify(
                {"error": f"The monitoring limit is {app.config['MAX_MONITORED_CAMERAS']} cameras"}
            ), 409

        camera_id = str(uuid4())
        started_at = datetime.now().astimezone().isoformat()
        with database() as db:
            db.execute(
                """INSERT INTO cameras
                   (id, name, camera_type, connected, monitoring, created_at)
                   VALUES (?, ?, 'browser_webcam', 1, 1, ?)""",
                (camera_id, camera_name, started_at),
            )
        app.extensions["monitoring_state"]["cameras"][camera_id] = {
            "active": True,
            "camera_type": "browser_webcam",
            "started_at": started_at,
        }
        return jsonify(
            {
                "status": "started",
                "camera_id": camera_id,
                "camera_name": camera_name,
                "started_at": started_at,
            }
        )

    @app.post("/api/stop")
    @login_required
    def stop_monitoring():
        camera_states = app.extensions["monitoring_state"]["cameras"]
        camera_ids = list(camera_states)
        for camera_id in camera_ids:
            stop_camera(camera_id)
        return jsonify({"status": "stopped"})

    def stop_camera(camera_id):
        state = app.extensions["monitoring_state"]["cameras"].pop(camera_id, None)
        if state is None:
            return False
        stream = app.extensions["network_camera_streams"].pop(camera_id, None)
        if stream is not None:
            stream.close()
        with database() as db:
            db.execute(
                "UPDATE cameras SET monitoring = 0, connected = 0 WHERE id = ?",
                (camera_id,),
            )
        return True

    @app.post("/api/cameras")
    @login_required
    def add_network_camera():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        name = data.get("camera_name")
        stream_url = data.get("stream_url")
        if not isinstance(name, str) or not name.strip():
            return jsonify({"error": "Camera name cannot be empty"}), 400
        if not isinstance(stream_url, str) or not stream_url.strip():
            return jsonify({"error": "Enter the RTSP camera URL"}), 400
        if len(app.extensions["monitoring_state"]["cameras"]) >= app.config["MAX_MONITORED_CAMERAS"]:
            return jsonify(
                {"error": f"The monitoring limit is {app.config['MAX_MONITORED_CAMERAS']} cameras"}
            ), 409
        try:
            stream = NetworkCameraStream(stream_url.strip())
        except NetworkCameraError as error:
            return jsonify({"error": str(error)}), 400

        camera_id = str(uuid4())
        started_at = datetime.now().astimezone().isoformat()
        try:
            with database() as db:
                db.execute(
                    """INSERT INTO cameras
                       (id, name, camera_type, connected, monitoring, created_at)
                       VALUES (?, ?, 'network_camera', 1, 1, ?)""",
                    (camera_id, name.strip()[:80], started_at),
                )
        except sqlite3.Error:
            stream.close()
            raise

        app.extensions["network_camera_streams"][camera_id] = stream
        app.extensions["monitoring_state"]["cameras"][camera_id] = {
            "active": True,
            "camera_type": "network_camera",
            "started_at": started_at,
        }
        return jsonify(
            {
                "status": "started",
                "camera_id": camera_id,
                "camera_name": name.strip()[:80],
                "camera_type": "network_camera",
                "started_at": started_at,
            }
        ), 201

    @app.post("/api/cameras/<camera_id>/stop")
    @login_required
    def stop_single_camera(camera_id):
        if not stop_camera(camera_id):
            return jsonify({"error": "Camera not found"}), 404
        return jsonify({"status": "stopped"})

    @app.get("/api/status")
    @login_required
    def get_status():
        cameras = app.extensions["monitoring_state"]["cameras"]
        with database() as db:
            threat_count = db.execute("SELECT COUNT(*) FROM threats").fetchone()[0]
            camera_count = db.execute(
                "SELECT COUNT(*) FROM cameras WHERE connected = 1"
            ).fetchone()[0]
        return jsonify(
            {
                "monitoring": bool(cameras),
                "camera_id": next(iter(cameras), None),
                "started_at": next(
                    (state["started_at"] for state in cameras.values()), None
                ),
                "cameras_monitoring": len(cameras),
                "cameras_connected": camera_count,
                "threats_detected": threat_count,
                "detection_mode": "configurable_motion+advisory_fire_smoke+person",
            }
        )

    @app.get("/api/cameras")
    @login_required
    def get_cameras():
        with database() as db:
            cameras = db.execute(
                """SELECT id, name, camera_type, connected, monitoring, created_at
                   FROM cameras ORDER BY created_at DESC"""
            ).fetchall()
        return jsonify({"cameras": [dict(camera) for camera in cameras]})

    @app.get("/api/cameras/<camera_id>/frame")
    @login_required
    def get_network_camera_frame(camera_id):
        stream = app.extensions["network_camera_streams"].get(camera_id)
        if stream is None:
            return jsonify({"error": "Network camera is not active"}), 404
        frame_data, stream_error = stream.snapshot()
        if frame_data is None:
            return jsonify(
                {"error": stream_error or "Waiting for a frame from the camera"}
            ), 503
        return app.response_class(frame_data, mimetype="image/jpeg")

    def is_camera_active(camera_id):
        cameras = app.extensions["monitoring_state"]["cameras"]
        if camera_id:
            return camera_id in cameras
        return bool(cameras)

    @app.post("/api/fire-detect")
    @login_required
    def detect_fire():
        camera_id = request.form.get("camera_id")
        if not is_camera_active(camera_id):
            return jsonify({"error": "Start camera monitoring before fire detection"}), 409
        frame = request.files.get("frame")
        if frame is None or frame.mimetype != "image/jpeg":
            return jsonify({"error": "A JPEG camera frame is required"}), 400
        frame_data = frame.stream.read(1_500_001)
        if not frame_data:
            return jsonify({"error": "The camera frame is empty"}), 400
        if len(frame_data) > 1_500_000:
            return jsonify({"error": "The camera frame is too large"}), 413

        try:
            detections = app.extensions["fire_detector"].detect(frame_data)
        except FireModelUnavailable as error:
            return jsonify({"error": str(error)}), 503
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"detections": detections})

    @app.post("/api/person-detect")
    @login_required
    def detect_person():
        camera_id = request.form.get("camera_id")
        if not is_camera_active(camera_id):
            return jsonify({"error": "Start camera monitoring before person detection"}), 409
        frame = request.files.get("frame")
        if frame is None or frame.mimetype != "image/jpeg":
            return jsonify({"error": "A JPEG camera frame is required"}), 400
        frame_data = frame.stream.read(1_500_001)
        if not frame_data:
            return jsonify({"error": "The camera frame is empty"}), 400
        if len(frame_data) > 1_500_000:
            return jsonify({"error": "The camera frame is too large"}), 413

        try:
            detections = app.extensions["person_detector"].detect(frame_data)
        except PersonModelUnavailable as error:
            return jsonify({"error": str(error)}), 503
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"detections": detections})

    @app.delete("/api/cameras/<camera_id>")
    @login_required
    def delete_camera(camera_id):
        stop_camera(camera_id)
        with database() as db:
            cursor = db.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
        if cursor.rowcount == 0:
            return jsonify({"error": "Camera not found"}), 404
        return jsonify({"status": "deleted"})

    @app.get("/api/threats")
    @login_required
    def get_threats():
        with database() as db:
            threats = db.execute(
                """SELECT id, timestamp, type, severity, description, source, status
                   FROM threats ORDER BY id DESC LIMIT 200"""
            ).fetchall()
        return jsonify({"threats": [dict(threat) for threat in threats]})

    @app.post("/api/threats")
    @login_required
    def report_threat():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        threat_type = data.get("type", "motion_detected")
        severity = data.get("severity", "low")
        description = data.get("description", "Motion detected in camera view")
        source = data.get("source", "Browser webcam")
        if not all(isinstance(value, str) and value.strip() for value in (
            threat_type, severity, description, source
        )):
            return jsonify({"error": "Threat fields must be non-empty strings"}), 400
        if severity not in {"low", "medium", "high", "critical"}:
            return jsonify({"error": "Invalid severity"}), 400

        timestamp = datetime.now().astimezone().isoformat()
        with database() as db:
            cursor = db.execute(
                """INSERT INTO threats
                   (timestamp, type, severity, description, source)
                   VALUES (?, ?, ?, ?, ?)""",
                (timestamp, threat_type.strip(), severity, description.strip(), source.strip()),
            )
            threat_id = cursor.lastrowid
        return jsonify(
            {
                "status": "logged",
                "threat": {
                    "id": threat_id,
                    "timestamp": timestamp,
                    "type": threat_type.strip(),
                    "severity": severity,
                    "description": description.strip(),
                    "source": source.strip(),
                    "status": "active",
                },
            }
        ), 201

    @app.post("/api/threats/<int:threat_id>/clear")
    @login_required
    def clear_threat(threat_id):
        with database() as db:
            cursor = db.execute(
                "UPDATE threats SET status = 'cleared' WHERE id = ?",
                (threat_id,),
            )
        if cursor.rowcount == 0:
            return jsonify({"error": "Threat not found"}), 404
        return jsonify({"status": "cleared"})

    @app.post("/api/alerts/send")
    @login_required
    def log_alert():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "A JSON object is required"}), 400
        return jsonify(
            {
                "status": "recorded",
                "message": "Alert recorded locally; no external notification was sent.",
            }
        ), 202

    @app.get("/api/health")
    def health_check():
        return jsonify({"status": "healthy"})

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
