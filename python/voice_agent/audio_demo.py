
# 音频参数
import math
from pathlib import Path
import struct
import wave

# 采样率
SAMPLE_RATE = 16000
# 单声道
CHANNELS = 1
SAMPLE_WIDTH = 2 # 16 bit = 2 bytes
DURATION = 3 # 3秒音频
FREQUENCY = 440 # 440Hz 正弦波

OUTPUT = Path('data/test.wav')

def generate_audio():
    '''生成440Hz 正弦波 PCM 音频'''
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    samples = []

    for i in range(SAMPLE_RATE * DURATION):
        t = i / SAMPLE_RATE # 第几秒, i 是采样点序号

        # 生成正弦波，振幅范围 [-1, 1]， 相位 θ = 2πft
        value = math.sin(2 * math.pi * FREQUENCY * t)

        # 转换成有符号 16 bit PCM
        pcm_value = int(value * 32767)

        samples.append(struct.pack('<h', pcm_value))

    with wave.open(str(OUTPUT), 'wb') as wav:
        wav.setnchannels(CHANNELS)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(SAMPLE_RATE)

        wav.writeframes(b''.join(samples))
    print(f"音频生成成功 : {OUTPUT}")

def analyze_audio():
    '''读取并分析 WAV 文件'''
    with wave.open(str(OUTPUT), 'rb') as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        frames = wav.getnframes()

        duration = frames / sample_rate # 秒
        bitrate = sample_rate * channels * sample_width * 8
        audio_size = frames * channels * sample_width

        print('\n=== WAV 信息 ===')
        print(f'采样率: {sample_rate} Hz')
        print(f'声道数: {channels}')
        print(f'位深: {sample_width * 8} bit')
        print(f'采用点数: {frames}')
        print(f'时长: {duration:.2f} 秒')
        print(f'PCM 数据大小: {audio_size} bytes')
        print(f'PCM 比特率: {bitrate} bit/s')
        print(f'文件大小: {OUTPUT.stat().st_size} bytes') # WAV 文件头：44 字节 + PCM 音频数据：96000 字节。

if '__main__' == __name__:
    generate_audio()
    analyze_audio()
