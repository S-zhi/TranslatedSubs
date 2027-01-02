class RapidBackend:
    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR

        self.engine = RapidOCR()

    def recognize(self, path, width, height):
        items, _ = self.engine(str(path))
        return items or []
