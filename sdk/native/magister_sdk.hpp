#pragma once
#include "magister_sdk.h"
#include <memory>

namespace magister {
class Publisher {
    std::unique_ptr<magister_publisher, decltype(&magister_close)> handle_;
public:
    explicit Publisher(const char *directory)
        : handle_(magister_open(directory), magister_close) {}
    explicit operator bool() const noexcept { return static_cast<bool>(handle_); }
    int64_t seed(const char *json) { return magister_seed(handle_.get(), json); }
    int64_t patch(int64_t base, const char *json) { return magister_patch(handle_.get(), base, json); }
    bool heartbeat() { return magister_heartbeat(handle_.get()) != 0; }
    void close() { handle_.reset(); }
};
}
