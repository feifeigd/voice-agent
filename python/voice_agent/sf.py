"""用 soundfile 读取 WAV 音频，转换成模型需要的 float32 格式。"""

from pathlib import Path

import numpy as np
import soundfile as sf

# 项目根目录下的示例音频（相对本文件定位，任意工作目录都可用）
DEFAULT_AUDIO = Path(__file__).resolve().parents[2] / "data" / "test.wav"


def load_audio(path: str | Path = DEFAULT_AUDIO) -> tuple[np.ndarray, int]:
    """读取音频，返回 (采样数组, 采样率)，采样数组为 float32。"""
    audio, sample_rate = sf.read(str(path))

    # 模型需要 float32
    audio = audio.astype("float32")
    return audio, sample_rate


def main() -> None:
    audio, sample_rate = load_audio()
    print("采样率:", sample_rate)
    print("音频形状:", audio.shape)
    print("数据类型:", audio.dtype)


if __name__ == "__main__":
    main()
