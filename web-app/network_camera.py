import ipaddress
import socket
import threading
import time
from urllib.parse import urlsplit


class NetworkCameraError(ValueError):
    """Raised when an RTSP camera cannot be validated or opened."""


def validate_rtsp_url(stream_url):
    if not isinstance(stream_url, str) or len(stream_url) > 2048:
        raise NetworkCameraError("Enter a valid RTSP camera URL.")
    try:
        parsed = urlsplit(stream_url)
        port = parsed.port
    except ValueError as error:
        raise NetworkCameraError("The RTSP camera URL is invalid.") from error

    if parsed.scheme not in {"rtsp", "rtsps"} or not parsed.hostname:
        raise NetworkCameraError("Use an rtsp:// or rtsps:// camera URL.")
    if parsed.fragment:
        raise NetworkCameraError("Camera URLs cannot contain fragments.")

    host = parsed.hostname
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(host, port or 554, type=socket.SOCK_STREAM)
            }
        except (OSError, ValueError) as error:
            raise NetworkCameraError("Could not resolve the camera host.") from error
    if not addresses or any(not address.is_private and not address.is_loopback for address in addresses):
        raise NetworkCameraError("Only cameras on a private or local network are allowed.")
    return stream_url


class NetworkCameraStream:
    def __init__(self, stream_url):
        validate_rtsp_url(stream_url)
        try:
            import cv2
        except ImportError as error:
            raise NetworkCameraError(
                "Install web-app/requirements-network-cameras.txt to connect RTSP/IP cameras."
            ) from error

        self._cv2 = cv2
        self._stream_url = stream_url
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._frame = None
        self._error = None
        self._thread = threading.Thread(target=self._capture, daemon=True)
        self._thread.start()

    def snapshot(self):
        with self._lock:
            return self._frame, self._error

    def close(self):
        self._stop_event.set()
        self._thread.join(timeout=3)

    def _capture(self):
        capture = None
        try:
            capture = self._cv2.VideoCapture(self._stream_url)
            if not capture.isOpened():
                with self._lock:
                    self._error = "Could not open the RTSP camera stream."
                return

            while not self._stop_event.is_set():
                success, frame = capture.read()
                if not success or frame is None:
                    with self._lock:
                        self._error = "The RTSP camera stopped sending frames."
                    time.sleep(0.5)
                    continue

                height, width = frame.shape[:2]
                scale = min(640 / width, 480 / height, 1)
                if scale < 1:
                    frame = self._cv2.resize(
                        frame, (int(width * scale), int(height * scale))
                    )
                success, encoded = self._cv2.imencode(
                    ".jpg", frame, [self._cv2.IMWRITE_JPEG_QUALITY, 75]
                )
                if success:
                    with self._lock:
                        self._frame = encoded.tobytes()
                        self._error = None
        except (self._cv2.error, OSError):
            with self._lock:
                self._error = "The RTSP camera stream encountered an error."
        finally:
            if capture is not None:
                capture.release()
