#pragma once

#include <cstdint>
#include <string_view>

namespace sifas::mvEditorWeb {

constexpr std::string_view originPrefix = "http://127.0.0.1:";
constexpr std::string_view route = "/mv-studio";
constexpr std::string_view query = "?embedded=1&lang=";

inline uint16_t editorPort(std::string_view url, bool allowFragment = false) {
    if (url.substr(0, originPrefix.size()) != originPrefix || url.size() > 1024) return 0;
    url.remove_prefix(originPrefix.size());
    const auto slash = url.find('/');
    if (slash < 4 || slash > 5 || url.front() == '0') return 0;
    unsigned port = 0;
    for (const char c : url.substr(0, slash)) {
        if (c < '0' || c > '9') return 0;
        port = 10 * port + static_cast<unsigned>(c - '0');
    }
    if (port < 1024 || port > 65535) return 0;
    const auto path = url.substr(slash);
    const auto hash = path.find('#');
    const auto document = path.substr(0, hash);
    if (document.substr(0, route.size()) != route || (!allowFragment && hash != path.npos)) return 0;
    const auto parameters = document.substr(route.size());
    if (parameters.substr(0, query.size()) != query) return 0;
    const auto language = parameters.substr(query.size());
    if (language != "en" && language != "ko" && language != "ja" && language != "zh") return 0;
    for (const unsigned char c : path) {
        if (c <= 0x20 || c >= 0x7f || c == '\\') return 0;
    }
    return static_cast<uint16_t>(port);
}

inline bool permitsDocument(std::string_view url, uint16_t pairedPort) {
    return pairedPort && editorPort(url, true) == pairedPort;
}

inline bool permitsPairCode(std::string_view code) {
    if (code.size() != 22) return false;
    for (const unsigned char c : code) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
              (c >= 'A' && c <= 'Z') || c == '-' || c == '_')) return false;
    }
    return true;
}

} // namespace sifas::mvEditorWeb
