// BYD 6G 相机 DDS YuvMsg -> 原始 NV12 落盘
// 订阅 imageCodec 在 yuv 模式发布的 DiData::YuvMsg(NV12),
// 原子写入 /dev/shm, 供 byd_camerad.py 打包成 VisionIPC 帧。
//
// 用法: byd_yuv_dump <topic> <output.nv12>
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "dds/RRService.hpp"

namespace {

std::atomic<bool> g_stop{false};

void on_signal(int) { g_stop.store(true); }

uint32_t read_u32(const std::vector<uint8_t>& d, size_t off) {
  uint32_t v = 0;
  std::memcpy(&v, d.data() + off, sizeof(v));
  return v;
}

uint64_t read_u64(const std::vector<uint8_t>& d, size_t off) {
  uint64_t v = 0;
  std::memcpy(&v, d.data() + off, sizeof(v));
  return v;
}

// CDR 布局(实测): +4 sensorId u32, +8 frameCount u64, +88 height u32,
// +92 width u32, +96 sequence length u32, +100 NV12 数据
struct FrameView {
  uint32_t width = 0;
  uint32_t height = 0;
  uint64_t frame_count = 0;
  const uint8_t* nv12 = nullptr;
  size_t nv12_size = 0;
};

bool parse_yuv_msg(const std::vector<uint8_t>& d, FrameView& out) {
  if (d.size() < 100 || read_u32(d, 0) > 64) return false;
  const uint32_t height = read_u32(d, 88);
  const uint32_t width = read_u32(d, 92);
  const uint32_t seq_len = read_u32(d, 96);
  if (width < 16 || width > 8192 || height < 16 || height > 8192) return false;
  if (seq_len != width * height * 3 / 2) return false;
  if (d.size() < 100 + static_cast<size_t>(seq_len)) return false;
  out.width = width;
  out.height = height;
  out.frame_count = read_u64(d, 8);
  out.nv12 = d.data() + 100;
  out.nv12_size = seq_len;
  return true;
}

bool write_atomic(const std::string& path, const uint8_t* data, size_t size) {
  const std::string tmp = path + ".tmp";
  std::ofstream file(tmp, std::ios::binary | std::ios::trunc);
  if (!file) return false;
  file.write(reinterpret_cast<const char*>(data), static_cast<std::streamsize>(size));
  file.flush();
  file.close();
  if (!file) return false;
  return std::rename(tmp.c_str(), path.c_str()) == 0;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc < 3) {
    std::cerr << "usage: byd_yuv_dump <topic> <output.nv12>\n";
    return 1;
  }
  const std::string topic = argv[1];
  const std::string output = argv[2];

  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);

  auto record = RRService::CreateRecordService(topic);
  if (!record) {
    std::cerr << "failed to create record service for " << topic << "\n";
    return 2;
  }

  std::mutex mutex;
  uint64_t written = 0;
  uint64_t last_frame = 0;
  bool have_last = false;
  const bool count_only = std::getenv("BYD_DUMP_COUNT_ONLY") != nullptr;

  record->regSampleFun([&](const RRService::Sample& sample) {
    std::lock_guard<std::mutex> lock(mutex);
    if (g_stop.load()) return;

    FrameView frame;
    if (!parse_yuv_msg(sample.data_bufer, frame)) {
      static uint64_t skipped = 0;
      if (skipped++ % 200 == 0)
        std::cerr << "skip sample: cdr_bytes=" << sample.data_bufer.size() << std::endl;
      return;
    }
    if (have_last && frame.frame_count == last_frame) return;

    if (!count_only && !write_atomic(output, frame.nv12, frame.nv12_size)) {
      std::cerr << "write failed: " << output << std::endl;
      return;
    }
    if (count_only && written == 0) {
      std::cout << "count-only mode, first frame=" << frame.frame_count << std::endl;
    }
    last_frame = frame.frame_count;
    have_last = true;
    ++written;
    if (written % 100 == 1) {
      std::cout << output << " frame=" << frame.frame_count << " "
                << frame.width << "x" << frame.height
                << " bytes=" << frame.nv12_size << " total=" << written << std::endl;
    }
  });

  record->start();
  std::cout << "dumping " << topic << " -> " << output << std::endl;

  while (!g_stop.load()) {
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
  }

  record->stop();
  std::lock_guard<std::mutex> lock(mutex);
  std::cout << "done, wrote " << written << " frames" << std::endl;
  return written > 0 ? 0 : 3;
}
