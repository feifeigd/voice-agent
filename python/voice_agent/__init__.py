"""voice-agent: 生成并分析正弦波 WAV 音频的示例。"""

from .audio_demo import analyze_audio, generate_audio
from .sf import load_audio

__all__ = ["generate_audio", "analyze_audio", "load_audio", "main"]


def main() -> None:
    """命令行入口：生成正弦波音频并输出其 WAV 元数据。"""
    generate_audio()
    analyze_audio()
