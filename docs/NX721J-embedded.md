# NX721J 内嵌 FAT 引导与验证

当前目标是让 Z60 Ultra 在已能点亮 GOP 的 Stage 1 中找到 UniXNU 菜单。新模式名为 `NX721J_EMBEDDED`。它独立于历史 v4 Android ramdisk 和厂商 UFS 测试路径，默认关闭。已有固件和脚本仍可用于对照。

## 1. 先看哪一项结果

第一轮使用 64 MiB 的菜单测试盘。它只含配置文件，菜单标题和唯一条目均包含 **NX721J FAT OK**。15 秒倒计时结束后请求退出到固件，后续行为由 BDS 决定。没有内核、Apple 镜像或数据卷，无法进入 iOS。仅看到 UniXNU 的默认菜单、`no boot entry found`、绿色条或主机提示 Booting OKAY 均未达到目标。

| 屏幕或串口 | 含义与排查方向 |
|---|---|
| 未出现原 Stage 1 绿色横条 | 检查 ABL 是否接受 v4 外壳，核实 DTB、实际解压起点和完整长度、SEC、GOP。若解压起点不在允许区间或不满足 4 KiB 对齐，shim 会清除旧标记并停下，可能需要长按电源恢复 |
| 绿色横条后无新标记 | 核对固件 SHA、驱动调度、GOP 和串口。DEBUG 日志前缀为 NX721JMEM |
| 1 个红块 | 邮箱魔数或 CRC 反码不匹配。检查 shim 和 FD 是否配套，Info_Blk 是否被覆盖 |
| 2 个红块 | 地址、长度或对齐错误。核对 ABL 解压位置，禁止直接放宽到其他物理地址 |
| 3 个红块 | FAT32 引导扇区、512 字节扇区、NX721J 卷标或容量错误 |
| 4 个红块 | 全卷 CRC32 计算失败或内容变化，检查解压是否截断、被 DTB 或其他内存覆盖 |
| 5 个红块 | 安装只读 Block I/O 失败 |
| 6 个红块 | ConnectController 失败 |
| 7 个红块 | 本盘句柄上没有 Disk I/O |
| 8 个红块 | 本盘没有 SimpleFileSystem，或 OpenVolume 失败 |
| 9 个红块 | 无法打开或读取非空的 `\EFI\UniXNU\unixnu.toml` |
| 1 个青色块 | DXE 成功从该盘读取配置首字节。接下来检查 UniXNUDxe 注册、BootOrder 和 TOML 解析 |
| 出现 NX721J FAT OK | UniXNU 自己已经找到并解析该卷的配置。再用 192 MiB 的同内容菜单盘检查容量边界，最后换实际被动探针 |

原绿色条约停 5 秒，新的红色标记约停 5 秒，青色标记约停 1 秒。若 GOP 不可用则只能查看 DEBUG 输出。安装协议后驱动必须保持驻留，所以即便后续连接失败也会保留回调，不能用驱动返回成功判断文件系统状态。BDS 仍可能稍后重连。

## 2. 与 K80 的对应关系

参考 [uefi-zorn 34a8766](https://github.com/kerrinz/uefi-zorn/tree/34a876667c8a895c2048f4dd93ef423dc65804e2) 的 BootShim、ZornBootMemoryDxe、scripts/package-zorn-boot.py，以及 [UniXNU-zorn 9af2e99](https://github.com/kerrinz/UniXNU-zorn/tree/9af2e990cc9d0ec9431754dab7525dae3663972c) 的板级加载方式。引导交接以固件仓库的实际打包代码为准。移植保留 K80 在 FD 后原地放 FAT 的做法，按 NX721J 使用单独的邮箱版本、动态 CRC 和驱动 GUID。原作者声明见 [LICENSE.zorn](../BootShim/LICENSE.zorn)。

旧的 [Android ramdisk 打包器](../scripts/package-nx721j-payload-v4.py)把 FAT 放进单独的 ramdisk 字段。旧版 NX721J 固件中，默认 Stage 1 和 UFS 试验的 FDF 都未收录厂商模式下才有的 Nx721jBootMemoryDxe。即便驱动在场，原实现还要求有效的 x0/HOB、命中预留区和特定 192 MiB 镜像的固定 CRC。这些都可能造成菜单为空。没有上次故障镜像，无法认定具体命中了哪一项。

新路径只使用 Stage 1 的 SimpleFb、RAM 变量和通用磁盘栈。没有移植 K80 的 UFS、触控供电、BCB、看门狗、分区编号、其他机型的二进制或扫描所有 DRAM 的逻辑。原来厂商链的 PlatformPei 会把 Info_Blk 暴露给 XBL HOB，新路径在 PcdBuildXblHobs 关闭时运行。不要将新 shim 与旧 FD 或厂商模式混用。

```text
Android v4 (4096 字节页，1584 字节头，ramdisk_size=0，signature_size=0)
  kernel = gzip(4096 字节 BootShim + 3 MiB FD + NX721J FAT32) [+ 显式指定的本机 DTB]
  ABL → BootShim → 搬运 FD，原地保留 FAT，发布邮箱 → SEC/PEI → DXE
  → Nx721jEmbeddedDxe → 只读 Block I/O → DiskIo → Fat → SimpleFileSystem
  → UniXNU 配置 → 菜单退出 / DarwinBoot 读取 kernel.macho 和 kernel.macho.adt
```

| 范围或字段 | 约定 |
|---|---|
| FD 目的区 | [0xA7100000, 0xA7400000)，拷贝 3 MiB |
| Kernel 预留区 | [0xA8000000, 0xB8000000)，运行时校验整个解压镜像。FAT 起点等于实际 shim 地址加 0x301000 |
| 64 / 192 MiB | 若从 0xA8000000 开始，FAT 位于 0xA8301000，分别结束于 0xAC301000、0xB4301000，均为开区间上界 |
| Info_Blk | 从 0xA7601000 起的 32 字节，属于 NX721J 当前内存表中单独的 4 KiB 页 |
| 邮箱小端结构 | +0 八字节 NX72PLD1，+8 UINT64 FAT 地址，+16 UINT64 字节数，+24 UINT32 CRC32，+28 UINT32 CRC32 的按位反码 |
| Shim 尾部 | +4072 八字节 NX72SHM1，后面是大小、CRC32 和反码。打包器检查 _Payload 偏移、ARM64 头部、长度和尾部 |

[BootShim](../BootShim/BootShim.S) 保留 ABL 的 x0，按实际地址计算 FD 和 FAT，先写数据、最后写魔数，并执行缓存维护。DXE 消费一次后清空魔数，校验完整范围后才解引用。CRC32 用于检测误配、截断或覆盖，不提供签名认证。检查失败不扫描旧的 DDR 内容。内存表仍使用原 Kernel 的 Reserv 属性。DIMM 容量、FDT 对硬件的描述、内核可分配连续窗口和 CPU 拓扑仍需单独验证。

[新 DXE](../Platforms/ZTE/nx721jPkg/Drivers/Nx721jBootMemoryDxe/Nx721jEmbeddedDxe.c) 与旧驱动共享 [只读块接口](../Platforms/ZTE/nx721jPkg/Drivers/Nx721jBootMemoryDxe/Nx721jRamdisk.c)。[APRIORI_STAGE1.inc](../Platforms/ZTE/nx721jPkg/Include/APRIORI_STAGE1.inc) 确保 DevicePath、DiskIo、English、Fat 先于新驱动调度。驱动只核对自己发布的句柄。包内还检查 UniXNU、UniXNUDxe 和 DarwinBoot 是否在 FVMAIN 中。

## 3. 在同级仓库布局中重建

本机目录为 UEFI-Nubia-Z60U、UniXNU-Nubia-Z60U 和 UniXNU 并排。以下命令从 UEFI-Nubia-Z60U 执行。本地依赖已准备。重新克隆时用未修改的工作树，先按以下输入准备，再执行构建。调试版文件只用于本地验证。

- UEFI 基线 c3684ab，设备基线 df60483。UniXNU 使用设备 CI 锁定的 d1559e69a1c181e68ecfe70a721bc0a436caf2e7，子模块 drivers/DarwinBoot 为 85332b317ee80898fc78939ea64e6ca52d3837a3。
- UEFI 记录的 Mu_Basecore 8cc5ccf60fce1949b2277dc97daacf4a8656952f 在微软公开远端返回 not our ref。本次检出其历史基线及设备 unixnu.lock 共同指向的 cfb93724a06ff86ff5ba971413368a7809ee42a5，配合 Resources/MuPatches 内六个补丁，含 Gic-Spurious。此替代没有证明与缺失提交逐字节相同。使用替代版本会使本地 Mu_Basecore 检出与固件仓库的原始子模块指针不同。
- 若需要从零准备依赖，在新克隆的 UEFI 仓库执行下面这段。现有本机工作区无需重新检出。独立的 UniXNU 仓库需另行检出上述版本并初始化 DarwinBoot。
- Python 3.11+、pip-requirements.txt、原生 C/C++、make、LLVM（含 llvm-objcopy、llvm-nm、llvm-lib、lld-link、llvm-rc）、mtools。仿真另需 unicorn 2.1.4 与 pefile。本机用 Python 3.13、NDK r29 的 LLVM 21 CLANGPDB 和 Homebrew LLVM 工具，mtools 4.0.49。CLANG_BIN 指向带尾斜杠的工具目录。

```sh
git submodule update --init --depth 1 Common/Mu Common/Mu_OEM_Sample Silicium-ACPI Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl
git submodule init Mu_Basecore
git clone --no-checkout --depth 1 https://github.com/microsoft/mu_basecore.git Mu_Basecore
git -C Mu_Basecore fetch --depth 1 origin cfb93724a06ff86ff5ba971413368a7809ee42a5
git -C Mu_Basecore checkout --detach FETCH_HEAD
git -C Mu_Basecore submodule update --init --depth 1 \
  BaseTools/Source/C/BrotliCompress/brotli MdeModulePkg/Library/BrotliCustomDecompressLib/brotli \
  MdePkg/Library/BaseFdtLib/libfdt MdePkg/Library/MipiSysTLib/mipisyst \
  MdeModulePkg/Universal/RegularExpressionDxe/oniguruma SecurityPkg/DeviceSecurity/SpdmLib/libspdm
```

### 构建与打包

```sh
bash scripts/build-nx721j-embedded.sh
FD=Build/nx721jPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd
python3 ../UniXNU-Nubia-Z60U/scripts/build-nx721j-payload.py \
  --menu-only --size-mib 64 --output Build/menu.img
python3 scripts/package-nx721j-embedded.py build --fd "$FD" --payload Build/menu.img \
  --board-header --output Build/menu-boot.img
python3 scripts/package-nx721j-embedded.py inspect Build/menu-boot.img
python3 scripts/test-nx721j-embedded.py
python3 scripts/test-nx721j-handoff.py Build/menu-boot.img
```

本次验证的是原生 EDK II 脚本。原 Stuart 入口也接入了 `python3 build_uefi.py -d nx721j -r DEBUG --nx721j-embedded`，只生成 FD，未验证 Stuart 全流程。编译时存在上游 HwResetSystemLib 与 ArmPsciResetSystemLib 的声明警告，FD 链接成功，复位能力未经真机验证。

`--board-header` 显式使用 Resources/Configs/nx721j.toml 的版本和补丁日期。若有同机固件，请用 `--stock-header /path/to/boot.header.bin` 替换，要求 v4 且原 ramdisk 与签名长度为零。默认不追加 DTB，依赖现机 vendor_boot。仅在确认需要时传 `--dtb /path/to/nx721j-live.dtb`。仓库内 nx721j.dtb 与 giulia.dtb 相同，脚本拒绝这个已知占位文件。

### 换成实际 XNU 被动探针

首选直接复用当前设备项目生成的 NX721J FAT。不要将整个 Android boot 镜像传给 --payload。若已备有匹配的 Mach-O 和 ADT，可使用原打包入口重新生成 FAT。保持 native-ufs-target=nx721j 和 native-ufs-probe=2，不启用写盘与根卷。

```sh
python3 ../UniXNU-Nubia-Z60U/scripts/build-nx721j-payload.py \
  --kernel /path/to/kernel.macho --adt /path/to/kernel.macho.adt \
  --kernel-arg native-ufs-target=nx721j --kernel-arg native-ufs-probe=2 \
  --size-mib 192 --output Build/nx721j-passive-ufs.img
python3 scripts/package-nx721j-embedded.py build --fd "$FD" \
  --stock-header /path/to/boot.header.bin --payload Build/nx721j-passive-ufs.img \
  --output Build/nx721j-passive-boot.img
```

更换 FAT 后重跑封装即可，CRC 和大小随 shim 更新。打包检查 FAT 引导扇区、菜单、配置路径、被动参数、内核和 ADT 的基本结构，不能替代 DarwinBoot 的完整内核解析。

## 4. 验证边界

已编译 DEBUG 固件，解开实际 LZMA 固件卷并检查 FFS 和 APRIORI。主机用 mtools 读取真实 FAT，Unicorn 执行打包内的 ARM64 shim 和同一 FD 中的 DXE 机器码。后者用模拟的 Boot Services、DiskIo、SimpleFS 和文件接口，串口打印被跳过，没有模拟真实高通固件、完整 SEC/PEI、FAT 驱动绑定、菜单图形或 XNU。菜单实机可见、复位和 Android 恢复均待确认。任何镜像都不应直接写入 boot、vendor_boot、dtbo 或其他分区。若无法确认已经具备临时启动和可靠恢复条件，请先留在离线阶段。

## 5. 在 macOS 上诊断引导接口

[主机脚本](../tools/nx721j-stage1.sh)在本仓库根目录运行，默认使用同级 UniXNU-Nubia-Z60U。可执行 `bash tools/nx721j-stage1.sh test` 检查打包、板级约束、镜像诊断和 USB 逻辑。端口说明见 [NX721J 的 USB 通信对照](NX721J-usb.md)。工具依赖 pyusb 和 libusb-package。所有镜像、设备匹配标记与原始日志仅保存在本地。
