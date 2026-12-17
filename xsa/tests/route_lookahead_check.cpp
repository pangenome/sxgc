// Exact band/offset checker for the gated Route lookahead prototype.
// Builds a Route from RAW+INVERSE and prints a digest over band bounds, depth,
// width, loads and the exact decoded posting (rank, offset) sequence.
#include "finite_route64.hpp"
#include <charconv>
#include <string_view>

using namespace route64;

static U number(const char* x) {
    U v = 0;
    std::string_view s(x);
    auto [p, e] = std::from_chars(s.data(), s.data() + s.size(), v);
    need(e == std::errc{} && p == s.data() + s.size(), "unsigned argument");
    return v;
}

int main(int ac, char** av) {
    need(ac == 11, "RAW INVERSE NEW_PAYLOAD THREADS ARRAY_BYTES OTHER_FILE_BYTES TARGET STOP DEADLINE MODE");
    U team = number(av[4]), grant = number(av[5]), other = number(av[6]);
    U target = number(av[7]), end = number(av[9]);
    need(end <= INT64_MAX && team <= U(omp_get_num_procs()), "team/deadline");
    const std::string_view mode(av[10]);
    need(mode == "rows" || mode == "slots", "MODE must be rows or slots");
    rawview::Stop stop{av[8], end};
    stop.check();
    rawview::Input raw(av[1]), inv(av[2]);
    U n = raw.size, m = inv.size / 8;
    need(!(inv.size % 8) && other >= inv.size && Big(other) <= 2 * Big(n),
         "input geometry/scratch");
    omp_set_dynamic(0);
    rawview::Mem text;
    text.open(n, raw.fd);
    rawview::View v(text.bytes(), n, m, int(team), stop);
    v.build(inv.fd, grant);
    Route index(v, text.bytes(), n, m, int(team), stop);
    if (mode == "slots") {
        Route::Disjoint budget{1ULL << 60, 1ULL << 60, 0};
        index.build(av[3], target, grant, other, &budget);
    } else {
        index.build(av[3], target, grant, other);
    }
    viewproof::Digest root{};
    U max_desc = 0, max_depth = 0, total_desc = 0, total_rows = 0;
    viewproof::Sha all;
    for (U b = 0; b < index.bands.size(); ++b) {
        auto& band = index.bands[b];
        viewproof::Sha sha;
        for (U j = 0; j < band.width - Route::local_width(band.width); j += Route::WORD_DIGITS)
            sha.navigation(j, Route::key_word(text.bytes(), n, band.prefix_at, j));
        sha.navigation(band.lo, band.hi);
        sha.navigation(band.width, band.depth);
        sha.navigation(band.load.d, band.load.rows);
        U count = 0, rows = 0, last = 0;
        index.visit(b, [&](U r, U off, U token) {
            auto w = v.word(r);
            U owned = w.len - (w.next ? 8 : 0);
            need(off < owned && (!count || token > last), "decoded offset/order");
            last = token;
            need(index.contains(band, w.p + off, w.len - off), "wrong routing band");
            sha.navigation(r, off);
            ++count;
            rows += v.after_head(r) - r;
        });
        need(count == band.load.d && rows == band.load.rows, "decoded band coverage");
        auto d = sha.finish();
        all.put(d.data(), d.size());
        max_desc = std::max(max_desc, count);
        max_depth = std::max<U>(max_depth, band.width);
        total_desc += count;
        total_rows += rows;
    }
    need(total_desc == v.stats.owned && total_rows == n, "final coverage");
    root = all.finish();
    std::printf("LOOKCHECK mode=%.*s n=%" PRIu64 " m=%" PRIu64 " team=%" PRIu64
                " descriptors=%" PRIu64 " bands=%zu max_band_descriptors=%" PRIu64
                " max_depth=%" PRIu64 " root=%s\n",
                int(mode.size()), mode.data(), n, m, team, v.stats.owned,
                index.bands.size(), max_desc, max_depth, viewproof::hex(root).c_str());
    return 0;
}
