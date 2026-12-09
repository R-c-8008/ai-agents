import io
import threading


PERSON_MODEL_NAME = "yolo11n.pt"
CONFIDENCE_THRESHOLD = 0.55


class PersonModelUnavailable(RuntimeError):
    """Raised when person detection cannot be loaded."""


class PersonDetector:
    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    def detect(self, image_bytes):
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError as error:
            raise PersonModelUnavailable(
                "Install web-app/requirements-fire.txt to enable person detection."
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
                if label != "person":
                    continue
                detections.append(
                    {
                        "label": "person",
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
                from ultralytics import YOLO
            except ImportError as error:
                raise PersonModelUnavailable(
                    "Install web-app/requirements-fire.txt to enable person detection."
                ) from error

            try:
                self._model = YOLO(PERSON_MODEL_NAME)
            except (OSError, RuntimeError) as error:
                raise PersonModelUnavailable(
                    "Could not download or load the person-detection model."
                ) from error
            return self._model
