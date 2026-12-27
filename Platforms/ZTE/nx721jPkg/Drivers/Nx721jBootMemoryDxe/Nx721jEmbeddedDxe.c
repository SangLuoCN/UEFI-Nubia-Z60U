/** NX721J Stage 1. Consume the in-place FAT handoff before BDS.
    Inspired by uefi-zorn 34a8766. No FDT, disk scan or vendor protocol
    participates in selecting the payload on this path.
**/
#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Protocol/DiskIo.h>
#include <Protocol/GraphicsOutput.h>
#include <Protocol/SimpleFileSystem.h>
#include "Nx721jMailbox.h"
#include "Nx721jRamdisk.h"

typedef struct {
  UINT64 Magic;
  UINT64 Address;
  UINT64 Size;
  UINT32 Crc;
  UINT32 Inverse;
} NX_MAILBOX_RECORD;

STATIC_ASSERT (sizeof (NX_MAILBOX_RECORD) == 32, "BootShim mailbox ABI");

// Errors remain distinguishable even when the DEBUG stream is not visible.
// Draw below the Stage 1 banner. No physical framebuffer addresses are assumed.
STATIC
VOID
Report (
  IN UINTN Stage,
  IN EFI_STATUS Status
  )
{
  EFI_GRAPHICS_OUTPUT_PROTOCOL *Gop;
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL Colour = { 0x20, 0x20, 0xB0, 0 };
  UINTN Index;

  DEBUG ((DEBUG_ERROR, "NX721JMEM: embedded stage %u (%r)\n", (UINT32)Stage, Status));
  if (EFI_ERROR (gBS->LocateProtocol (&gEfiGraphicsOutputProtocolGuid, NULL, (VOID **)&Gop)) ||
      (Gop == NULL) || (Gop->Mode == NULL) || (Gop->Mode->Info == NULL) ||
      (Gop->Mode->Info->HorizontalResolution < 512) || (Gop->Mode->Info->VerticalResolution < 120)) {
    return;
  }
  if (!EFI_ERROR (Status)) {
    Colour.Red = 0;
    Colour.Green = 0xB0;
    Colour.Blue = 0xB0;
  }
  for (Index = 0; Index < Stage; ++Index) {
    Gop->Blt (Gop, &Colour, EfiBltVideoFill, 0, 0, 8 + Index * 48, 64, 36, 40, 0);
  }
  gBS->Stall (EFI_ERROR (Status) ? 5000000 : 1000000);
}

STATIC
EFI_STATUS
Validate (
  IN CONST NX_MAILBOX_RECORD *Box,
  OUT UINTN *Stage
  )
{
  CONST UINT8 *Sector;
  UINT32 Crc;
  EFI_STATUS Status;

  *Stage = 1;
  if ((Box->Magic != NX_MAGIC) || (Box->Inverse != ~Box->Crc)) {
    return EFI_COMPROMISED_DATA;
  }
  *Stage = 2;
  if ((Box->Address < NX_KERNEL_START + NX_SHIM_BYTES + NX_FD_BYTES) ||
      (Box->Address >= NX_KERNEL_END) || ((Box->Address & 4095) != 0) ||
      (Box->Size < 512) || ((Box->Size & 511) != 0) ||
      (Box->Size > NX_KERNEL_END - Box->Address)) {
    return EFI_BAD_BUFFER_SIZE;
  }

  *Stage = 3;
  Sector = (CONST UINT8 *)(UINTN)Box->Address;
  if ((Sector[510] != 0x55) || (Sector[511] != 0xAA) ||
      (ReadUnaligned16 ((CONST UINT16 *)(Sector + 11)) != NX721J_RAMDISK_BLOCK_SIZE) ||
      (ReadUnaligned32 ((CONST UINT32 *)(Sector + 32)) != Box->Size / 512) ||
      (CompareMem (Sector + 71, "NX721J     ", 11) != 0) ||
      (CompareMem (Sector + 82, "FAT32   ", 8) != 0)) {
    return EFI_VOLUME_CORRUPTED;
  }

  *Stage = 4;
  Status = gBS->CalculateCrc32 ((VOID *)Sector, (UINTN)Box->Size, &Crc);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  return (Box->Crc == Crc) ? EFI_SUCCESS : EFI_CRC_ERROR;
}

STATIC
EFI_STATUS
ConnectAndCheck (
  IN EFI_HANDLE Handle,
  OUT UINTN *Stage
  )
{
  EFI_STATUS Status;
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *Fs;
  EFI_FILE_PROTOCOL *Root;
  EFI_FILE_PROTOCOL *Config;
  VOID *Disk;
  UINT8 Byte;
  UINTN Size = sizeof (Byte);

  *Stage = 6;
  Status = gBS->ConnectController (Handle, NULL, NULL, TRUE);
  DEBUG ((DEBUG_ERROR, "NX721JMEM: ConnectController (%r)\n", Status));
  if (EFI_ERROR (Status)) {
    return Status;
  }
  *Stage = 7;
  Status = gBS->HandleProtocol (Handle, &gEfiDiskIoProtocolGuid, &Disk);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  *Stage = 8;
  Status = gBS->HandleProtocol (Handle, &gEfiSimpleFileSystemProtocolGuid, (VOID **)&Fs);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  Status = Fs->OpenVolume (Fs, &Root);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  *Stage = 9;
  Status = Root->Open (Root, &Config, L"\\EFI\\UniXNU\\unixnu.toml", EFI_FILE_MODE_READ, 0);
  if (!EFI_ERROR (Status)) {
    Status = Config->Read (Config, &Size, &Byte);
    Config->Close (Config);
    if (!EFI_ERROR (Status) && (Size == 0)) {
      Status = EFI_END_OF_FILE;
    }
  }
  Root->Close (Root);
  return Status;
}

EFI_STATUS
EFIAPI
Nx721jEmbeddedDxeEntry (
  IN EFI_HANDLE ImageHandle,
  IN EFI_SYSTEM_TABLE *SystemTable
  )
{
  NX_MAILBOX_RECORD Box;
  EFI_HANDLE Handle;
  EFI_STATUS Status;
  UINTN Stage;

  CopyMem (&Box, (VOID *)(UINTN)NX_MAILBOX, sizeof (Box));
  // Consume the one-shot marker. Never search arbitrary RAM on a mismatch.
  *(volatile UINT64 *)(UINTN)NX_MAILBOX = 0;
  DEBUG ((DEBUG_ERROR, "NX721JMEM: NX72PLD1 addr=0x%lx bytes=0x%lx crc=%08x\n",
          Box.Address, Box.Size, Box.Crc));
  Status = Validate (&Box, &Stage);
  if (EFI_ERROR (Status)) {
    Report (Stage, Status);
    return Status;
  }
  Status = Nx721jInstallDisk (Box.Address, Box.Size, &Handle);
  if (EFI_ERROR (Status)) {
    Report (5, Status);
    return Status;
  }

  Status = ConnectAndCheck (Handle, &Stage);
  Report (EFI_ERROR (Status) ? Stage : 1, Status);
  // Block I/O callbacks now point into this image. Keep it resident even
  // when binding fails. BDS may reconnect the handle later.
  return EFI_SUCCESS;
}
