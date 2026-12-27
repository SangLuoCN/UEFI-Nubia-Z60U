// Read-only, memory-backed 512-byte Block I/O shared by both NX721J paths.
#include <Uefi.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Protocol/BlockIo.h>
#include <Protocol/DevicePath.h>
#include "Nx721jRamdisk.h"

#pragma pack(1)
typedef struct {
  VENDOR_DEVICE_PATH          Vendor;
  EFI_DEVICE_PATH_PROTOCOL    End;
} NX721J_RAMDISK_DEVICE_PATH;
#pragma pack()

STATIC NX721J_RAMDISK_DEVICE_PATH  mRamdiskDevicePath = {
  {
    {
      HARDWARE_DEVICE_PATH,
      HW_VENDOR_DP,
      { (UINT8)sizeof (VENDOR_DEVICE_PATH), (UINT8)(sizeof (VENDOR_DEVICE_PATH) >> 8) }
    },
    { 0x4d8e3d71, 0x7e4e, 0x4b19, { 0x9d, 0x8e, 0x61, 0xa2, 0x73, 0x18, 0x42, 0x0c } }
  },
  { END_DEVICE_PATH_TYPE, END_ENTIRE_DEVICE_PATH_SUBTYPE, { sizeof (EFI_DEVICE_PATH_PROTOCOL), 0 } }
};

STATIC UINT8                    *mRamdiskBase;
STATIC EFI_BLOCK_IO_MEDIA       mMedia;

STATIC
EFI_STATUS
EFIAPI
RamdiskReset (
  IN EFI_BLOCK_IO_PROTOCOL  *This,
  IN BOOLEAN                ExtendedVerification
  )
{
  (VOID)This;
  (VOID)ExtendedVerification;
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
RamdiskRead (
  IN  EFI_BLOCK_IO_PROTOCOL  *This,
  IN  UINT32                 MediaId,
  IN  EFI_LBA                Lba,
  IN  UINTN                  BufferSize,
  OUT VOID                   *Buffer
  )
{
  (VOID)This;
  if ((Buffer == NULL) || (MediaId != mMedia.MediaId)) {
    return EFI_INVALID_PARAMETER;
  }

  if ((BufferSize % NX721J_RAMDISK_BLOCK_SIZE) != 0) {
    return EFI_BAD_BUFFER_SIZE;
  }

  if ((Lba > mMedia.LastBlock) ||
      ((BufferSize / NX721J_RAMDISK_BLOCK_SIZE) > (mMedia.LastBlock + 1 - Lba)))
  {
    return EFI_INVALID_PARAMETER;
  }

  CopyMem (Buffer, mRamdiskBase + Lba * NX721J_RAMDISK_BLOCK_SIZE, BufferSize);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
RamdiskWrite (
  IN EFI_BLOCK_IO_PROTOCOL  *This,
  IN UINT32                 MediaId,
  IN EFI_LBA                Lba,
  IN UINTN                  BufferSize,
  IN VOID                   *Buffer
  )
{
  (VOID)This;
  (VOID)MediaId;
  (VOID)Lba;
  (VOID)BufferSize;
  (VOID)Buffer;
  return EFI_WRITE_PROTECTED;
}

STATIC
EFI_STATUS
EFIAPI
RamdiskFlush (
  IN EFI_BLOCK_IO_PROTOCOL  *This
  )
{
  (VOID)This;
  return EFI_SUCCESS;
}

STATIC EFI_BLOCK_IO_PROTOCOL  mBlockIo = {
  EFI_BLOCK_IO_PROTOCOL_REVISION,
  &mMedia,
  RamdiskReset,
  RamdiskRead,
  RamdiskWrite,
  RamdiskFlush
};

EFI_STATUS
Nx721jInstallDisk (
  IN UINT64 Start,
  IN UINT64 PayloadBytes,
  OUT EFI_HANDLE *Disk
  )
{
  EFI_STATUS  Status;
  EFI_HANDLE  Handle;

  if ((Start > MAX_UINT64 - PayloadBytes) ||
      (PayloadBytes == 0) || ((PayloadBytes % NX721J_RAMDISK_BLOCK_SIZE) != 0)) {
    return EFI_COMPROMISED_DATA;
  }

  mRamdiskBase            = (UINT8 *)(UINTN)Start;
  mMedia.MediaId          = 1;
  mMedia.RemovableMedia   = FALSE;
  mMedia.MediaPresent     = TRUE;
  mMedia.LogicalPartition = FALSE;
  mMedia.ReadOnly         = TRUE;
  mMedia.WriteCaching     = FALSE;
  mMedia.BlockSize        = NX721J_RAMDISK_BLOCK_SIZE;
  mMedia.IoAlign          = 1;
  mMedia.LastBlock        = PayloadBytes / NX721J_RAMDISK_BLOCK_SIZE - 1;

  Handle = NULL;
  Status = gBS->InstallMultipleProtocolInterfaces (
                  &Handle,
                  &gEfiDevicePathProtocolGuid,
                  &mRamdiskDevicePath,
                  &gEfiBlockIoProtocolGuid,
                  &mBlockIo,
                  NULL
                  );
  DEBUG ((
    DEBUG_ERROR,
    "NX721JMEM: payload at 0x%lx size 0x%lx, Block I/O (%r)\n",
    Start,
    PayloadBytes,
    Status
    ));
  *Disk = Handle;

  return Status;
}
