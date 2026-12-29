// Host-side tests for the WASM headers that do not depend on the MSFS SDK.
// Built and run by scripts/check.py.
#include <cmath>
#include <cstdint>
#include <cstdio>

#include "wasm_module.h"

static int failed = 0;

static void near(const char* name, const double actual, const double expected, const double eps = 1e-6)
{
    if (std::fabs(actual - expected) <= eps)
        return;
    std::printf("%s: expected %f, got %f\n", name, expected, actual);
    ++failed;
}

int main()
{
    using namespace fsc::interp;

    // Headings must cross north the short way, bank/pitch must cross +-180.
    near("lerp_360 across north", lerp_360_deg(350, 10, 0.5), 0);
    near("lerp_360 backwards", lerp_360_deg(10, 350, 0.25), 5);
    near("lerp_180 across 180", std::fabs(lerp_180_deg(170, -170, 0.5)), 180);
    near("lerp_180 plain", lerp_180_deg(-10, 10, 0.75), 5);

    // The first packet pins the peer clock to ours; later jitter is smoothed by 1%.
    time_shift shift;
    near("time_shift first", shift.to_local_sec(100.0, 5000), 100.0);
    near("time_shift jitter", shift.to_local_sec(101.1, 6000), 101.001);

    const auto fn = [](const double a, const double b, const double t, double& o) { o = lerp(a, b, t); };

    // Samples at least 0.2 s apart are kept and interpolated between.
    stream_buffer<double> buffer;
    double                out = -1;
    if (buffer.interpolate(1.0, out, fn))
    {
        std::printf("empty buffer must not produce a value\n");
        ++failed;
    }
    buffer.push(1.0, 10);
    buffer.push(1.5, 20);
    buffer.interpolate(1.25, out, fn);
    near("buffer midpoint", out, 15);
    buffer.interpolate(0.5, out, fn);
    near("buffer holds first", out, 10);
    buffer.interpolate(9.0, out, fn);
    near("buffer holds last", out, 20);

    return failed ? 1 : 0;
}
