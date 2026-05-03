"""
Módulo de detección VICAR.

Envuelve el modelo ONNX para inferencia de vehículos.
Devuelve una lista de detecciones normalizadas.
"""

import logging
import cv2
import numpy as np
import onnxruntime as ort

logger = logging.getLogger(__name__)

class VehicleDetector:
    """
    Wrapper del modelo ONNX de detección de vehículos.

    Optimizaciones edge:
      - La sesión de ONNXRuntime se carga una sola vez.
      - Uso de CPUExecutionProvider (ideal para Raspberry Pi sin GPU discreta).
    """

    def __init__(self, model_path: str, confidence_threshold: float = 0.5, input_shape: tuple = (640, 640)) -> None:
        self.model_path = model_path
        self.confidence_threshold = confidence_threshold
        self.input_w, self.input_h = input_shape
        self._session = None
        self._input_name = None

        self._load_model()

    def _load_model(self) -> None:
        """Carga el modelo ONNX en memoria."""
        try:
            # Iniciamos la sesión forzando el uso de CPU para garantizar compatibilidad cruzada
            self._session = ort.InferenceSession(self.model_path, providers=['CPUExecutionProvider'])
            self._input_name = self._session.get_inputs()[0].name
            logger.info("Modelo ONNX cargado correctamente: %s", self.model_path)
        except Exception as e:
            logger.error("Error al cargar el modelo ONNX: %s", e)
            raise

    def detect(self, frame: np.ndarray) -> list[dict]:
        """
        Ejecuta inferencia sobre un frame BGR de OpenCV usando ONNXRuntime.
        """
        if self._session is None:
            return []

        try:
            h_orig, w_orig = frame.shape[:2]

            # 1. Pre-procesamiento (Formato que espera YOLO)
            img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = cv2.resize(img, (self.input_w, self.input_h))
            img = img.astype(np.float32) / 255.0  # Normalización 0-1
            img = np.transpose(img, (2, 0, 1))    # Cambiar de HWC a CHW
            img = np.expand_dims(img, axis=0)     # Agregar dimensión de batch [1, 3, 640, 640]

            # 2. Inferencia
            outputs = self._session.run(None, {self._input_name: img})[0]

            detections = []

            # Extraemos las predicciones (YOLO End-to-End sin NMS arroja típicamente [1, 300, 6])
            predictions = outputs[0]

            for pred in predictions:
                # El formato de predicción directa suele ser: [x1, y1, x2, y2, score, class_id]
                if len(pred) >= 6:
                    x1, y1, x2, y2, score, class_id = pred[:6]

                    if score < self.confidence_threshold:
                        continue

                    # Escalar coordenadas matemáticas a píxeles del frame original
                    x1_scaled = int((x1 / self.input_w) * w_orig)
                    y1_scaled = int((y1 / self.input_h) * h_orig)
                    x2_scaled = int((x2 / self.input_w) * w_orig)
                    y2_scaled = int((y2 / self.input_h) * h_orig)

                    detections.append({
                        'bbox': [x1_scaled, y1_scaled, x2_scaled, y2_scaled],
                        'confidence': float(score),
                        'class_id': int(class_id)
                    })

            return detections

        except Exception as e:
            logger.error("Error durante inferencia con ONNX: %s", e)
            return []