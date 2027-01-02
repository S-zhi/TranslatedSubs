def quad(rect, width, height):
    (x, y), (w, h) = rect
    return [
        [u * width, (1 - v) * height]
        for u, v in [(x, y + h), (x + w, y + h), (x + w, y), (x, y)]
    ]


class VisionBackend:
    def __init__(self):
        import Quartz
        import Vision

        self.vision = Vision
        self.quartz = Quartz

    def recognize(self, path, width, height):
        from Foundation import NSURL

        request = self.vision.VNRecognizeTextRequest.alloc().init()
        request.setUsesLanguageCorrection_(False)
        handler = self.vision.VNImageRequestHandler.alloc().initWithURL_options_(
            NSURL.fileURLWithPath_(str(path)), {}
        )
        ok, error = handler.performRequests_error_([request], None)
        if not ok:
            raise RuntimeError
        for observation in request.results():
            for item in observation.topCandidates_(1):
                yield (
                    quad(observation.boundingBox(), width, height),
                    str(item.string()),
                    float(item.confidence()),
                )
