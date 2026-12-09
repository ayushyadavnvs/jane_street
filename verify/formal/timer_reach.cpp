// BUG-165: every reachable state of the Manchester receive timer (timer_step.h) for one constant
// CLKDIV = P (period_m1), by breadth-first enumeration from the frame-start states. Prints the
// exact ranges of mcnt, p_tau, m_b and m_t and fails (exit 1) if any value the RTL holds in 24
// bits (25 for the threshold sums) would wrap in any reachable state and input.
// Usage: timer_reach P [S]. S = 0: SYNC = 0 (no hunting). S = 1..4: SYNC != 0, with SYNC's
// repeats (rep1, rep0) = (0,0) 0x55/0xAA, (1,0) e.g. 0xD5, (0,1), (1,1); SYNC's match is free
// (any mid-bit transition may end the hunt: an over-approximation).
#include "timer_step.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <algorithm>

// open-addressing set of 64-bit keys (0 is reserved: keys always have bit 63 set)
struct Set {
  std::vector<uint64_t> v; size_t n = 0, mask;
  Set() { v.assign(1 << 22, 0); mask = v.size() - 1; }
  static uint64_t h(uint64_t x) { x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL; return x ^ (x >> 33); }
  bool insert(uint64_t k) {
    if (2 * (n + 1) > v.size()) grow();
    for (size_t i = h(k) & mask;; i = (i + 1) & mask) {
      if (v[i] == k) return false;
      if (!v[i]) { v[i] = k; n++; return true; }
    }
  }
  void grow() {
    std::vector<uint64_t> o; o.swap(v); v.assign(o.size() * 2, 0); mask = v.size() - 1; n = 0;
    for (uint64_t k : o) if (k) insert(k);
  }
};
const ll OFF = 1 << 13;   // values are stored as 14-bit offsets: P up to about 100
static uint64_t pack(const TState& s) {
  return (1ULL << 63) | (uint64_t)(s.c + OFF) | (uint64_t)(s.t + OFF) << 14 | (uint64_t)(s.b + OFF) << 28
         | (uint64_t)(s.mt + OFF) << 42 | (uint64_t)s.pv << 56 | (uint64_t)s.pf << 57 | (uint64_t)s.h << 58 | (uint64_t)s.g << 59 | (uint64_t)s.l << 61;
}
static TState unpack(uint64_t k) {
  TState s;
  s.c = (ll)(k & 0x3fff) - OFF; s.t = (ll)(k >> 14 & 0x3fff) - OFF; s.b = (ll)(k >> 28 & 0x3fff) - OFF;
  s.mt = (ll)(k >> 42 & 0x3fff) - OFF; s.pv = k >> 56 & 1; s.pf = k >> 57 & 1; s.h = k >> 58 & 1; s.g = k >> 59 & 3; s.l = k >> 61 & 1;
  return s;
}

int main(int argc, char** argv) {
  if (argc < 2) { fprintf(stderr, "usage: timer_reach P [hunting]\n"); return 2; }
  ll P = atoll(argv[1]); int cls = argc > 2 ? atoi(argv[2]) : 0, hunt = cls != 0;
  int rep1 = cls == 2 || cls == 4, rep0 = cls == 3 || cls == 4;
  if (P < 3 || 64 * P + 64 >= OFF) { fprintf(stderr, "P out of range\n"); return 2; }
  Set seen; std::vector<uint64_t> todo;
  auto add = [&](const TState& s) {
    if (llabs(s.c) >= OFF || llabs(s.t) >= OFF || llabs(s.b) >= OFF || llabs(s.mt) >= OFF) {
      fprintf(stderr, "a value left the enumerator's range: widen OFF\n"); exit(3); }
    uint64_t k = pack(s); if (seen.insert(k)) todo.push_back(k); };
  // frame start (rs IDLE -> RUN at an edge): mcnt 0 or 4 (early), m_b = 8P, gear 0, no pending
  // edge; m_t is whatever the last clock computed, which matters only once p_v is set (by then
  // it is recomputed), so any value will do: the three it can have after reset or an idle clock
  for (int l = 0; l < 2; l++) for (int e = 0; e < 2; e++)
    for (ll mt : {16 * P, 20 * P + 4, 8 * P}) add(TState{e ? 4 : 0, 0, 8 * P, mt, 0, 0, hunt, 0, l});
  ll lo[4] = {1LL << 40, 1LL << 40, 1LL << 40, 1LL << 40}, hi[4] = {-(1LL << 40), -(1LL << 40), -(1LL << 40), -(1LL << 40)};
  size_t transitions = 0, overflows = 0;
  while (!todo.empty()) {
    TState s = unpack(todo.back()); todo.pop_back();
    ll x[4] = {s.c, s.t, s.b, s.mt};
    for (int i = 0; i < 4; i++) { lo[i] = std::min(lo[i], x[i]); hi[i] = std::max(hi[i], x[i]); }
    for (int edge = 0; edge < 2; edge++) for (int early = 0; early <= edge; early++)
      for (int hit = 0; hit <= s.h; hit++) {
        TState n; bool ov;
        bool alive = timer_step(P, s, TIn{edge, early, timer_once(s, rep1, rep0), hit}, n, ov);
        transitions++;
        if (ov) overflows++;
        if (alive) add(n);
      }
  }
  const char* nm[4] = {"mcnt", "p_tau", "m_b", "m_t"};
  printf("P=%lld sync_class=%d states=%zu transitions=%zu overflows=%zu\n", P, cls, seen.n, transitions, overflows);
  for (int i = 0; i < 4; i++) printf("  %-5s [%lld, %lld] = [%.2f P, %.2f P]\n", nm[i], lo[i], hi[i], lo[i] / (double)P, hi[i] / (double)P);
  return overflows ? 1 : 0;
}
