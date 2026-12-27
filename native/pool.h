// A few worker threads that stay around between frames. Used by exports and by the Resolve effect.
#pragma once
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>
namespace gurt {
struct Pool {
  std::vector<std::thread> t; std::mutex m; std::condition_variable go, done; const std::function<void(int, int)> *f = nullptr; int count = 0, step = 1, busy = 0; unsigned gen = 0; bool quit = false; std::atomic<int> next{0};
  explicit Pool(int n) { for (int i = 1; i < n; i++) t.emplace_back([this] { unsigned seen = 0; for (;;) { { std::unique_lock<std::mutex> l(m); go.wait(l, [&] { return quit || gen != seen; }); if (quit) return; seen = gen; } run(); { std::lock_guard<std::mutex> l(m); if (!--busy) done.notify_one(); } } }); }
  ~Pool() { { std::lock_guard<std::mutex> l(m); quit = true; } go.notify_all(); for (auto &x : t) x.join(); }
  void run() { for (int i; (i = next.fetch_add(step)) < count;) (*f)(i, std::min(count, i + step)); }
  void par(int n, const std::function<void(int, int)> &fn) { f = &fn; count = n; step = (std::max(1, n / (int(t.size() + 1) * 4)) + 1) / 2 * 2; next = 0; { std::lock_guard<std::mutex> l(m); busy = (int)t.size(); gen++; } go.notify_all(); run(); std::unique_lock<std::mutex> l(m); done.wait(l, [&] { return !busy; }); }
};
}
