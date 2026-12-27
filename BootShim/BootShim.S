// NX721J embedded handoff adapted from kerrinz/uefi-zorn, 34a8766.
// Copyright (c) 2026 zorn port contributors. All rights reserved.
// SPDX-License-Identifier: BSD-2-Clause-Patent (see LICENSE.zorn for the port)
#ifdef NX721J_EMBEDDED
#include "../Platforms/ZTE/nx721jPkg/Drivers/Nx721jBootMemoryDxe/Nx721jMailbox.h"
#if REQUIRES_KERNEL_HEADER != 1 || FD_SIZE != NX_FD_BYTES || FD_BASE != NX_FD_BASE
#error "Unexpected NX721J boot layout"
#endif
#if !defined(PAYLOAD_CRC32) || PAYLOAD_SIZE < 512 || (PAYLOAD_SIZE % 512) || PAYLOAD_SIZE > (NX_KERNEL_END - NX_KERNEL_START - NX_SHIM_BYTES - NX_FD_BYTES)
#error "Invalid NX721J FAT extent or missing checksum"
#endif
#else
#define PAYLOAD_SIZE 0
#endif
_Head:
  adr   x1, _Payload    /* Set _Entry address */
  b     _Start          /* Jump to the real code */

#if REQUIRES_KERNEL_HEADER == 1
_StackBase:
  .quad FD_BASE         /* Text Offset */

_StackSize:
  .quad FD_SIZE + PAYLOAD_SIZE + (_Payload - _Head) /* Complete shim and payload */
  .quad 0               /* Flags */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .quad 0               /* Reserved */
  .ascii "ARM\x64"      /* ARM64 Magic */
  .long 0               /* Reserved */
#endif

_Start:
#ifdef NX721J_EMBEDDED
  // x0 is the original ABL FDT. Only publish data if the whole decompressed
  // image is inside Kernel, disjoint from both the FD destination and mailbox.
  ldr   x7, =NX_MAILBOX
  str   xzr, [x7]
  adr   x8, _Head
  ldr   x9, =NX_KERNEL_START
  cmp   x8, x9
  b.lo  _Invalid
  tst   x8, #4095
  b.ne  _Invalid
  ldr   x9, =(NX_KERNEL_END - NX_SHIM_BYTES - FD_SIZE - PAYLOAD_SIZE)
  cmp   x8, x9
  b.hi  _Invalid
#endif
  mov   x4, x1
  ldr   x5, =FD_BASE
  cmp   x4, x5
  beq   _Entry
  ldr   x6,  =FD_SIZE

_CopyLoop:
  ldp   x2, x3, [x4], #16
  stp   x2, x3, [x5], #16
  subs  x6, x6, #16
  b.ne  _CopyLoop
#ifdef NX721J_EMBEDDED
  // The FAT stays after the original FD. Commit the magic last.
  str   x4, [x7, #8]
  adr   x8, _Volume
  ldp   x9, x10, [x8]
  stp   x9, x10, [x7, #16]
  dsb   sy
  ldr   x8, =NX_MAGIC
  str   x8, [x7]
  dc    cvac, x7
  add   x8, x7, #16
  dc    cvac, x8
#endif
  ldr   x5, =FD_BASE

_Entry:
  /* Publish the copied instructions before executing them. */
  dsb   sy
  mrs   x9, ctr_el0
  ubfx  x9, x9, #16, #4
  mov   x10, #4
  lsl   x9, x10, x9
  sub   x10, x9, #1
  bic   x8, x5, x10
  ldr   x7, =FD_SIZE
  add   x7, x5, x7

_CleanLoop:
  dc    cvac, x8
  add   x8, x8, x9
  cmp   x8, x7
  b.lo  _CleanLoop
  dsb   sy
  ic    iallu
  dsb   sy
  isb
  br    x5

#ifdef NX721J_EMBEDDED
_Invalid:
  // Discard stale metadata. Do not jump to an unverified copy of the FD.
  dc    cvac, x7
  dsb   sy
#endif
_Dead:
  b     _Dead

.text
.ltorg
#ifdef NX721J_EMBEDDED
// A fixed trailer lets the host check exactly what the instructions read.
.org NX_SHIM_BYTES - 24
.ascii "NX72SHM1"
_Volume:
  .quad PAYLOAD_SIZE
  .long PAYLOAD_CRC32
  .long (PAYLOAD_CRC32 ^ 0xffffffff)
#else
.align 4
#endif

_Payload:
