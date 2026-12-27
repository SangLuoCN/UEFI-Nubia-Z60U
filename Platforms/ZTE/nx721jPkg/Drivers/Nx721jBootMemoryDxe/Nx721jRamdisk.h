#ifndef NX721J_RAMDISK_H
#define NX721J_RAMDISK_H
#define NX721J_RAMDISK_BLOCK_SIZE  512
EFI_STATUS
Nx721jInstallDisk (
  IN UINT64 Start,
  IN UINT64 PayloadBytes,
  OUT EFI_HANDLE *Disk
  );
#endif
