// W49 Wires|Run overlap policy unit tests.
// Compile with the worktree runtime include path (-I xsa/runtime).
#include "rolling/wires_run_overlap.hpp"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iterator>
#include <string>
#include <sys/wait.h>
#include <unistd.h>

using namespace wires_run_overlap;

static int failures = 0;
static void check(bool ok, const char* what) {
    if (!ok) { std::fprintf(stderr, "WIRES_RUN_TEST_FAIL %s\n", what); ++failures; }
}

static std::string read_file(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

static void expect_refusal(const char* label, const std::string& token, void (*fn)()) {
    const std::string log = std::string("/tmp/w49-wires-run-refuse-") + label + ".log";
    pid_t pid = ::fork();
    if (pid == 0) {
        int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd >= 0) { ::dup2(fd, STDERR_FILENO); ::close(fd); }
        fn();
        std::_Exit(0);
    }
    int status = 0;
    ::waitpid(pid, &status, 0);
    const bool exited75 = WIFEXITED(status) && WEXITSTATUS(status) == 75;
    const std::string err = read_file(log);
    if (!exited75 || err.find(token) == std::string::npos) {
        std::fprintf(stderr, "WIRES_RUN_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
                     label, WIFEXITED(status) ? WEXITSTATUS(status) : -1,
                     token.c_str(), err.c_str());
        ++failures;
    }
    ::unlink(log.c_str());
}

static void refuse_ready_zero() { (void)checked_ready_credit(0, 16); }
static void refuse_scan_zero() { (void)checked_scan_window(16, 0); }
static void refuse_pending() { check_pending_credit(5, 4); }
static void refuse_credit_zero() { check_pending_credit(1, 0); }

int main() {
    check(WIRES_RUN_POLICY_VERSION == 1, "policy version");
    check(WIRES_RUN_CERT_MAX_THREADS == 256, "cert thread cap");
    check(default_ready_credit(512, 256) == 256, "ready credit 512/256");
    check(default_ready_credit(4, 16) == 4, "ready credit 4/16");
    check(default_ready_credit(512, 0) == 1, "ready credit zero lanes floor");
    check(default_scan_window(512, 256) == 256, "scan window 512/256");
    check(default_scan_window(4, 16) == 4, "scan window 4/16");
    check(cert_threads_for(256) == 256, "cert threads 256");
    check(cert_threads_for(512) == 256, "cert threads capped 256");
    check(cert_threads_for(1) == 1, "cert threads 1");
    check(max_queue_bound(512, 256) == 512, "queue bound 512/256");
    check(max_queue_bound(4096, 16) == 128, "queue bound 4096/16");
    check(max_queue_bound(0, 0) == 1, "queue bound zero floor");
    const Policy p = policy(512, 256);
    check(p.schedule == Schedule::Lpt, "policy schedule lpt");
    check(p.ready_credit == 256 && p.scan_window == 256, "policy adaptive credits");
    check(p.cert_threads == 256, "policy cert threads");
    const Policy small = policy(4, 16);
    check(small.ready_credit == 4 && small.scan_window == 4 && small.cert_threads == 16,
          "policy small geometry");
    check(std::strcmp(schedule_name(p.schedule), "lpt") == 0, "schedule name");
    check_pending_credit(0, 1);
    check_pending_credit(4, 4);

    expect_refusal("ready-zero-dim", "PFP_WIRES_RUN_REFUSED kind=invalid_geometry term=ready_credit_zero_dimension",
                   refuse_ready_zero);
    expect_refusal("scan-zero-dim", "PFP_WIRES_RUN_REFUSED kind=invalid_geometry term=scan_window_zero_dimension",
                   refuse_scan_zero);
    expect_refusal("pending-over", "PFP_WIRES_RUN_REFUSED kind=queue_credit term=pending_exceeds_ready_credit",
                   refuse_pending);
    expect_refusal("credit-zero", "PFP_WIRES_RUN_REFUSED kind=queue_credit term=pending_exceeds_ready_credit",
                   refuse_credit_zero);

    if (failures) {
        std::fprintf(stderr, "WIRES_RUN_TEST_FAIL failures=%d\n", failures);
        return 1;
    }
    std::printf("WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0\n");
    return 0;
}
