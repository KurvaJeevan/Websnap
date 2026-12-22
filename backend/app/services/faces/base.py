from dataclasses import dataclass

import numpy as np


class FaceUnavailable(Exception):
    """Models are missing or cannot be loaded. Work waits; nothing fails."""


class NoFaceError(Exception): ...
class MultipleFacesError(Exception): ...


@dataclass
class Face:
    bbox: tuple[float, float, float, float]  # x, y, w, h as fractions of the image
    score: float                              # detector confidence (not identity confidence)
    embedding: np.ndarray                     # L2-normalised float32 vector
