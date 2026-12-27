#pragma once
#include <functional>
/** The renderer in gurt_core.h built for AVX2. scene is a gurt::Scene. Only call it when the processor has AVX2 and FMA. */
void renderWide(const void *scene, const std::function<void(int, const std::function<void(int, int)> &)> &par, const std::function<void(int, float *, float *, float *)> &in, const std::function<void(int, const float *, const float *, const float *)> &out);
