
import threading

import numpy as np
from funasr import AutoModel


class ASREngine:
    def __init__(self) -> None:
        self.model = None
        # 防止多个请求同时调用同一个模型
        self.lock = threading.Lock()

    def load(self):
        print('Loading Paraformer model...')

        self.model = AutoModel(
            model='paraformer-zh',
            device='cpu',
            disable_update=True,
            trust_remote_code=False,
        )

        print('Paraformer model loaded.')

    def transcribe(self, audio: np.ndarray):
        if self.model is None:
            raise RuntimeError('ASR model is not loaded.')
        audio = np.asarray(audio, dtype=np.float32)

        if audio.ndim != 1:
            raise ValueError('Audio must be mono')

        if len(audio) == 0:
            raise ValueError('Audio is empty.')

        with self.lock:
            result = self.model.generate(input=audio)

        text = ''.join(item.get('text', '') for item in result)

        return text

asr_engine = ASREngine()
