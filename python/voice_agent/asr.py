"""基于 FunASR 的中文语音识别（paraformer-zh）。"""

from pathlib import Path

import numpy as np
import soundfile as sf
from funasr import AutoModel

# 项目根目录下的示例音频（相对本文件定位，任意工作目录都可用）
DEFAULT_AUDIO = Path(__file__).resolve().parents[2] / "data" / "hello.wav"


def load_audio(path: str | Path = DEFAULT_AUDIO) -> tuple[np.ndarray, int]:
    """读取音频，返回 (float32 单声道采样数组, 采样率)。"""
    audio, sample_rate = sf.read(str(path), dtype="float32")

    # 确保单声道
    if audio.ndim == 2:
        audio = audio.mean(axis=1)

    if sample_rate != 16000:
        raise ValueError("请先将音频转换为 16000 Hz")
    return audio, sample_rate


def transcribe(path: str | Path = DEFAULT_AUDIO) -> str:
    """识别语音，返回识别出的文本。"""
    audio, sample_rate = load_audio(path)
    print("采样率:", sample_rate)
    print("音频长度: %.2f 秒" % (len(audio) / sample_rate))

    model = AutoModel(
        model="paraformer-zh",  # 首次运行要从 ModelScope 下载约 990MB 的 paraformer-zh 模型
        device="cpu",
        disable_update=True,
    )

    print("正在识别...")
    result = model.generate(input=audio)
    return "\n".join(item.get("text", "") for item in result)


def main() -> None:
    text = transcribe()
    print("\n=== ASR 结果 ===\n")
    print(text)


if __name__ == "__main__":
    main()
