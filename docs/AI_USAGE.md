# How AI tools were used

> **DRAFT for the owner's review. Not linked from README.md and not yet public.** Statements
> marked **[owner to confirm]** come from memory of earlier write-ups or from the shape of the
> git history, not from a record in the repository.

The competition asks entrants to describe how AI tools were used. This page says who decided
what, what AI wrote, how its output was checked, and where it went wrong. Every claim points to
a commit, a design decision (D*n*), a bug (BUG-*n*) or a file.

## 1. In one paragraph

The owner, Ayush Yadav, set the goals, chose between alternatives at the decision points, ran
the physical-design flow and the FPGA builds, and decided what was merged. Most of the RTL,
the protocol programs, the testbenches, the assembler, the host software and the documentation
were drafted by AI coding agents (Anthropic's Claude, through Claude Code sessions), working on
branches, one task per session. A second, independent AI agent wrote the verification layers
from the written specification without reading the RTL's internal state. AI output was trusted
only as far as tests showed it: every change had to pass `make test` before a push, and every
bug, including the AI's own mistakes, was logged with the code before and after and the test
that catches it. The 198 entries of `docs/BUG_LOG.md` are the record of what went wrong.

## 2. Who did what

| | Human (owner) | AI |
|---|---|---|
| Goals and scope | The competition entry, the protocols to target, the stretch goals (USB, Ethernet), the FIFO link and bridge, the FPGA prototype | Proposed options and their costs in the decision records |
| Architecture decisions | Chose among the alternatives the records list. Recorded examples: SystemVerilog (D1); the program-memory size and relative jumps (D4, "decided with you"); retiring the USB-specific v2 to keep the engine general (D28); the SRAM program memory and the 8×4 tile (D82, "decided by the owner"); the quad host port over large frame buffers (D89); sampling on both clock edges for Manchester clock recovery, the owner's suggestion (D90); 60 MHz (D92); no hardware changes before the FPGA work (D116); no CAN-to-CAN gateway (`docs/STATUS.md`) | Wrote each decision with its alternatives and reasons; implemented the chosen one |
| RTL, programs, assembler, testbenches, models | Reviewed and merged | Drafted (Claude Code sessions) |
| Independent verification | Started it and merged it | A separate agent: golden model, differential tests, sigrok and third-party bus models, formal, vectors, coverage, stress, mutation (D51, D63, D64, D95-D100) |
| Physical design | Configured the SRAM flow from Tiny Tapeout's example (D82, `docs/SRAM_8x4_FLOW_STEPS.md`); started every `gds` and `gl_regression` run (only the owner starts them) | Wrote the flow guide; read the reports and recorded the numbers |
| FPGA | Runs Vivado on their own PC; will do the board bring-up | Wrote the RTL wrapper, scripts, host library and tests (D117-D129); fixed the build scripts from the owner's error logs (BUG-197, BUG-198) |
| Commits | Authored and pushed the work | — |

## 3. How the work was organised

- **One task, one session, one branch.** Each piece of work (a protocol, a feature, a
  verification round) ran as a Claude Code session on its own branch. An orchestrating session
  reviewed the result (structure, numbering of decisions and bugs, authorship, `make test`,
  lint, CI, area and timing) and asked the owner before anything was merged into `main`
  (`docs/STATUS.md`, "How work is done here"). Deeper verification was handed to a separate
  verifier through a `*_VERIFICATION_TODO.md` file (`docs/ETHERNET_VERIFICATION_TODO.md`,
  `docs/BRIDGE_VERIFICATION_TODO.md`).
- **Parallel sessions** worked from the same base on separate branches and were merged by the
  owner, with the conflicts (usually in the decision and bug logs) resolved in the merge commits
  (for example `8e4aebf`, `ea28f91`).
- **Status hand-off.** `docs/STATUS.md` is the starting point for any person or session picking
  up the work: what `main` contains, open branches, open issues, the plan.

## 4. The rules that kept AI output honest

`CLAUDE.md` is checked into the repository and every session reads it:

1. **Every design decision** goes in `docs/DESIGN_DECISIONS.md` with its alternatives and why.
   When a new protocol forces a change, the old decision is marked **Changed** and says which
   protocol caused it, so the reasoning behind both versions stays (129 decisions; the table
   "Changes forced by new protocols" has one row per forced change).
2. **Every bug** goes in `docs/BUG_LOG.md`, with the code before, the code after, and the test
   that fails before the fix and passes after. Entries are never deleted.
3. **`make test` must pass before a push and must exit non-zero on any failure.** This rule
   exists because of BUG-007: the first AI review found that a failing simulation printed FAIL
   and exited 0, so "all tests pass" had meant nothing.
4. **Keep the engine general** (D28): new hardware must be useful to more than one protocol.
   This is a design rule, but it also guards against a typical AI failure: solving the problem
   in front of it with a special case.
5. **Authorship:** commits are authored as the owner with no AI attribution lines (added in
   `797314f`, 4 November 2026).

## 5. How AI output was checked

The checks were designed so that the agent that wrote the code was not the only judge of it.

- **Tests against independent models, through the pins.** Every protocol is tested against a
  model of the device on the other side, written from the standard, not from the program
  (`pbe_v1/test`, D21).
- **A second, independent AI agent as verifier.** It built a Python model of the chip from the
  documented contract (the RTL's header comments, the README, the decision records), never
  reading the RTL's internal state to make predictions, and compared it with the RTL every
  clock on random programs (D51; `verify/golden-model/model/ENGINE_FINDINGS.md`). An oracle
  written by the same agent from the same reading would share its mistakes. Its commits have a
  separate author identity (`ayushyadavnvs`, for example `07f824d`, `42896c5`). It was a model
  from a different vendor **[owner to confirm; the repository does not record which]**.
- **Third-party tools as referees.** sigrok's stock protocol decoders, third-party cocotb bus
  models, the RevEng CRC catalogue, LUNA and usb-protocol USB packets, PyModbus, Scapy Ethernet
  frames. When the third-party tool was wrong it was recorded as a tool bug, not "fixed" in the
  design (BUG-050, BUG-051, BUG-053, BUG-099).
- **Mutation testing.** A feature counts as tested only when breaking it makes a test fail
  (D21). Both early mutation checks found tests that passed with the feature removed (BUG-004,
  BUG-026); later rounds caught 24/24 core faults and 14/14 Ethernet faults (`verify/`).
- **Formal, coverage, two simulators, gate level.** Described in `docs/WRITEUP.md` §8.
- **A blind benchmark** for the generality claim: the protocol list was committed before any
  attempt (`856050e`), so the AI could not choose protocols that happened to work
  (`docs/GENERALITY.md`). The implementer was Claude; its results, limits and failures are
  recorded as they came.
- **The owner's review** of each branch before merging, and the owner's own runs of the layout
  flow and Vivado, whose logs fed back into fixes.

## 6. What went wrong, and how it was caught

These are the AI's own mistakes, from the bug log and the decision records.

| What | How it was caught | Record |
|---|---|---|
| A failing simulation exited 0, so `make test` "passed" | The first AI review of the design | BUG-007 |
| An output filter hid a failed compile, and later a warning that caused a false failure | Bring-up; a lint step now fails `make test` on that warning | BUG-005, BUG-023 |
| The I2C clock-stretching test passed with stretching support removed | Mutation check | BUG-004 |
| The I2C controller fed ACK bits into the SMBus PEC | The PEC test, written before the code | BUG-022 |
| Five protocol bugs that every existing test passed (1-Wire strong pull-up with a full FIFO, Modbus frame gaps, a USB packet with a wrong stuff bit ACKed, a lost USB ACK never resent, bus reset not handled) | An external review; each fixed with a test that failed on the old code | BUG-038-042, D47-D49 |
| The first draft of the 48 MHz timing fix added a bubble after every instruction | A timing review of the draft, then the SPI peripheral failing on it | BUG-043 |
| Yosys merged the deliberately duplicated PC registers | A small synthesis test: 7 flip-flops instead of 28 | BUG-044 |
| Timing and area estimates were optimistic: logic-only timing claimed a large margin that wires removed (0.586 ns of slack in the first routed run); area estimates came in about 40 % low twice | The first routed run | D45, D50 |
| The AI's Manchester clock recovery passed its own jitter tests but failed the independent verifier's wire stress at the 802.3 limit (6 of 12 cases) | Independent stress (round 3) | BUG-151, D101 |
| The redesign's first version used a logical shift where an arithmetic one was meant, and doubled a logic path | Found before commit | BUG-161, BUG-162 |
| A testbench race hid a real reset bug in both line coders | Running the benches under a second simulator | BUG-102, BUG-104 |
| A missed lint broke CI after a push | CI; the lint commands were added to the pre-push routine | BUG-114 |
| Wrong guesses about Xilinx tools (a typed clock frequency, an MMCM output 199 ppm off) | The owner's Vivado runs | BUG-197, BUG-198 |
| Documents went stale as the design moved (for example the PIO/PRU comparison described the 48 MHz, 6×4-tile design until 7 December) | Review when writing the submission documents; then updated | `docs/PIO_PRU_COMPARISON.md` |

The independent verifier made mistakes too, in its own oracle (BUG-047, BUG-155); its runs
found them and they were recorded as model errors, not design bugs.

**A process slip:** five commits after the authorship rule of 4 November (`856050e`,
`0e3c032`, `6053e46`, `00b63e9`, `17d2ad7`) are authored as "Claude", against rule 5. They
were left as they are **[owner to decide whether to mention this]**.

## 7. What AI was good and bad at here

- **Good:** volume with traceability. Writing a program, its testbench, a device model from a
  standard, and a decision record with alternatives, in one session; and the blind benchmark's
  programs took 2 to 26 minutes each (`docs/GENERALITY.md`).
- **Good:** keeping the records. 129 decisions and 198 bugs are a level of documentation one
  person would not have kept by hand.
- **Bad:** estimates without measurement (timing, area), and confidence in tests it wrote
  itself. Both were answered by measurement: routed reports, mutation testing, an independent
  verifier and third-party referees.
- **Bad:** tool details it could not run (Vivado, the Tiny Tapeout flow's own simulator,
  BUG-037). Only real runs found those.
- **The human's part that AI could not replace:** choosing what mattered (generality over a
  quick USB), deciding when to stop adding hardware (D116), running the slow and costly flows,
  and owning the merge.
