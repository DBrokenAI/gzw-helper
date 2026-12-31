"""Text reading on the processor only, so the graphics card stays with the game."""
import logging


class Ocr:
    def __init__(self, threads=2):
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        from rapidocr import RapidOCR
        self.engine = RapidOCR(params={
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Global.log_level": "error",
            "Global.use_cls": False,
            # Never enlarge a picture before looking for text: that is what makes
            # long thin strips slow. Callers scale small text up themselves.
            "Det.limit_type": "max",
            "Det.limit_side_len": 1600,
        })

    def __call__(self, img):
        r = self.engine(img)
        if r is None or r.boxes is None:
            return []
        return [(t, b, float(s)) for t, b, s in zip(r.txts, r.boxes, r.scores)]
