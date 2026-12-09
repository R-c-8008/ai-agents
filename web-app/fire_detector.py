import hashlib
import io
import threading


MODEL_REPOSITORY = "SalahALHaismawi/yolov26-fire-detection"
MODEL_REVISION = "a15cd847ddd587e16ca1c77ae21bd6a352c972ef"
MODEL_SHA256 = "52684ddffd4797f1bc5ff1bd2b72af3ec34eabf0c1646c37f518bb766b27b79f"
CONFIDENCE_THRESHOLD = 0.5


class FireModelUnavailable(RuntimeError):
    """Raised when the model cannot be installed or loaded."""


class FireSmokeDetector:
    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    def detect(self, image_bytes):
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError as error:
            raise FireModelUnavailable(
                "Install web-app/requirements-fire.txt to enable fire detection."
            ) from error

        try:
            source_image = Image.open(io.BytesIO(image_bytes))
            if source_image.width > 1920 or source_image.height > 1080:
                raise ValueError("The camera frame dimensions exceed 1920x1080")
            image = source_image.convert("RGB")
        except (UnidentifiedImageError, OSError) as error:
            raise ValueError("The uploaded frame is not a valid image") from error

        model = self._get_model()
        with self._lock:
            results = model.predict(
                source=image,
                imgsz=640,
                conf=CONFIDENCE_THRESHOLD,
                device="cpu",
                verbose=False,
            )

        detections = []
        for result in results:
            for box in result.boxes:
                label = result.names[int(box.cls[0])].lower()
                if label not in {"fire", "smoke"}:
                    continue
                detections.append(
                    {
                        "label": label,
                        "confidence": float(box.conf[0]),
                    }
                )
        return detections

    def _get_model(self):
        if self._model is not None:
            return self._model

        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from huggingface_hub import hf_hub_download
                from huggingface_hub.errors import HfHubHTTPError
                from ultralytics import YOLO
            except ImportError as error:
                raise FireModelUnavailable(
                    "Install web-app/requirements-fire.txt to enable fire detection."
                ) from error

            try:
                weights_path = hf_hub_download(
                    repo_id=MODEL_REPOSITORY,
                    filename="best.pt",
                    revision=MODEL_REVISION,
                )
            except (HfHubHTTPError, OSError) as error:
                raise FireModelUnavailable(
                    "Could not download the fire model. Check internet access and retry."
                ) from error

            if self._file_sha256(weights_path) != MODEL_SHA256:
                raise FireModelUnavailable(
                    "The downloaded fire model failed its integrity check."
                )

            self._model = YOLO(weights_path)
            return self._model

    @staticmethod
    def _file_sha256(path):
        digest = hashlib.sha256()
        with open(path, "rb") as model_file:
            for chunk in iter(lambda: model_file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
