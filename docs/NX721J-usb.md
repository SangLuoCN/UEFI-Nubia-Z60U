# NX721J 在 macOS 的 Fastboot 通信实测

## 1. 可复现的故障

手机通过同一 USB 2.0 Hub 与 Mac 相连。设备序列号与原 NX721J 的本地标记一致，USB 18D1:D00D，接口 FF/42/03，Bulk OUT 0x01 和 IN 0x81，最大包均为 512 字节。使用 Android SDK Platform-Tools 37.0.0-14910828 时，发送菜单镜像和只读查询 getvar:product 均报 0xe00002ed。本机 IOKit 头文件将此码定义为 kIOReturnNotResponding。更早在 USB 3 链路见过 0xe00002eb（kIOReturnAborted），尚未在 USB 3 上完成同样的对照。

只使用 Mac 缓存的 USB 注册表信息核对目标设备，跳过 fastboot devices，官方工具仍在约 45 ms 内对 getvar:product 报同样的错误。由此可排除必须先运行 devices 才会触发故障的假设。libusb 成功往返同一命令。紧接官方工具失败后的首次 libusb 尝试曾无法读取 USB 字符串描述符，稍后恢复。

## 2. IOKit 单变量对照

固定 USB 端口、手机、接口、数据方向、14 字节命令、读写 API 和超时，只改变查询前是否先对 IN 和 OUT 调用 ClearPipeStallBothEnds。三轮之间间隔 2 秒。读写使用 WritePipeTO 和 ReadPipeTO。

| 顺序 | 端点清理 | 打开接口 | 写入 | 读取 |
|---|---|---|---|---|
| A | 不清理 | 成功 | 成功 | 13 字节 OKAYpineapple |
| B | 先清 IN 再清 OUT，两次皆返回成功 | 成功 | 0xe00002ed | 未执行 |
| A | 不清理 | 成功 | 成功 | 13 字节 OKAYpineapple |

[AOSP macOS 实现](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/usb_osx.cpp#250)在匹配后执行该清理序列。本机官方二进制也有两条对应的清理失败提示。[Windows 实现](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/usb_windows.cpp#161)走 AdbWriteEndpointSync。实验定位到当前组合上的触发条件，不足以单独归责给 macOS、Hub 或设备驱动，也没有证明 Windows 当时运行的固件和本次模式一致。

## 3. 实机传输结果

本次 [Mac 传输工具](../tools/nx721j-fastboot.py)使用 PyUSB 1.3.1 和 libusb-package 1.0.30.1，直接认领已有接口，不做端点清理、切换配置或 USB 复位。实机返回 product=pineapple、is-userspace=yes、unlocked=yes、current-slot=a、max-download-size=0x10000000。菜单镜像为 NX721J-menu-64.img，SHA-256 为 546dc22f8d994ae35858cead9d9ac9861ca14987f5db8245ad1d0defcea363d0。

| 阶段 | 结果 |
|---|---|
| 请求 download:000a1000 | DATA000a1000 |
| 分块传输 | 40 × 16384 + 4096 = 659456 字节 |
| 结束应答 | OKAY，主机测得约 18 ms |
| boot | 未发送 |
| 分区写入、切槽、重启 | 本次对照和传输过程均未执行 |

[Fastboot 传输协议](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/README.md#87)区分 download 和 boot。OKAY 表示设备确认收完，未做设备端逐字节回读。[Android 模式定义](https://source.android.com/docs/core/architecture/bootloader/fastbootd)规定 is-userspace=yes 表示 fastbootd。标准 [fastbootd 命令表](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/device/fastboot_device.cpp#98)没有临时执行镜像的 boot 命令。不能把这次成功当成 ABL 或 UEFI 验证。

## 4. 后续使用

在本工作区使用已有隔离环境。默认 probe 只查产品、模式和解锁状态。ram-check 仅传到内存。boot-menu 会重新校验并传输，仅在设备标记匹配、产品为 pineapple、is-userspace=no、unlocked=yes 时发送 boot。切换模式后需要重新下载，不能沿用 fastbootd 的 RAM 内容。工具限定为本次两个菜单镜像的 SHA-256，若重新构建，应先核对产物再更新白名单。脚本没有刷写、重启或切槽命令。

```sh
.local-build/venv/bin/python tools/nx721j-fastboot.py probe
.local-build/venv/bin/python tools/test_nx721j_fastboot.py
```

真机下一步是进入 Bootloader Fastboot 后先通过上述查询确认模式。当前移植 ROM 曾在 Android 执行 adb reboot bootloader 后进入 ZTE MemoryDump，勿反复执行。此独立现象仍未定因。

## 5. Bootloader 直连的故障更早

照片里的 FastBoot Mode / pineapple / SM_UFS / unlocked 与第一阶段 Bootloader 相符。此前成功传输镜像的会话明确回报 is-userspace=yes。这两个场景不能合并判断。手机在屏幕上显示 FastBoot Mode，只能确定设备本地界面，Mac 还要读出描述符并注册 USB 接口。

从 Mac 已记录的内核 USB 日志中摘取本地时间与结果，未保留手机序列号。

| 本地时间 | 主机观测 | 对排障的意义 |
|---|---|---|
| 04:07–04:18 | 通过 Hub 的 480 Mbps 链路曾成功枚举，用户态 fastbootd 实际完成 RAM 传输 | 这套物理链路值得优先对照，不能推断 ABL 也能使用它 |
| 04:20:40 | drd0 的 SS 端口读取设备描述符失败 | Mac 未获得可匹配设备 |
| 04:21:03 | 一次出现 19d2:0112 | 这是此前确认过的 ZTE 诊断接口，不发送 Fastboot |
| 04:30:54 | drd1 以主机角色启用 USB2 和 USB3 端口 | 至少发生了 Type-C 接入检测 |
| 04:31:06–11 | setAddress 报错。控制端点 0x00 的设备描述符请求 type 1、长度 18，传回 0 字节并报 pipe stalled (0xe0005000)，内核明确写明不会将设备注册供匹配 | 故障在 USB 枚举阶段，libusb 尚未获得可用接口。0xe00002bc 在本机 SDK 中只是通用错误 |
| 04:31:27 | drd1 两条路径均记录 powering off | 随后本机未发现新的 Fastboot 接口 |

日志中 transport restrictions 的两次明确记录紧跟在 ZTE 诊断设备枚举之后，没有证据表明解除 Mac 的配件安全限制能够修复当前的描述符故障。保留现有安全设置。现有证据不能确定问题来自 ABL 实现、USB 物理链路还是主机控制器的互操作性。Mac 没有 USB 设备对象时，切换 fastboot 版本或强制指定 VID:PID 不能建立数据端点。

## 6. Mac 单次引导入口

更新后的工具仅在枚举时扫描配置描述符，识别接口类别 FF/42/03，兼容非 18D1:D00D 的 Bootloader。遇到诊断模式、多个 Fastboot 接口、序列号不匹配、非 pineapple、未解锁或用户态均不执行引导。原 5 项测试外新增不同 VID/PID、无目标/多目标/诊断接口以及错误序列号测试。单元测试使用模拟接口，不等于真机结果。

先用此前的 480 Mbps Hub 数据路径，保持连接进入第一阶段 Bootloader。不要在临时引导前并行使用官方 fastboot。可在工作区执行下列命令，最多等待 90 秒，只在条件全部满足时执行一次内存引导。

```sh
.local-build/venv/bin/python -B -u tools/nx721j-fastboot.py boot-menu --size 64 --wait 90
```

若输出 USB (non-hub): none，优先查看同一时间的主机端点 0 和 setAddress 记录。若输出 is-userspace=yes，说明进的是 Recovery 的 fastbootd，重新插拔不会自动将它切成第一阶段。在 boot 获得 OKAY 之后，仍需在屏幕确认 NX721J FAT OK，不能只看主机返回码。

## 7. 保持物理连接的对照结果

在 Bootloader 屏幕按键仍能切换选项时，Hub 的 USB 2.0 下游端口均报告 0x0100。保持同一套连接进入 Recovery 后，第 4 口变为 0x0503，出现 2717:ff48 的 ADB 接口，原设备匹配成功。这说明 Recovery 下链路可以工作。尚未确认 ABL 在相同情况下失去连接的具体原因。不要把 Hub 的供电位当作 USB 数据已连通。

脚本只针对本地已核验设备与两份测试镜像。初次使用需将自己设备序列号原始字节（无换行）的 SHA-256 十六进制摘要保存到本地 `.local-build/nx721j-adb-id.sha256`，切勿提交实际序列号或摘要。菜单打包后按 `scripts/package-nx721j-embedded.py inspect` 和镜像报告核对固件及载荷，使用与本地镜像匹配的白名单。实机通信测试只验证了用户态的内存下载，第一阶段引导仍需单独确认。
