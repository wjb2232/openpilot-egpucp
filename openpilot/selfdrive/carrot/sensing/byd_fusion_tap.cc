#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>
#include <vector>

#include "mfr/mfr.h"
#include "perception_interface_mfrmsgs/perception_interface_mfrmsgs.h"

using Fusion = mmessage::perception_interface_mfrmsgs::MFRMessagePerceptionFusionObjectResult;
constexpr const char *topic = "/perception/fusion/smooth_object";
constexpr uint32_t max_payload = 2 * 1024 * 1024;
std::mutex events_mutex;
std::vector<std::string> partitions;

std::string to_hex(const char *data, size_t size) {
  constexpr const char hex[] = "0123456789abcdef";
  std::string result(size * 2, '0');
  for (size_t index = 0; index < size; ++index) {
    const auto value = static_cast<unsigned char>(data[index]);
    result[index * 2] = hex[value >> 4];
    result[index * 2 + 1] = hex[value & 15];
  }
  return result;
}

void log_event(const std::string &partition, const char *event, size_t id, const mfr::ProxyData *packet = nullptr,
               const mfr::MessageMeta *meta = nullptr) {
  std::lock_guard<std::mutex> guard(events_mutex);
  auto when = std::chrono::steady_clock::now().time_since_epoch();
  auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(when).count();
  std::printf("{\"event\":\"%s\",\"monotonic_ns\":%lld,\"id\":%zu,\"pub_ns\":%llu,\"recv_ns\":%llu",
              event, static_cast<long long>(ns), id,
              static_cast<unsigned long long>(packet ? packet->pub_time : 0),
              static_cast<unsigned long long>(packet ? packet->recv_time : 0));
  std::printf(",\"subscription_partition\":\"%s\"", partition.c_str());
  if (meta) {
    std::printf(",\"partition_hex\":\"%s\",\"real_topic_hex\":\"%s\"",
                to_hex(meta->partition.c_str(), meta->partition.size()).c_str(),
                to_hex(meta->real_topic_name.c_str(), meta->real_topic_name.size()).c_str());
  }
  if (packet && packet->ptr && packet->size && packet->size <= max_payload) {
    constexpr char hex[] = "0123456789abcdef";
    std::string payload(packet->size * 2, '0');
    for (uint32_t index = 0; index < packet->size; ++index) {
      payload[index * 2] = hex[packet->ptr[index] >> 4];
      payload[index * 2 + 1] = hex[packet->ptr[index] & 15];
    }
    std::printf(",\"payload\":\"%s\"", payload.c_str());
  }
  std::puts("}");
  std::fflush(stdout);
}

class FusionTap : public mfr::MFRNode {
 public:
  bool on_init(mfr::MFRNodeHandle *handle) override {
    for (const auto &partition : partitions) {
      mfr::MFRSubscriberConfig config;
      config.topic_name = topic;
      if (!partition.empty()) config.partitions.emplace_back(partition.c_str());
      config.queue_size = 8;
      const std::string thread_tag = "openpilot_byd_fusion_tap_" + partition;
      config.thread_tag = thread_tag.c_str();
      config.on_inited_done = [partition](size_t id) { log_event(partition, "initialized", id); };
      config.on_matched_publisher = [partition](size_t id) { log_event(partition, "matched", id); };
      config.on_removed_publisher = [partition](size_t id) { log_event(partition, "removed", id); };
      config.use_proxy_mode = true;
      config.raw_data_callback = [partition](const mfr::ProxyData &packet, const mfr::MessageMeta &meta) {
        log_event(partition, "packet", 0, &packet, &meta);
      };
      if (handle->communication_manager().subscribe<Fusion>(config) == nullptr) return false;
    }
    return true;
  }
};

MFR_REGISTER_NODE(FusionTap, "openpilot_byd_fusion_tap");

int main(int argc, char **argv) {
  if (argc < 2) return EXIT_FAILURE;
  for (int index = 2; index < argc; ++index) partitions.emplace_back(argv[index]);
  if (partitions.empty()) partitions.emplace_back();
  mfr::MFRMachineConfig machine_config{};
  const char *master_uri = std::getenv("MFR_MASTER_URI");
  if (!master_uri) return EXIT_FAILURE;
  machine_config.machine_url = master_uri;
  const std::string machine_name = std::string(argv[1]) + "_machine";
  machine_config.machine_name = machine_name.c_str();
  machine_config.machine_param_yaml = "{}";
  machine_config.enable_kv_data_sync = true;
  auto &machine = mfr::MFRNodeMachine::instance();
  mfr::MFRNodeConfig config{};
  config.node_type = "openpilot_byd_fusion_tap";
  config.node_name = argv[1];
  config.node_param_yaml = "{}";
  machine.register_node(config);
  if (!machine.init(machine_config) || !machine.run()) return EXIT_FAILURE;
  machine.join();
}
