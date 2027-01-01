"""Text reading on the processor only, so the graphics card stays with the game."""
import hashlib
import logging
import threading
from collections import OrderedDict

import numpy as np

KEEP = 4000                     # lines remembered, a few hundred bytes each


def _calm():
    """Threads that wait for work sleep instead of spinning: the game can use that time."""
    from rapidocr.inference_engine.onnxruntime.main import OrtInferSession as Session
    if not hasattr(Session, "calm"):
        before = Session._init_sess_opts

        def opts(cfg):
            o = before(cfg)
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")
            return o
        Session._init_sess_opts, Session.calm = staticmethod(opts), True


class Ocr:
    def __init__(self, threads=2):
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        from rapidocr import RapidOCR
        _calm()
        self.known, self.whole, self.lock = OrderedDict(), OrderedDict(), threading.Lock()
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
        self.recognise, self.engine.recognize_txt = self.engine.recognize_txt, self.lines

    def lines(self, img):
        """Reads only lines it has not read before. Nearly all the work is in this step, and on an open menu
        almost every line is the same as a second ago, to the last pixel."""
        from rapidocr.ch_ppocr_rec.typings import TextRecOutput
        keys = [(i.shape, hashlib.blake2b(i.tobytes(), digest_size=16).digest()) for i in img]
        new = [n for n, k in enumerate(keys) if k not in self.known]
        if new:
            got = self.recognise([img[n] for n in new])
            for n, text, score in zip(new, got.txts, got.scores):
                self.known[keys[n]] = text, score
        said = [self.known[k] for k in keys]
        for k in keys:
            self.known.move_to_end(k)
        while len(self.known) > KEEP:
            self.known.popitem(last=False)
        return TextRecOutput(imgs=img, txts=tuple(t for t, _ in said), scores=tuple(s for _, s in said), word_results=tuple(None for _ in said), elapse=0.0)

    def __call__(self, img):
        """A picture that is the same to the last pixel says the same. One at a time: the readers share this."""
        key = img.shape, hashlib.blake2b(np.ascontiguousarray(img), digest_size=16).digest()
        with self.lock:
            if key not in self.whole:
                r = self.engine(img)
                self.whole[key] = [] if r is None or r.boxes is None else [(t, b, float(s)) for t, b, s in zip(r.txts, r.boxes, r.scores)]
                while len(self.whole) > 60:
                    self.whole.popitem(last=False)
            self.whole.move_to_end(key)
            return list(self.whole[key])
