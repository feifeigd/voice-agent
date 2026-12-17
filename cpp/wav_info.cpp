#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

constexpr int EXEC_SUCCESS = 0;
constexpr int EXEC_FAILED = 1;

uint32_t read_u32(std::istream& in) {
    unsigned char b[4]{};
    in.read((char*)b, sizeof b);
    if(!in) {
        throw std::runtime_error("Unexpected EOF");
    }

    return uint32_t(b[0])
        | (uint32_t(b[1]) << 8)
        | (uint32_t(b[2]) << 16)
        | (uint32_t(b[3]) << 24);
}

uint16_t read_u16(std::istream& in) {
    unsigned char b[2]{};
    in.read((char*)b, sizeof b);
    if(!in) {
        throw std::runtime_error("Unexpected EOF");
    }

    return uint16_t(uint16_t(b[0]) | (uint16_t(b[1]) << 8));
}

std::string read_id(std::istream& in){
    char id[4]{};
    in.read(id, 4);
    if(!in) {
        throw std::runtime_error("Unexpected EOF");
    }

    return std::string(id, sizeof id);
}

int main(int argc, char* argv[]) {
    try {
        const std::string path = argc > 1 ? argv[1] : "data/test.wav";

        std::ifstream file{path, std::ios::binary};
        if(!file){
            std::cerr << "Cannot open: " << path << '\n';
            return EXEC_FAILED;
        }

        if (read_id(file) != "RIFF") {
            throw std::runtime_error("Not a RIFF file.");
        }

        const uint32_t riff_size = read_u32(file);

        if(read_id(file) != "WAVE") {
            throw std::runtime_error("Not a WAVE file.");
        }

        uint16_t audio_format = 0;
        uint16_t channels = 0;
        uint16_t bits_per_sample = 0;
        uint32_t sample_rate = 0;
        uint32_t data_size = 0;

        bool has_fmt = false;
        bool has_data = false;

        while (file) {
            const std::string chunk_id = read_id(file);
            const uint32_t chunk_size = read_u32(file);

            if (chunk_id == "fmt ") {
                if (chunk_size < 16) {
                    throw std::runtime_error("Invalid fmt chunk");
                }

                audio_format = read_u16(file);
                channels = read_u16(file);
                sample_rate = read_u32(file);

                const uint32_t byte_rate = read_u32(file);
                const uint16_t block_align = read_u16(file);

                bits_per_sample = read_u16(file);

                // 跳过 fmt 扩展数据
                file.seekg(chunk_size - 16, std::ios::cur);

                has_fmt = true;

                std::cout << "Byte rate: " << byte_rate << '\n'
                    << "Block align: " << block_align << '\n';
            } else if (chunk_id == "data") {
                data_size = chunk_size;
                file.seekg(chunk_size, std::ios::cur);
                has_data = true;
            } else {
                // 跳过未知 chunk
                file.seekg(chunk_size, std::ios::cur);
            }

            // RIFF Chunk 按偶字节对齐
            if (chunk_size % 2 != 0) {
                file.seekg(1, std::ios::cur);
            }

            if (!file) {
                throw std::runtime_error("Invalid WAV chunk");
            }

            if (has_fmt && has_data) {
                break;
            }
        } // while

        if (!has_fmt || !has_data) {
            throw std::runtime_error("Missing fmt or data chunk");
        }

        std::cout << "\n=== WAV Info ===\n"
            << "RIFF size: " << riff_size << '\n'
            << "Audio format: " << audio_format << '\n'
            << "Channels: " << channels << '\n'
            << "Sample rate: " << sample_rate << '\n'
            << "Bits per sample: " << bits_per_sample << '\n'
            << "PCM data size: " << data_size << " bytes\n";

        if (audio_format == 1 && channels > 0 && sample_rate > 0 && bits_per_sample > 0 ) {
            const double bytes_per_frame = channels * (bits_per_sample / 8.);
            const double duration = data_size / (sample_rate * bytes_per_frame);

            std::cout << "Duration: " << duration << " seconds" << std::endl;
        }
    } catch(std::exception const& e) {
        std::cerr << "Error: " << e.what() << std::endl;
        return EXEC_FAILED;
    }

    return EXEC_SUCCESS;
}
