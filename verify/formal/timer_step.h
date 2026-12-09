// One clock of pbe_line's Manchester receive timer (D101) while the receiver runs (rs == R_RUN,
// LINE mode 3), transcribed from src/pbe_line.sv for BUG-165: mcnt, p_v, p_force, p_tau, m_b,
// m_gear, m_t, hunting and the line level. Everything else of pbe_line is abstracted: SYNC's
// match (m_hit) is a free input while hunting (an over-approximation of the real receiver);
// m_once is computed by the caller from SYNC's repeats and the level before the edge, as the RTL does. Values are
// kept in 64 bits and every result the RTL holds in 24 bits (25 for the threshold sums) is
// checked to fit: `overflow` is set if one would wrap. timer_check.cpp checks this function
// against the RTL clock by clock (timer_cosim.sv).
#pragma once
#include <cstdint>
typedef long long ll;

struct TState { ll c, t, b, mt; int pv, pf, h, g, l; };   // mcnt, p_tau, m_b, m_t; l = a_d ^ minv
struct TIn { int edge, early, once, hit; };

static inline bool fits(ll x, int bits) { return x >= -(1LL << (bits - 1)) && x < (1LL << (bits - 1)); }
static inline ll asr(ll x, int k) { return x >> k; }        // arithmetic (x is in range)
static inline int bitk(ll x, int k) { return (int)((x >> k) & 1); }

// returns false when the carrier is lost (m_lost and no mid-bit transition: rs goes idle)
// m_once: hunting and SYNC never repeats the last bit (rep1/rep0: SYNC has 11 / 00)
static inline int timer_once(const TState& s, int rep1, int rep0) { return s.h && !(s.l ? rep1 : rep0); }

static inline bool timer_step(ll P, const TState& s, const TIn& in, TState& n, bool& overflow) {
  const ll m8p = 8 * P, m16p = 16 * P, mend = 16 * P + 8, m5n = 5 * P - 3, mth = m16p + 4 * P + 4;
  bool ov = false;
  auto chk = [&](ll x, int bits) { if (!fits(x, bits)) ov = true; return x; };
  ll d0 = chk(s.t + s.c - s.mt, 25), d4 = chk(d0 - 4, 25);
  bool res = s.pv && (s.pf || (in.early ? d4 >= 0 : d0 >= 0));
  bool junk = res && !s.pf && s.t < m5n, fire = res && !junk;
  bool bmid = !res && in.edge && s.pv, amid = !res && in.edge && !s.pv && in.once;
  bool mid = fire || bmid || amid, lost = !s.pv && s.c >= mend;
  ll ep = chk(s.t - m8p, 24), e0 = chk(s.c - m8p, 24);
  ll np = chk(e0 - asr(ep, 3) - bitk(ep, 2), 24);
  ll n0 = chk(e0 - asr(e0, 3) - bitk(e0, 2), 24), n4 = chk(e0 - asr(e0, 3), 24);
  ll nxt = fire ? np : (in.early ? n4 : n0);
  ll t4 = chk(s.c - 4, 24), q0 = chk(np - 8, 24), q4 = chk(np - 12, 24);
  n = s;
  n.mt = chk(s.h ? mth : m8p + s.b, 24);
  if (mid) n.c = nxt; else if (!lost) n.c = chk(s.c + 8, 24);
  if (fire) { n.pv = in.edge; n.t = in.early ? q4 : q0; n.pf = in.once; }
  else if (junk) { n.pv = in.edge; n.t = in.early ? t4 : s.c; n.pf = 0; }
  else if (bmid) n.pv = 0;
  else if (in.edge && !amid) { n.pv = 1; n.t = in.early ? t4 : s.c; n.pf = 0; }
  if (bmid) {
    ll bd0 = chk(s.c - s.b, 24), bd4 = chk(bd0 - 4, 24);
    int k = s.g + 1;
    ll b0 = chk(s.b + asr(bd0, k) + bitk(bd0, k - 1), 24), b4 = chk(s.b + asr(bd4, k) + bitk(bd4, k - 1), 24);
    n.b = in.early ? b4 : b0;
    if (s.g != 3) n.g = s.g + 1;
  }
  if (mid && s.h && in.hit) n.h = 0;
  if (in.edge) n.l = !s.l;
  overflow = ov;
  return !(lost && !mid);
}
