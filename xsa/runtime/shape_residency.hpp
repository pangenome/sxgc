#pragma once
#include "bit6/finish_spool.h"
#include <optional>

namespace shape_residency {
using U = uint64_t;
// Keep one sixteenth of the spendable allowance for unpriced controls.
inline U usable(U allowance) { return allowance - (allowance/16 + (allowance%16 != 0)); }
inline std::optional<bool> forced(const char* key) {
    const char* s = std::getenv(key);
    if (!s) return {};
    if (!*s || std::strspn(s,"0123456789") != std::strlen(s))
        throw std::runtime_error(std::string(key)+" expects a nonnegative decimal");
    return s[std::strspn(s,"0")] != '\0';
}
struct Choice {
    bool buckets;
    const char* reason;
};
inline Choice choose(U footprint,U grant,U margin,std::optional<bool> force) {
    if (force) return {*force,*force ? "forced_buckets" : "forced_resident"};
    return footprint > grant-margin ? Choice{true,"footprint_exceeds_grant"} : Choice{false,"footprint_fits_grant"};
}
inline void journal(const char* site,Choice shape,U footprint,U grant,U margin,U sequential,const std::string& detail) {
    std::string line=std::string("XSA_SHAPE site=")+site+" choice="+(shape.buckets?"buckets":"resident")+
        " footprint="+std::to_string(footprint)+" grant="+std::to_string(grant)+" reason="+shape.reason+
        " margin="+std::to_string(margin)+" sequential_footprint="+std::to_string(sequential)+" "+detail;
    finish_spool::journal(line);
    std::fprintf(stderr,"%s\n",line.c_str());
}
}
