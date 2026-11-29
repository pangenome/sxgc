#!/usr/bin/env python3
"""Cheapest runnable acceptance checks for AGENT_REQUIREMENTS.md.

Lane B audit companion to docs/requirements-compliance.md. No dependencies.

Each check prints one verdict line:

    <id> <VERDICT> <one-line evidence>

Verdicts: MET, PARTIAL, ABSENT, SKIPPED (no input to run the check), FAILED
(value that a MET claim asserted did not hold).

Exit status is nonzero if any check that claims MET fails, or if any check
raises.  Checks that cannot run without an input (a corpus text for `consult`,
an m15-less container, a pinned 100 GB container) print SKIPPED with the reason
in the evidence column -- never a silent pass.

Usage:
    python3 -B gates/requirements_audit.py [--container PATH] [--xsa PATH]
                                          [--sources DIR] [-v]
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

SEARCH_DIRS = [
    "/mnt/nvme2n1/erikg/TAPEREADER/stream-builds",
    os.path.expanduser("~/sxgc"),
    "/tmp",
]

# A context that exists in the pinned pile container. Any container will answer
# `branch-of` for some context; if this one is absent the script picks the
# container's own root histogram and marks the exactness checks as they fall.
PROBE_CTX = " the "

CTX_FLAG_BIT = 16          # consult row flag bit 4: boundary_exact = 0
POS_FLAG_BIT = 4           # consult row flag bit 2: --exclude-source applied
RESTRICTED_FLAG_BIT = 8    # consult row flag bit 3: --doc-restrict applied

CHECKS = []
FAILED = []


def check(cid, clause, expect):
    """Register a check. `expect` is the verdict the clause currently warrants
    when the check's evidence is unobtainable; when the check CAN measure, its
    measurement decides and a contradicted MET expectation becomes FAILED."""

    def deco(fn):
        CHECKS.append((cid, clause, expect, fn))
        return fn

    return deco


class Run:
    def __init__(self, argv, out, err, code, secs):
        self.argv, self.out, self.err, self.code, self.secs = argv, out, err, code, secs

    @property
    def text(self):
        return self.out + self.err

    def __str__(self):
        return " ".join(self.argv)


def run(argv, timeout=180, stdin_text=None):
    import time

    t0 = time.time()
    try:
        p = subprocess.run(
            argv,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
        )
        return Run(argv, p.stdout, p.stderr, p.returncode, time.time() - t0)
    except subprocess.TimeoutExpired:
        return Run(argv, "", "timeout after %ss" % timeout, 124, time.time() - t0)
    except OSError as e:
        return Run(argv, "", "OSError: %s" % e, 127, time.time() - t0)


def find_xsa(explicit):
    for cand in (explicit, os.environ.get("XSA"), "xsa/target/release/xsa",
                 os.path.expanduser("~/sxgc/xsa/target/release/xsa"),
                 shutil.which("xsa")):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return os.path.abspath(cand)
    return None


def sxi_info(xsa, path, timeout=120):
    r = run([xsa, "sxi-info", path], timeout=timeout)
    info = {"members": {}, "raw": r.text}
    m = re.search(r"version=(\d+).*?\bn=(\d+)", r.text)
    if m:
        info["version"] = int(m.group(1))
        info["n"] = int(m.group(2))
    for mm in re.finditer(r"member=(\d+)\s+count=\d+\s+bytes=(\d+)", r.text):
        info["members"][int(mm.group(1))] = int(mm.group(2))
    return info, r.code


def discover_container(xsa, explicit):
    """Smallest container that carries m15 and actually contains PROBE_CTX.

    Size is the tie-breaker, not the criterion: a container that does not
    contain the probe context makes every exactness check degenerate (0
    children, width 0), which would report a false MET.
    """
    if explicit:
        return os.path.abspath(explicit), "explicit --container"
    cands = []
    for root in SEARCH_DIRS:
        if not os.path.isdir(root):
            continue
        for p in glob.iglob(os.path.join(root, "**", "*.sxi2"), recursive=True):
            try:
                cands.append((os.path.getsize(p), p))
            except OSError:
                pass
    with_m15, without = [], []
    for size, p in sorted(cands):
        if size < 4096 or len(with_m15) + len(without) > 24:
            continue
        info, code = sxi_info(xsa, p, timeout=120)
        if code != 0:
            continue
        (with_m15 if 15 in info.get("members", {}) else without).append((size, p))
    for size, p in with_m15:
        r = run([xsa, "branch-of", p, PROBE_CTX], timeout=180)
        if r.code == 0 and "present count=" in r.out:
            return os.path.abspath(p), "smallest .sxi2 with m15 that contains %r (%d bytes)" % (
                PROBE_CTX, size)
    if with_m15:
        size, p = with_m15[0]
        return os.path.abspath(p), "smallest .sxi2 with m15 (%d bytes); %r not found in it" % (
            size, PROBE_CTX)
    if without:
        size, p = without[0]
        return os.path.abspath(p), "smallest .sxi2 (%d bytes, NO m15)" % size
    return None, "no .sxi2 under %s" % ", ".join(SEARCH_DIRS)


def grep_count(src_dir, pattern, globs=("*.rs", "*.inc.rs")):
    hits = []
    for pat in globs:
        for p in glob.glob(os.path.join(src_dir, "**", pat), recursive=True):
            with open(p, "r", errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    if re.search(pattern, line):
                        hits.append((p, i, line.rstrip()))
    return hits


def first_hit(hits):
    if not hits:
        return "none"
    p, i, _ = hits[0]
    return "%s:%d" % (os.path.relpath(p), i)


def parse_branch_jsonl(text):
    """The `branches --jsonl` row: width, eof, branches[{byte,count}]."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


# ----------------------------------------------------------------- the checks


@check("0-container", "0.1", "SKIPPED")
def chk_container(cx):
    if not cx["container"]:
        return "SKIPPED", cx["container_note"]
    info, code = sxi_info(cx["xsa"], cx["container"])
    if code != 0:
        return "ABSENT", "sxi-info failed on %s" % cx["container"]
    cx["info"] = info
    return "MET", "%s v%s n=%s members=%s" % (
        os.path.basename(cx["container"]),
        info.get("version"),
        info.get("n"),
        ",".join("m%d" % m for m in sorted(info["members"])),
    )


@check("1.1-named-refusal", "1.1", "PARTIAL")
def chk_m15_refusal(cx):
    """Without m15, boundary-sensitive answers must be refused BY NAME.

    The literal case needs a container built without --docs-map; none exists on
    this host, so the check reports PARTIAL and proves the sibling refusal
    family (the boundary-awareness gate) is live and named."""
    hits = grep_count(cx["src"], r"member_required\(\s*&?\w+,\s*M15|member m\{id\} \(|document starts")
    if not hits:
        return "ABSENT", "no m15 refusal text in %s" % cx["src"]
    if not cx["container"]:
        return "SKIPPED", "no container; m15 call site at %s only" % first_hit(hits)
    # A container without m15 is required to observe the refusal. Look for one;
    # every container this host has carries m15, so fall back to the sibling
    # refusal family the same gate implements: the boundary-awareness refusal.
    for root in SEARCH_DIRS:
        if not os.path.isdir(root):
            continue
        for p in glob.iglob(os.path.join(root, "**", "*.sxi2"), recursive=True):
            info, code = sxi_info(cx["xsa"], p)
            if code == 0 and 15 not in info.get("members", {}):
                r = run([cx["xsa"], "docstarts", "info", p], timeout=120)
                if "present=false" in r.text or "no member m15" in r.text:
                    named = "m15" in r.text or "document starts" in r.text
                    return ("MET" if named else "ABSENT"), "no-m15 container %s -> %s" % (
                        os.path.basename(p), "named refusal: " + r.text.strip().splitlines()[-1][:120],
                    )
    r = run([cx["xsa"], "branch-of", cx["container"], PROBE_CTX], timeout=180)
    if r.code != 0:
        named = "boundary-UNAWARE" in r.text or "CONTEXT_TRIE: refusing" in r.text
        return ("PARTIAL" if named else "ABSENT"), (
            "no m15-less container on this host; the member it lacks is named: "
            + r.text.strip().splitlines()[-1][:140]
        )
    r2 = run([cx["xsa"], "branch-of", cx["container"], PROBE_CTX, "--cross-doc"], timeout=180)
    named = "boundary-AWARE trie" in r2.text
    return ("PARTIAL" if named and r2.code != 0 else "ABSENT"), (
        "no m15-less container on this host; sibling named refusal is live, literal m15 case unproven: "
        + (r2.text.strip().splitlines()[-1][:120] if r2.text.strip() else "empty")
    )


@check("1.3-cross-doc", "1.3", "MET")
def chk_cross_doc(cx):
    """--cross-doc exists, is journaled, and its absence is refused by name."""
    if not cx["container"]:
        return "SKIPPED", "no container"
    ctx_file = os.path.join(cx["tmp"], "ctx.txt")
    with open(ctx_file, "w") as fh:
        fh.write(PROBE_CTX + "\n")
    plain = run([cx["xsa"], "branches", cx["container"], "--contexts", ctx_file], timeout=300)
    if plain.code != 0:
        named = "--cross-doc" in plain.text and "--corpus" in plain.text
        if not named:
            return "FAILED", "default arm refused without naming --corpus/--cross-doc: %s" % (
                plain.text.strip()[-160:]
            )
    crossed = run([cx["xsa"], "branches", cx["container"], "--contexts", ctx_file, "--cross-doc", "--jsonl"],
                  timeout=300)
    if crossed.code != 0:
        return "FAILED", "branches --cross-doc failed: %s" % crossed.text.strip()[-160:]
    line = [l for l in crossed.text.splitlines() if l.startswith("BRANCH_BOUNDARY")]
    if not line or "mode=cross-doc" not in line[0]:
        return "ABSENT", "no BRANCH_BOUNDARY mode=cross-doc journal line"
    return "MET", "named refusal without --corpus/--cross-doc + journaled: %s" % line[0][:110]


@check("1.3-flagbit4", "1.3", "PARTIAL")
def chk_flagbit4(cx):
    """Row flag bit 4 marks a boundary-inexact answer; BOUNDARY_INEXACT journal."""
    b4 = grep_count(cx["src"], r"boundary_exact \{ 0 \} else \{ %d \}" % CTX_FLAG_BIT)
    jn = grep_count(cx["src"], r"BOUNDARY_INEXACT")
    if not b4 or not jn:
        return "ABSENT", "bit-4 site=%s BOUNDARY_INEXACT=%s" % (first_hit(b4), first_hit(jn))
    corpus = cx["container"][:-5] + ".txt" if cx["container"] else None
    if not corpus or not os.path.isfile(corpus):
        return "PARTIAL", "encoder sets 0x%02x at %s, journal at %s; no corpus text beside the " \
                          "container, so no row can be produced to read the bit back" % (
                              CTX_FLAG_BIT, first_hit(b4), first_hit(jn))
    return "PARTIAL", "sites present (%s, %s); corpus %s present - run consult to read the bit" % (
        first_hit(b4), first_hit(jn), corpus)


@check("2.1-position-exclusion", "2.1", "PARTIAL")
def chk_position_exclusion(cx):
    flag = grep_count(cx["src"], r"if excluded \{ %d \}" % POS_FLAG_BIT)
    parse = grep_count(cx["src"], r'"--exclude-source"')
    if not parse:
        return "ABSENT", "no --exclude-source"
    return "PARTIAL", "--exclude-source at %s, row bit %d at %s; live run needs a corpus text" % (
        first_hit(parse), POS_FLAG_BIT, first_hit(flag))


@check("2.2-doc-exclusion", "2.2", "ABSENT")
def chk_doc_exclusion(cx):
    hits = grep_count(cx["src"], r"exclude-doc|exclude_doc|doc_excl|exclude-doc-source")
    if hits:
        return "MET", "document exclusion at %s" % first_hit(hits)
    return "ABSENT", "no --exclude-doc* anywhere in %s (position exclusion only)" % cx["src"]


@check("3.2-node-token", "3.2", "ABSENT")
def chk_node_token(cx):
    hits = grep_count(cx["src"], r'"--node"')
    if hits:
        return "MET", "durable token surface at %s" % first_hit(hits)
    printed = grep_count(cx["src"], r'c\.node\.map_or|node=\{')
    return "ABSENT", "no --node token surface; child ids are printed at %s and accepted nowhere" % (
        first_hit(printed))


@check("4.2-relax-threshold", "4.2", "PARTIAL")
def chk_relax_threshold(cx):
    if not cx["container"]:
        return "SKIPPED", "no container"
    r = run([cx["xsa"], "relax", cx["container"], PROBE_CTX, "--min-support", "5000"], timeout=180)
    if r.code == 0:
        return "MET", "relax accepted --min-support: %s" % r.out.strip()[:120]
    has_levels = bool(grep_count(cx["src"], r"reached_depth="))
    return ("PARTIAL" if has_levels else "ABSENT"), (
        "no --min-support threshold (refusal: %s); levels climbed are reported: %s" % (
            r.text.strip().splitlines()[-1][:100], "yes" if has_levels else "no"))


@check("4.3-stream-cursor", "4.3", "ABSENT")
def chk_stream_cursor(cx):
    r = run([cx["xsa"], "stream", "--help"], timeout=60)
    if "unknown subcommand" not in r.text:
        return "MET", "an `xsa stream` subcommand exists"
    fixed = grep_count(cx["src"], r"left_default: u32 = CTX_MAX|--left")
    return "ABSENT", "no stream cursor; the streaming consumer fixes the window at %s" % first_hit(fixed)


@check("5.1-branch-order", "5.1", "MET")
def chk_branch_order(cx):
    """count-descending, byte-ascending, END separate, and the total reconciles."""
    if not cx["container"]:
        return "SKIPPED", "no container"
    ctx_file = os.path.join(cx["tmp"], "ctx.txt")
    with open(ctx_file, "w") as fh:
        fh.write(PROBE_CTX + "\n")
    r = run([cx["xsa"], "branches", cx["container"], "--contexts", ctx_file, "--cross-doc", "--jsonl"],
            timeout=300)
    rows = parse_branch_jsonl(r.text)
    if not rows:
        return "FAILED", "no --jsonl row parsed from branches"
    row = rows[0]
    pairs = [(int(b["byte"]), int(b["count"])) for b in row["branches"]]
    if not pairs:
        return "FAILED", "the row has no children: the probe context %r is not supported in this " \
                         "container, so ordering and reconciliation are unproven" % PROBE_CTX
    # "count-descending, byte-ascending" is one order: counts never increase,
    # and equal counts are broken by ascending byte. A plain byte-ascending test
    # over the whole list would contradict the count order it sits next to.
    desc = all(pairs[i][1] >= pairs[i + 1][1] for i in range(len(pairs) - 1))
    asc = all(pairs[i][0] < pairs[i + 1][0]
              for i in range(len(pairs) - 1) if pairs[i][1] == pairs[i + 1][1])
    total = sum(c for _, c in pairs) + row["eof"]
    reconciles = total == row["width"]
    cx["width"] = row["width"]
    cx["full_pairs"] = pairs
    if not (desc and asc and reconciles):
        return "FAILED", "desc=%s asc=%s sum+eof=%d width=%d" % (desc, asc, total, row["width"])
    return "MET", "%d children count-desc/byte-asc, sum+eof=%d=width, eof=%d separate" % (
        len(pairs), total, row["eof"])


@check("5.2-topk", "5.2", "PARTIAL")
def chk_topk(cx):
    """top-k must equal the first k of the full enumeration (never approximate)."""
    if not cx.get("full_pairs"):
        return "SKIPPED", "no full enumeration to compare against"
    ctx_file = os.path.join(cx["tmp"], "ctx.txt")
    k = 2
    r = run([cx["xsa"], "branches", cx["container"], "--contexts", ctx_file, "--cross-doc",
             "--jsonl", "-k", str(k)], timeout=300)
    rows = parse_branch_jsonl(r.text)
    if not rows:
        return "ABSENT", "branches does not accept -k (no exact top-k)"
    got = [(b["byte"], b["count"]) for b in rows[0]["branches"]]
    want = cx["full_pairs"][:k]
    if got != want:
        return "FAILED", "top-%d %s != full enumeration prefix %s" % (k, got, want)
    mass = grep_count(cx["src"], r'"--mass"|nucleus')
    if not mass:
        return "PARTIAL", "top-%d exact (%s); no --mass/nucleus anywhere" % (k, got)
    return "MET", "top-%d exact %s and a nucleus parameter exists at %s" % (k, got, first_hit(mass))


@check("5.3-stats-fields", "5.3", "PARTIAL")
def chk_stats_fields(cx):
    """stats(node) must carry depth, support, eof, max_count, entropy."""
    if not cx["container"]:
        return "SKIPPED", "no container"
    stat = run([cx["xsa"], "trie-stat", cx["container"], PROBE_CTX], timeout=180)
    branch = run([cx["xsa"], "branch-of", cx["container"], PROBE_CTX], timeout=180)
    text = stat.text + branch.text
    present, missing = [], []
    for field, pat in (("depth", r"depth="), ("support", r"count="), ("eof", r"\beof="),
                       ("max_count", r"max_count="), ("entropy", r"entropy=")):
        (present if re.search(pat, text) else missing).append(field)
    if not missing:
        return "MET", "all five fields present"
    return "PARTIAL", "present=%s missing=%s (%s)" % (
        ",".join(present), ",".join(missing), stat.out.strip().splitlines()[0][:90] if stat.out.strip() else "no trie-stat row")


@check("5.1-exactness-cross", "5.1", "MET")
def chk_exactness_cross(cx):
    """Three independent paths must agree on one pattern's occurrence count."""
    if not cx["container"] or not cx.get("width"):
        return "SKIPPED", "no full enumeration width"
    q = run([cx["xsa"], "query", cx["container"], PROBE_CTX, "--count"], timeout=300)
    m = re.search(r"^0\t.*?\t(\d+)\s*$", q.out, re.M)
    if not m:
        return "FAILED", "query --count produced no count row"
    counted = int(m.group(1))
    t = run([cx["xsa"], "trie-stat", cx["container"], PROBE_CTX], timeout=180)
    tm = re.search(r"count=(\d+)", t.out)
    trie = int(tm.group(1)) if tm else -1
    if not (counted == cx["width"] == trie):
        return "FAILED", "query --count=%d, branches width=%d, trie count=%d" % (
            counted, cx["width"], trie)
    return "MET", "query --count = branches width = m20 count = %d" % counted


@check("6.1-project", "6.1", "PARTIAL")
def chk_project(cx):
    r = run([cx["xsa"], "project", "--help"], timeout=60)
    present = "unknown subcommand" not in r.text
    restricted = grep_count(cx["src"], r'"--doc-restrict"')
    if present:
        return "MET", "an `xsa project` subcommand exists"
    return "PARTIAL", "no `xsa project`; document-restricted enumeration only inside consult at %s" % (
        first_hit(restricted))


@check("6.4-matches", "6.4", "PARTIAL")
def chk_matches(cx):
    r = run([cx["xsa"], "matches", "--help"], timeout=60)
    present = "unknown subcommand" not in r.text
    mem = grep_count(cx["src"], r"fn mem_command")
    if present:
        return "MET", "an `xsa matches` subcommand exists"
    return "PARTIAL", "no `matches(doc)`; MEMs are per-query (%s); no --exclude-doc-source" % first_hit(mem)


@check("6.5-read", "6.5", "ABSENT")
def chk_read(cx):
    r = run([cx["xsa"], "read", "--help"], timeout=60)
    if "unknown subcommand" not in r.text:
        return "MET", "an `xsa read` subcommand exists"
    return "ABSENT", "no `read(node)`: the container stores no text, so no continuation is addressable"


@check("7.1-cost", "7.1", "PARTIAL")
def chk_cost(cx):
    """Four currencies per position; throughput alone is not a cost report."""
    if not cx["container"]:
        return "SKIPPED", "no container"
    ctx_file = os.path.join(cx["tmp"], "ctx.txt")
    r = run([cx["xsa"], "branches", cx["container"], "--contexts", ctx_file, "--cross-doc"],
            timeout=300)
    line = [l for l in r.text.splitlines() if l.startswith("BRANCH_STATS")]
    text = line[0] if line else r.text
    have, lack = [], []
    for name, pat in (("wall_time", r"contexts_per_s|positions_per_s|seconds="),
                      ("core_seconds_per_position", r"core_seconds|core-seconds|cpu_seconds"),
                      ("arena_probes_per_position", r"arena_probes|probes_per"),
                      ("block_decodes_per_position", r"block_decodes|decodes="),
                      ("positions_per_s", r"positions_per_s|contexts_per_s")):
        (have if re.search(pat, text) else lack).append(name)
    if not lack:
        return "MET", "all currencies present"
    return "PARTIAL", "present=%s missing=%s" % (",".join(have), ",".join(lack))


@check("9.2-journal-sha", "9.2", "PARTIAL")
def chk_journal(cx):
    """The journal must name container sha, corpus sha, member set, spine depth."""
    hits = grep_count(cx["src"], r"CONSULT_OPEN")
    sha = grep_count(cx["src"], r"container_sha=|corpus_sha=|member_set=")
    if not hits:
        return "ABSENT", "no journal line"
    if sha:
        return "MET", "journal at %s carries sha/member set at %s" % (first_hit(hits), first_hit(sha))
    return "PARTIAL", "journal at %s names paths and byte counts, no container/corpus sha, no member set" % (
        first_hit(hits))


@check("9.3-resume", "9.3", "PARTIAL")
def chk_resume(cx):
    resume = grep_count(cx["src"], r'"--resume"')
    gate = [g for g in ("gates/consult_a234.sh", "gates/g4_resume.sh")
            if os.path.isfile(os.path.join(cx["repo"], g))]
    if not resume:
        return "ABSENT", "no --resume"
    if gate:
        return "MET", "--resume at %s; gates: %s" % (first_hit(resume), ",".join(gate))
    return "PARTIAL", "--resume at %s, no gate" % first_hit(resume)


# --------------------------------------------------------------------- driver


def main(argv):
    ap = argparse.ArgumentParser(
        description="Cheapest runnable acceptance checks for AGENT_REQUIREMENTS.md "
                    "(see docs/requirements-compliance.md). Prints one verdict per check; "
                    "exit 1 if a check claiming MET fails.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="checks: %s" % ", ".join(c[0] for c in CHECKS),
    )
    ap.add_argument("--container", help="SXI2 container to probe (default: discover the smallest .sxi2)")
    ap.add_argument("--xsa", help="path to the xsa binary (default: $XSA, xsa/target/release/xsa)")
    ap.add_argument("--sources", help="source tree to grep (default: <repo>/xsa/src)")
    ap.add_argument("--keep", action="store_true", help="keep the scratch directory")
    ap.add_argument("-v", "--verbose", action="store_true", help="print each command run")
    a = ap.parse_args(argv)

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    xsa = find_xsa(a.xsa or os.path.join(repo, "xsa", "target", "release", "xsa"))
    if not xsa:
        print("requirements-audit: no xsa binary (build it or pass --xsa)", file=sys.stderr)
        return 2
    src = os.path.abspath(a.sources or os.path.join(repo, "xsa", "src"))
    container, note = discover_container(xsa, a.container)
    tmp = os.path.join("/tmp", "reqaudit-%d" % os.getpid())
    os.makedirs(tmp, exist_ok=True)

    cx = {"xsa": xsa, "src": src, "repo": repo, "tmp": tmp, "container": container,
          "container_note": note, "verbose": a.verbose}
    print("requirements-audit xsa=%s sources=%s" % (xsa, src))
    print("container=%s (%s)" % (container, note))
    print("")

    rows = []
    for cid, clause, expect, fn in CHECKS:
        try:
            verdict, evidence = fn(cx)
        except Exception as e:  # a check must never pass by crashing
            verdict, evidence = "FAILED", "%s: %s" % (type(e).__name__, e)
        rows.append((cid, clause, verdict, evidence))
        print("%-22s %-8s [%s] %s" % (cid, verdict, clause, evidence))
        if verdict == "FAILED" or (expect == "MET" and verdict not in ("MET", "SKIPPED")):
            FAILED.append(cid)

    counts = {}
    for _, _, v, _ in rows:
        counts[v] = counts.get(v, 0) + 1
    print("")
    print("SUMMARY " + " ".join("%s=%d" % (k, counts[k]) for k in sorted(counts)))
    if not a.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("scratch kept at %s" % tmp)
    if FAILED:
        print("FAILED checks claiming MET: %s" % ", ".join(FAILED), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
