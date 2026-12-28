"""OCR con el motor que trae Windows (Windows.Media.Ocr), sin instalar nada aparte.

    ocr = WindowsOcr("en-US")
    ocr.text(crop_bgr)      -> "BULBASAUR CANDY"

Necesita los paquetes `winrt-Windows.Media.Ocr` & cía. (ver requirements.txt) y
el idioma instalado en Windows (Configuración > Hora e idioma > Idioma).
"""

from __future__ import annotations

import asyncio

import cv2
import numpy as np


class WindowsOcr:
    def __init__(self, language: str = "en-US", scale: float = 1.0):
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine

        self.scale = scale
        if not OcrEngine.is_language_supported(Language(language)):
            have = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
            raise RuntimeError(f"El OCR de Windows no tiene el idioma {language} (instalados: {have})")
        self.engine = OcrEngine.try_create_from_language(Language(language))
        self._loop = asyncio.new_event_loop()

    def text(self, img: np.ndarray) -> str:
        """Texto de la imagen (BGR), líneas separadas por \\n."""
        return self._loop.run_until_complete(self._recognize(img))

    async def _recognize(self, img: np.ndarray) -> str:
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter

        if self.scale != 1.0:
            img = cv2.resize(img, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_CUBIC)
        bgra = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        h, w = bgra.shape[:2]
        writer = DataWriter()
        writer.write_bytes(bgra.tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, w, h,
                                                        BitmapAlphaMode.PREMULTIPLIED)
        result = await self.engine.recognize_async(bitmap)
        return "\n".join(line.text for line in result.lines)
