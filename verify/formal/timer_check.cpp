// BUG-165: check timer_step.h against the RTL, clock by clock, on timer_cosim.sv's trace: from
// every RTL state with the receiver running, the model's next state must equal the RTL's
// (and the model's m_once the RTL's; a carrier loss must send the RTL to idle).
#include "timer_step.h"
#include <cstdio>
#include <cstdlib>
#include <vector>
int main(int argc, char** argv) {
  FILE* f = fopen(argv[1], "r"); if (!f) return 2;
  ll P; int sync;
  if (fscanf(f, " P %lld SYNC %d", &P, &sync) != 2) return 2;
  int rep1 = 0, rep0 = 0;
  for (int i = 0; i < 7; i++) { int a = sync >> (i + 1) & 1, b = sync >> i & 1; if (a && b) rep1 = 1; if (!a && !b) rep0 = 1; }
  struct Row { int run; TState s; TIn in; int once; };
  std::vector<Row> rows; Row r;
  while (fscanf(f, "%d %lld %lld %lld %lld %d %d %d %d %d %d %d %d %d", &r.run, &r.s.c, &r.s.t, &r.s.b, &r.s.mt,
                &r.s.pv, &r.s.pf, &r.s.g, &r.s.h, &r.s.l, &r.in.edge, &r.in.early, &r.once, &r.in.hit) == 14) rows.push_back(r);
  long checked = 0, bad = 0, lost = 0, fires = 0;
  for (size_t k = 0; k + 1 < rows.size(); k++) {
    const Row& a = rows[k]; const Row& b = rows[k + 1];
    if (!a.run) continue;
    TIn in = a.in;
    int once = timer_once(a.s, rep1, rep0);
    if (once != a.once) { if (bad++ < 10) printf("clock %zu: m_once model %d RTL %d\n", k, once, a.once); }
    in.once = once;
    TState n; bool ov;
    bool alive = timer_step(P, a.s, in, n, ov);
    checked++;
    if (ov && bad++ < 10) printf("clock %zu: overflow in the model\n", k);
    if (!alive) { lost++; if (b.run && bad++ < 10) printf("clock %zu: model lost the carrier, RTL still runs\n", k); continue; }
    if (a.s.pv && !n.pv) fires++;
    const TState& x = b.s;
    if (!b.run || n.c != x.c || n.t != x.t || n.b != x.b || n.mt != x.mt || n.pv != x.pv || n.pf != x.pf || n.g != x.g || n.h != x.h || n.l != x.l) {
      if (bad++ < 10) printf("clock %zu: model c=%lld t=%lld b=%lld mt=%lld pv=%d pf=%d g=%d h=%d l=%d, RTL run=%d c=%lld t=%lld b=%lld mt=%lld pv=%d pf=%d g=%d h=%d l=%d\n",
        k, n.c, n.t, n.b, n.mt, n.pv, n.pf, n.g, n.h, n.l, b.run, x.c, x.t, x.b, x.mt, x.pv, x.pf, x.g, x.h, x.l);
    }
  }
  printf("P=%lld SYNC=%02x: %ld running clocks checked (%ld carrier losses, %ld pending-edge decisions), %ld mismatches\n",
         P, sync, checked, lost, fires, bad);
  return bad || checked == 0 ? 1 : 0;
}
