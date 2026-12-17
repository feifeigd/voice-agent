import matplotlib.pyplot as plt
import numpy as np
import soundfile as sf

# 1. 基础参数
SAMPLE_RATE = 16000
FRAME_LENGTH = 400 # 25ms， SAMPLE_RATE * 25 / 1000
FRAME_SHIFT = 160 # 10ms 帧移

N_FFT = 512
N_MELS= 80

F_MIN = 0
F_MAX = 8000

# 2. 读取音频

def load_audio(path):
    audio, sr = sf.read(path, dtype='float32')

    if audio.ndim == 2:
        audio.mean(axis=1)
    
    if sr != SAMPLE_RATE:
        raise ValueError(f'需要 {SAMPLE_RATE} Hz, 当前是 {sr} Hz')

    return audio

# 3. 音频分帧
def framing(audio):
    # 居中填充，便于保留开头和结尾
    pad = FRAME_LENGTH // 2

    audio = np.pad(
        audio,
        (pad, pad),
        mode='constant',
    )

    num_frames = 1 + (len(audio) - FRAME_LENGTH) // FRAME_SHIFT

    frames = np.zeros((num_frames, FRAME_LENGTH), dtype=np.float32)

    for i in range(num_frames):
        start = i * FRAME_SHIFT
        end = start + FRAME_LENGTH

        frames[i] = audio[start:end]

    return frames

# 4. 加 Hann 窗
def apply_window(frames):
    window = np.hanning(FRAME_LENGTH).astype(np.float32)

    return frames * window

# 5. FFT 计算功率谱
def calculate_power_spectrum(frames):
    spectrum = np.fft.rfft(frames, n=N_FFT, axis=1)

    power = np.abs(spectrum) ** 2

    return power

# 6. Hz 与Mel 互相转换
def hz_to_mel(hz: float):
    return 2595.0 * np.log10(1.0 + hz / 700.0)

def mel_to_hz(mel):
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

# 7. 创建 Mel Filter Bank
def create_mel_filter_bank():
    # 频率范围转为 Mel
    mel_min = hz_to_mel(F_MIN)
    mel_max = hz_to_mel(F_MAX)

    # 均匀划分 Mel 刻度
    mel_points = np.linspace(mel_min, mel_max, N_MELS + 2)

    # 转换回 Hz
    hz_points = mel_to_hz(mel_points)
    
    # 将 Hz 映射到 FFT bin
    bins = np.floor((N_FFT + 1) * hz_points / SAMPLE_RATE).astype(int)

    num_bins = N_FFT // 2 + 1

    filters = np.zeros((N_MELS, num_bins), dtype=np.float32)

    for m in range(N_MELS):
        left   = bins[m]
        center = bins[m + 1]
        right  = bins[m + 2]

        # 三角形左边
        for k in range(left, center):
            if center != left and k < num_bins:
                filters[m, k] = (k - left) / (center - left)

        # 三角形右边
        for k in range(center, right):
            if right != center and k < num_bins:
                filters[m, k] = (right - k) / (right - center)

    return filters
    
# 8. 计算 Log-Mel Spectrogram
def calculate_log_mel(power):
    filters = create_mel_filter_bank()

    # (时间数, 257)
    # @ (257, 80)
    # = (时间数, 80)
    mel_power = power @ filters.T 

    log_mel = np.log(mel_power + 1e-10)

    return log_mel

# 9. 主程序
def main():
    audio = load_audio('data/hello.wav')

    print('音频采样点:', len(audio))
    print('音频时长: ', len(audio) / SAMPLE_RATE)

    frames = framing(audio)

    print('分帧结果: ', frames.shape) # 	529 帧，每帧 400 个采样点

    windowed = apply_window(frames)

    power = calculate_power_spectrum(windowed)

    print('FFT 结果: ', power.shape) # 	529 帧，每帧 257 个频率点

    log_mel = calculate_log_mel(power)

    print('Log-Mel 结果: ', log_mel.shape) # 529 帧，每帧 80 个 Mel 特征

    # 绘图
    plt.figure(figsize=(12, 3))
    time_axis = np.arange(len(audio)) / SAMPLE_RATE
    plt.plot(time_axis, audio)
    plt.xlabel('Time (seconds)')
    plt.ylabel('Amplitude')
    plt.title('Audio Waveform')

    plt.tight_layout()
    plt.savefig('data/audio_waveform.png')

    plt.show()
    # return 

    plt.figure(figsize=(12, 5))

    plt.imshow(
        log_mel.T,
        origin='lower',
        aspect='auto',
        interpolation='nearest',
        extent=(
            0,
            len(audio) / SAMPLE_RATE,
            0,
            N_MELS,
        ),
    )
    plt.xlabel('Time (seconds)')
    plt.ylabel('Mel Bin')
    plt.title('Log-Mel Spectrogram')
    plt.colorbar(label='Log Energy')

    plt.tight_layout()
    plt.savefig('data/mel_spectrogram.png')

    plt.show()

    
if '__main__' == __name__:
    main()
