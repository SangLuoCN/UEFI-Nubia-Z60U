// Shared by the ARM64 shim and the Stage 1 embedded driver only.
// Info_Blk is not available to this protocol in the stock vendor build.
#ifndef NX721J_MAILBOX_H
#define NX721J_MAILBOX_H
#define NX_MAILBOX         0xA7601000
#define NX_MAGIC           0x31444C503237584E  // "NX72PLD1" little endian
#define NX_KERNEL_START    0xA8000000
#define NX_KERNEL_END      0xB8000000
#define NX_SHIM_BYTES      0x1000
#define NX_FD_BYTES        0x300000
#define NX_FD_BASE         0xA7100000
#endif
