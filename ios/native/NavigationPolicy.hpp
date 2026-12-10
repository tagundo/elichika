#pragma once
#include <cmath>
#include <cstring>

namespace elichika {
// Destinations share four retained documents. Switching within management or
// between the asset editor and viewer never replaces their WebKit document.
enum class Destination : int {
    server, accounts, serverSettings, content, assetTools, viewer,
    appSettings, gameSettings, downloads, help, mv, count
};
inline constexpr Destination navigationOrder[] = {
    Destination::server, Destination::accounts, Destination::serverSettings, Destination::content,
    Destination::assetTools, Destination::viewer, Destination::mv, Destination::appSettings,
    Destination::gameSettings, Destination::downloads, Destination::help
};

inline int webSection(Destination destination) {
    switch (destination) {
        case Destination::server: case Destination::serverSettings:
        case Destination::appSettings: case Destination::downloads: case Destination::help: return 0;
        case Destination::accounts: return 1;
        case Destination::content: return 2;
        case Destination::assetTools: case Destination::viewer: case Destination::mv: return 3;
        default: return -1;
    }
}
inline const char *managementPage(Destination destination) {
    switch (destination) {
        case Destination::server: return "server";
        case Destination::serverSettings: return "server_settings";
        case Destination::appSettings: return "app_settings";
        case Destination::downloads: return "downloads";
        case Destination::help: return "help";
        default: return nullptr;
    }
}
inline const char *editorPage(Destination destination) {
    switch (destination) {
        case Destination::assetTools: return "tools";
        case Destination::viewer: return "viewer";
        case Destination::mv: return "mv";
        default: return nullptr;
    }
}
inline Destination editorDestination(const char *section) {
    if (section)
        for (const auto destination : navigationOrder)
            if (const char *page = editorPage(destination); page && std::strcmp(page, section) == 0)
                return destination;
    return Destination::count;
}

struct AppUISize {
    const char *name;
    double scale;
};

inline const AppUISize *appUISize(const char *name) {
    static constexpr AppUISize sizes[] = {
        {"small", 0.8}, {"slightlySmall", 0.9}, {"normal", 1.0}, {"slightlyLarge", 1.1}, {"large", 1.2}
    };
    if (name)
        for (const auto &size : sizes)
            if (std::strcmp(size.name, name) == 0) return &size;
    return nullptr;
}

inline bool wideNavigation(double width) { return std::isfinite(width) && width>=760; }
}
