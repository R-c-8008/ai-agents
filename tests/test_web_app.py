import io
import sys
from pathlib import Path

import pytest

WEB_APP_DIR = Path(__file__).resolve().parents[1] / "web-app"
sys.path.insert(0, str(WEB_APP_DIR))

from api import create_app
from network_camera import NetworkCameraError, validate_rtsp_url


@pytest.fixture
def client(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE_PATH": str(tmp_path / "test-users.db"),
        }
    )
    return app.test_client()


def register_and_login(client):
    response = client.post(
        "/api/register",
        json={
            "username": "homeowner",
            "email": "home@example.com",
            "password": "SecurePass1!",
        },
    )
    assert response.status_code == 201
    response = client.post(
        "/api/login",
        json={"username": "homeowner", "password": "SecurePass1!"},
    )
    assert response.status_code == 200


def test_root_serves_dashboard_and_camera_script(client):
    assert client.get("/").status_code == 200
    assert client.get("/cameraConnect.js").mimetype == "text/javascript"


def test_register_login_and_monitoring_flow(client):
    register_and_login(client)

    start = client.post("/api/start", json={"camera_name": "Kitchen"})
    assert start.status_code == 200
    camera_id = start.json["camera_id"]

    status = client.get("/api/status")
    assert status.json["monitoring"] is True
    assert status.json["cameras_connected"] == 1

    event = client.post(
        "/api/threats",
        json={
            "type": "motion_detected",
            "severity": "low",
            "description": "Motion detected in camera view",
            "source": "Kitchen",
        },
    )
    assert event.status_code == 201
    threat_id = event.json["threat"]["id"]
    assert client.get("/api/threats").json["threats"][0]["source"] == "Kitchen"

    assert client.post(f"/api/threats/{threat_id}/clear").status_code == 200
    assert client.get("/api/threats").json["threats"][0]["status"] == "cleared"

    assert client.post("/api/stop").json["status"] == "stopped"
    assert client.get("/api/status").json["monitoring"] is False
    cameras = client.get("/api/cameras").json["cameras"]
    assert cameras[0]["id"] == camera_id
    assert cameras[0]["connected"] == 0


def test_multiple_camera_sessions_can_run_and_stop_independently(client):
    register_and_login(client)
    first = client.post("/api/start", json={"camera_name": "Kitchen"})
    second = client.post("/api/start", json={"camera_name": "Garage"})

    assert first.status_code == second.status_code == 200
    assert client.get("/api/status").json["cameras_monitoring"] == 2
    assert client.post(f"/api/cameras/{first.json['camera_id']}/stop").status_code == 200
    assert client.get("/api/status").json["cameras_monitoring"] == 1
    assert client.post("/api/stop").json["status"] == "stopped"
    assert client.get("/api/status").json["cameras_monitoring"] == 0


def test_network_camera_rejects_non_private_hosts(client):
    register_and_login(client)
    response = client.post(
        "/api/cameras",
        json={
            "camera_name": "External",
            "stream_url": "rtsp://8.8.8.8:554/stream",
        },
    )
    assert response.status_code == 400
    assert "private or local network" in response.json["error"]


def test_rtsp_urls_are_limited_to_private_network_addresses():
    assert validate_rtsp_url("rtsp://user:pass@192.168.1.20:554/live")
    with pytest.raises(NetworkCameraError, match="private or local network"):
        validate_rtsp_url("rtsp://8.8.8.8:554/live")


def test_network_and_browser_cameras_can_monitor_concurrently(client, monkeypatch):
    class FakeNetworkStream:
        def __init__(self, stream_url):
            assert stream_url == "rtsp://192.168.1.20:554/stream"

        def snapshot(self):
            return b"jpeg-frame", None

        def close(self):
            pass

    monkeypatch.setattr("api.NetworkCameraStream", FakeNetworkStream)
    register_and_login(client)
    browser = client.post("/api/start", json={"camera_name": "Office webcam"})
    network = client.post(
        "/api/cameras",
        json={
            "camera_name": "Driveway",
            "stream_url": "rtsp://192.168.1.20:554/stream",
        },
    )

    assert browser.status_code == 200
    assert network.status_code == 201
    assert client.get("/api/status").json["cameras_monitoring"] == 2
    frame = client.get(f"/api/cameras/{network.json['camera_id']}/frame")
    assert frame.status_code == 200
    assert frame.mimetype == "image/jpeg"
    assert frame.data == b"jpeg-frame"
    assert client.post(f"/api/cameras/{network.json['camera_id']}/stop").status_code == 200
    assert client.get("/api/status").json["cameras_monitoring"] == 1


def test_monitoring_endpoints_require_login(client):
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/start", json={"camera_name": "Kitchen"}).status_code == 401
    assert client.post("/api/fire-detect").status_code == 401


def test_fire_detection_requires_active_monitoring(client):
    register_and_login(client)
    response = client.post(
        "/api/fire-detect",
        data={"frame": (io.BytesIO(b"jpeg-data"), "frame.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 409


def test_person_detection_requires_active_monitoring(client):
    register_and_login(client)
    response = client.post(
        "/api/person-detect",
        data={"frame": (io.BytesIO(b"jpeg-data"), "frame.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 409


def test_person_detection_returns_model_results_without_storing_frames(client):
    register_and_login(client)
    client.post("/api/start", json={"camera_name": "Kitchen"})

    class FakeDetector:
        def detect(self, image_bytes):
            assert image_bytes == b"jpeg-data"
            return [{"label": "person", "confidence": 0.79}]

    client.application.extensions["person_detector"] = FakeDetector()
    response = client.post(
        "/api/person-detect",
        data={"frame": (io.BytesIO(b"jpeg-data"), "frame.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert response.json == {"detections": [{"label": "person", "confidence": 0.79}]}


def test_fire_detection_returns_model_results_without_storing_frames(client):
    register_and_login(client)
    client.post("/api/start", json={"camera_name": "Kitchen"})

    class FakeDetector:
        def detect(self, image_bytes):
            assert image_bytes == b"jpeg-data"
            return [{"label": "smoke", "confidence": 0.81}]

    client.application.extensions["fire_detector"] = FakeDetector()
    response = client.post(
        "/api/fire-detect",
        data={"frame": (io.BytesIO(b"jpeg-data"), "frame.jpg", "image/jpeg")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert response.json == {"detections": [{"label": "smoke", "confidence": 0.81}]}
    assert client.get("/api/threats").json["threats"] == []


def test_invalid_requests_return_client_errors(client):
    assert client.post("/api/register", data="not json").status_code == 400
    register_and_login(client)
    assert client.post("/api/start", json={"camera_name": "  "}).status_code == 400
    response = client.post(
        "/api/threats",
        json={"severity": "impossible", "source": "Kitchen"},
    )
    assert response.status_code == 400
