#include "../NavigationPolicy.hpp"
#include <cassert>
#include <cstring>
int main() {
    using namespace elichika;
    assert(!wideNavigation(390) && !wideNavigation(759) && wideNavigation(760) && wideNavigation(1024));
    assert(!wideNavigation(NAN) && !wideNavigation(INFINITY));
    assert(webSection(Destination::server)==webSection(Destination::appSettings));
    assert(webSection(Destination::server)==webSection(Destination::serverSettings));
    assert(webSection(Destination::assetTools)==webSection(Destination::viewer));
    assert(webSection(Destination::mv)==webSection(Destination::viewer));
    assert(navigationOrder[5]==Destination::viewer && navigationOrder[6]==Destination::mv);
    assert(sizeof(navigationOrder)/sizeof(navigationOrder[0])==static_cast<int>(Destination::count));
    assert(webSection(Destination::accounts)!=webSection(Destination::content));
    assert(webSection(Destination::gameSettings)==-1);
    assert(webSection(static_cast<Destination>(99))==-1);
    assert(std::strcmp(managementPage(Destination::serverSettings),"server_settings")==0);
    assert(std::strcmp(managementPage(Destination::appSettings),"app_settings")==0);
    assert(!managementPage(Destination::viewer));
    assert(std::strcmp(editorPage(Destination::viewer),"viewer")==0);
    assert(std::strcmp(editorPage(Destination::assetTools),"tools")==0);
    assert(!editorPage(Destination::accounts));
    assert(std::strcmp(editorPage(Destination::mv),"mv")==0);
    assert(editorDestination("mv")==Destination::mv);
    assert(editorDestination("tools")==Destination::assetTools);
    assert(editorDestination("viewer")==Destination::viewer);
    assert(editorDestination("downloads")==Destination::count);
    assert(editorDestination(nullptr)==Destination::count);
    assert(appUISize("small")->scale==0.8);
    assert(appUISize("slightlySmall")->scale==0.9);
    assert(appUISize("normal")->scale==1);
    assert(appUISize("slightlyLarge")->scale==1.1);
    assert(appUISize("large")->scale==1.2);
    assert(!appUISize(nullptr) && !appUISize("1.2") && !appUISize("Large"));
}
