# 从 Windows 构建 NX721J 菜单测试镜像

本流程生成第一阶段 ARM64 固件、引导程序、64 MiB 和 192 MiB FAT32 菜单卷、两个 Android boot v4 镜像及校验报告。无需手机、厂商二进制、苹果系统镜像或管理员权限。不会连接或刷写手机。完整的 XNU 内核需要 macOS、Xcode 及匹配的系统输入，见文末。

## 1. 准备环境

使用 Windows x64、Git for Windows、Python 3.12 或 3.13、Visual Studio 2022 或更新版本的 C++ 桌面开发工具与 Windows SDK。安装完整 LLVM，确认 clang、llvm-lib、lld-link、llvm-rc、llvm-objcopy 和 llvm-nm 位于同一工具链或 PATH 中。默认查找 C:\Program Files\LLVM\bin，非默认位置可设置 CLANG_BIN。无需 GNU Make、mtools、Bash 或 WSL。首次运行需能访问 GitHub 和 Python 软件包源。

使用新的短英文目录，避免空格和超过 Windows 路径长度限制。已有工程请先保留，不要复制旧 Build、Conf、虚拟环境或子模块目录。用 PowerShell 执行：

```powershell
New-Item -ItemType Directory -Force C:\nx | Out-Null
Set-Location C:\nx
git clone --depth 1 https://github.com/SangLuoCN/UEFI-Nubia-Z60U.git
git clone --depth 1 https://github.com/SangLuoCN/UniXNU-Nubia-Z60U.git
Set-Location .\UEFI-Nubia-Z60U
.\scripts\build-nx721j-windows.cmd
```

脚本通过 vswhere 加载 x64 工具环境，或沿用已打开的 x64 Native Tools Command Prompt。请确保 python 命令能启动所选版本。首次构建自动创建 .local-build\venv，读取两个仓库的依赖清单，按固定提交检出所需子模块与同级 UniXNU。版本不一致时停止并提示，不重置原有工作树。请勿使用 git submodule update --remote。旧版 Binaries 引用的厂商对象不在公开源上，第一阶段不需要它，因此默认跳过。其他需要厂商驱动的实验配置须自行准备匹配固件。

## 2. 检查结果

- `Build\nx721jPkg\DEBUG_CLANGPDB\FV\SILICIUM_UEFI.fd` 应为 3145728 字节，不能直接作为 Android 引导镜像。
- `Build\nx721j-stage1\NX721J-menu-64.img` 和 `NX721J-menu-192.img` 是两份菜单测试镜像，旁边的 .img.json 包含散列、驱动顺序和容量。先看小盘，只有在真机出现 NX721J FAT OK 后再试大盘。不要写入分区。
- 脚本执行固件卷和驱动顺序检查、打包回读及主机测试。由于构建时间、文件系统元数据等因素，重新编译的镜像散列不一定与旧版相同。检查方式见[引导说明](NX721J-embedded.md)。

```powershell
git submodule status Mu_Basecore
.\.local-build\venv\Scripts\python.exe scripts\prepare-nx721j.py --offline
.\.local-build\venv\Scripts\python.exe scripts\package-nx721j-embedded.py inspect Build\nx721j-stage1\NX721J-menu-64.img
```

## 3. 构建范围

Mu_Basecore 固定到 cfb93724a06ff86ff5ba971413368a7809ee42a5，与设备仓库 unixnu.lock 的 edk2 一致。主仓库 UniXNU 固定到 d1559e69a1c181e68ecfe70a721bc0a436caf2e7，DarwinBoot 固定到 85332b317ee80898fc78939ea64e6ca52d3837a3。六份固件补丁按原始字节签出。专用构建入口在完成或失败后撤销本轮应用的补丁。

如需内核，使用设备仓库的[内核构建工作流](https://github.com/SangLuoCN/UniXNU-Nubia-Z60U/actions/workflows/macos-kernel.yml)与[探针打包工作流](https://github.com/SangLuoCN/UniXNU-Nubia-Z60U/actions/workflows/macos-nx721j-payload.yml)。填写实际成功的运行编号和仍有效的产物名。将获得的 nx721j-passive-ufs.img 与本机 boot.header.bin 放在固件仓库 inputs 目录，通过下列命令打包：

```powershell
.\.local-build\venv\Scripts\python.exe scripts\package-nx721j-embedded.py build --fd Build\nx721jPkg\DEBUG_CLANGPDB\FV\SILICIUM_UEFI.fd --payload inputs\nx721j-passive-ufs.img --stock-header inputs\boot.header.bin --output Build\nx721j-stage1\NX721J-passive.img
```

菜单模式与现有被动存储探针均不提供完整 iOS。详细验证范围见 [NX721J 固件说明](NX721J-embedded.md)。
