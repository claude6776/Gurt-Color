// Its own name, so nothing here can replace the version every processor can run. build.sh links this file last for the same reason.
#define gurt gurt_wide
#include "gurt_core.h"
#include "wide.h"
#include <list>
#include <memory>
#include <mutex>
static_assert(__AVX2__ && __FMA__, "build with -mavx2 -mfma");
static std::mutex lock;
static std::list<std::unique_ptr<gurt_wide::Work>> spare;
void renderWide(const void *scene, const gurt_wide::Par &par, const std::function<void(int, float *, float *, float *)> &in, const std::function<void(int, const float *, const float *, const float *)> &out) {
  std::unique_ptr<gurt_wide::Work> w; { std::lock_guard<std::mutex> g(lock); if (!spare.empty()) { w = std::move(spare.front()); spare.pop_front(); } } if (!w) w = std::make_unique<gurt_wide::Work>();
  gurt_wide::render(*(const gurt_wide::Scene *)scene, *w, false, par, in, out);
  std::lock_guard<std::mutex> g(lock); if (spare.size() < 4) spare.push_back(std::move(w));
}
