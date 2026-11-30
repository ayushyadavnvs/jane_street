"""The chip's register map (pbe_v1/README.md and the header of src/tt_um_pbe.sv).

7-bit addresses. A transaction is CS_n low, a command byte {write, address}, then data bytes;
the address increments after each data byte except at the streaming registers (PM_DATA and
the two FIFO data registers). This module is plain constants so that MicroPython can use it
unchanged (host/micropython).
"""

# ---- global registers ----
CTRL = 0x00        # W [0] run E0 [1] run E1 [4] restart E0 [5] restart E1 [6] flush E0 [7] flush E1
STATUS = 0x01      # R per engine e (bits 4e..4e+3): RX empty, RX full, TX empty, TX full
IRQ = 0x02         # R [e] pending; W 1 clears
PIN_OWN = 0x03     # RW bit i = 1: pin i belongs to engine 1
FLAGS = 0x04       # RW the 8 physical flags
PINS = 0x05        # R synchronized pin levels
PM_ADDR = 0x06     # RW pointer [7:1] word[6:0], [0] byte (0 high, 1 low)
PM_DATA = 0x07     # W  one byte, then the pointer advances (streaming)
FLAG_SET = 0x08    # W  1s set flags
FLAG_CLR = 0x09    # W  1s clear flags
RX_COUNT0 = 0x0A   # R  bytes in E0's RX FIFO (0x0B: E1)
TX_COUNT0 = 0x0C   # R  bytes in E0's TX FIFO (0x0D: E1)
TX_FLUSH = 0x0E    # W  [e] empties engine e's TX FIFO
PM_ADDR_H = 0x0F   # RW [0] word[7], [1] engine
HOSTCFG = 0x50     # RW [0] quad host mode (from the next CS_n high)

STREAMING = (PM_DATA, 0x16, 0x26)

# ---- engine e's first page: 0x10 + 0x10 * e + offset ----
E_CLKDIV_L = 0x0
E_CLKDIV_H = 0x1
E_PIN_BASE = 0x2
E_JMP_PIN = 0x3
E_SHIFT = 0x4      # [0] OUT msb first, [1] IN msb first
E_START_PC = 0x5
E_FIFO = 0x6       # W push TX, R pop RX (streaming)
E_LINK = 0x7       # W [0] on, [1] flush the path; R [0] on, [1] empty, [2] RX full, [3] other TX full
E_FLAG_BASE = 0x8
E_CRC_POLY_L = 0x9  # W polynomial; R the CRC's current value
E_CRC_POLY_H = 0xA
E_CRC_CFG = 0xB
E_TIMEOUT_L = 0xC
E_TIMEOUT_H = 0xD
E_LINE_CFG = 0xE   # [5:0] TIMEOUT_PC, [6] no parity, [7] odd parity
E_STATUS = 0xF     # R status bits below; W 1s restart CRC / clear bits

# ---- engine e's second page: 0x30 + 0x10 * e + offset ----
P_LINE = 0x0
P_SYNC = 0x1
P_CRC_GOOD_L = 0x2
P_CRC_GOOD_H = 0x3
P_LINE2 = 0x4
P_CAN_TEC = 0x5
P_CAN_REC = 0x6
P_CAN_STATE = 0x7
P_CRC_POLY_2 = 0x8  # W polynomial bits 23..16; R the CRC's bits 23..16
P_CRC_POLY_3 = 0x9
P_CRC_GOOD_2 = 0xA
P_CRC_GOOD_3 = 0xB
P_CRC_CFG2 = 0xC
P_LINK_FILL = 0xD

# engine STATUS (+F) read bits
ST_PARITY_ERR = 0x01
ST_CRC_OK = 0x02
ST_TIMEOUT = 0x04
ST_RX_OVERFLOW = 0x08
ST_LINE_ERR = 0x10
ST_ARB_LOST = 0x20
ST_BIT_ERR = 0x40
ST_FRAME_SENT = 0x80
# engine STATUS (+F) write bits
STW_CRC_RESTART = 0x01
STW_CLR_TIMEOUT = 0x02
STW_CLR_OVERFLOW = 0x04
STW_CLR_LINE_ERR = 0x08
STW_CLR_ARB = 0x10
STW_CLR_BIT_ERR = 0x20
STW_CLR_FRAME_SENT = 0x40

FIFO_BYTES = 16     # each engine FIFO
PM_WORDS = 256      # each engine's program memory
CLK_HZ = 60000000   # the planned clock (D92)


def eng(e, off):
    """Address of engine e's first-page register."""
    return 0x10 + 0x10 * e + off


def page2(e, off):
    """Address of engine e's second-page register."""
    return 0x30 + 0x10 * e + off


def fifo(e):
    return eng(e, E_FIFO)


# Registers that hold configuration: written values are kept by the library (Pbe.reload) and
# those marked readable read back what was written (Pbe.lost_state). The CRC polynomial
# registers read the CRC's value instead, so they are kept but not compared.
def config_registers():
    """[(address, readable)] for every configuration register."""
    regs = [(PIN_OWN, True)]
    for e in (0, 1):
        for off in (E_CLKDIV_L, E_CLKDIV_H, E_PIN_BASE, E_JMP_PIN, E_SHIFT, E_START_PC,
                    E_FLAG_BASE, E_CRC_CFG, E_TIMEOUT_L, E_TIMEOUT_H, E_LINE_CFG):
            regs.append((eng(e, off), True))
        regs.append((eng(e, E_CRC_POLY_L), False))
        regs.append((eng(e, E_CRC_POLY_H), False))
        for off in (P_LINE, P_SYNC, P_CRC_GOOD_L, P_CRC_GOOD_H, P_LINE2, P_CRC_GOOD_2,
                    P_CRC_GOOD_3, P_CRC_CFG2):
            regs.append((page2(e, off), True))
        regs.append((page2(e, P_CRC_POLY_2), False))
        regs.append((page2(e, P_CRC_POLY_3), False))
    return regs


# Bits each readable configuration register stores (others read 0).
READ_MASK = {}
for _e in (0, 1):
    READ_MASK[eng(_e, E_PIN_BASE)] = 0x07
    READ_MASK[eng(_e, E_JMP_PIN)] = 0x07
    READ_MASK[eng(_e, E_SHIFT)] = 0x03
    READ_MASK[eng(_e, E_FLAG_BASE)] = 0x07
    READ_MASK[page2(_e, P_CRC_CFG2)] = 0x01

# reset values of the readable configuration registers (FLAG_BASE: E0 0, E1 4)
RESET_VALUE = {eng(1, E_FLAG_BASE): 4}
