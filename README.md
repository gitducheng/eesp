# NDI 瞄准辅助系统

基于 NDI 视频流 + YOLOv8 目标检测 + ESP32-S3 HID 鼠标的端到端瞄准辅助系统。

## 系统架构

```
游戏电脑 (NDI 发送端)
    │
    │ NDI 网络流
    ▼
分析端 Mac (本仓库)
    │
    │ NDI 接收 → YOLOv8 检测 → 目标锁定 → 拟人化轨迹生成
    ▼
ESP32-S3 (USB-Serial/JTAG)
    │
    │ 串口命令 M<dx>,<dy>
    ▼
ESP32-S3 (USB-OTG → HID Mouse)
    │
    │ USB HID 鼠标移动
    ▼
游戏电脑 (鼠标输入)
```

ESP32-S3 利用双 USB 硬件模块同时工作：
- **USB-OTG**：模拟 HID 鼠标，连接游戏端电脑
- **USB-Serial/JTAG**：接收串口命令，连接分析端 Mac

## 文件说明

| 文件 | 用途 |
|------|------|
| `aim_assist_pipeline.py` | 主程序：NDI 取流 + YOLO 检测 + 目标锁定 + 拟人化移动 + 串口输出 |
| `human_mouse.py` | 拟人化鼠标轨迹生成器（贝塞尔曲线 + 过冲 + 微停顿） |
| `weapon_detector.py` | 武器类型检测模块（模板匹配，区分枪械/投掷物） |
| `click_listener.py` | Mac 端 UDP 点击事件监听器（接收游戏端上报） |
| `game_pc_helper.py` | 游戏端鼠标点击上报工具（运行在游戏电脑上） |
| `esp32_mouse_controller.py` | ESP32-S3 串口鼠标控制器（独立测试工具） |
| `virtual_esp32.py` | 虚拟 ESP32 串口模拟器（本地调试用） |
| `flash_esp32.py` | ESP32-S3 一键烧录工具 |
| `data_collector.py` | NDI 数据采集工具（游戏素材录制 + 场景分类） |
| `ndi_yolo_detector.py` | 早期独立测试脚本（仅 NDI + 检测，无瞄准） |
| `test_human_mouse.py` | 拟人化轨迹可视化测试 |
| `test_esp32_detect.py` | ESP32 自动检测逻辑测试套件 |
| `config.yaml` | 配置文件（预设参数 / 游戏设置 / 串口 / 检测 / 武器检测） |
| `firmware/esp32_s3_mouse.ino` | ESP32-S3 固件源码（Arduino） |

## 快速开始

### 1. 环境准备

#### pip 换源（国内加速）

```bash
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn
```

其他可选镜像源：

| 镜像 | 地址 |
|------|------|
| 清华 | `https://pypi.tuna.tsinghua.edu.cn/simple` |
| 阿里云 | `https://mirrors.aliyun.com/pypi/simple` |
| 腾讯云 | `https://mirrors.cloud.tencent.com/pypi/simple` |
| 华为云 | `https://repo.huaweicloud.com/repository/pypi/simple` |

临时使用（不修改全局配置）：

```bash
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple <包名>
```

#### 安装依赖

```bash
pip install opencv-python pyserial ultralytics pyyaml numpy
```

NDIlib 需单独安装：

```bash
pip install ndi-python
```

安装 esptool（烧录固件用）：

```bash
pip install esptool
```

### 2. 烧录 ESP32-S3 固件

将 ESP32-S3 通过 USB 连接到 Mac，进入下载模式（按住 BOOT → 按一下 RESET → 松开 BOOT）：

```bash
python flash_esp32.py
```

可选参数：
- `--port <端口>`：指定串口（默认自动检测）
- `--erase`：烧录前擦除 Flash
- `--verify-only`：仅验证连接，不烧录

### 3. 连接硬件

1. ESP32-S3 的 **USB-OTG 口** 连接游戏电脑（作为 HID 鼠标）
2. ESP32-S3 的 **USB-Serial/JTAG 口** 连接分析端 Mac（接收控制命令）
3. 游戏电脑安装 NDI Tools，开启 NDI 输出
4. 确保 Mac 和游戏电脑在同一局域网

### 4. 运行主程序

```bash
python aim_assist_pipeline.py
```

选择模式 1（NDI 接收），程序将自动：
1. 发现并连接 NDI 源
2. 逐帧进行 YOLOv8 人物检测
3. 锁定最优目标
4. 生成拟人化鼠标移动轨迹
5. 通过串口发送移动命令到 ESP32-S3

### 运行时按键

| 按键 | 功能 |
|------|------|
| `1` | 切换预设：default |
| `2` | 切换预设：first_lock |
| `3` | 切换预设：tracking |
| `4` | 切换预设：flick_shot |
| `p` | 暂停 / 继续 |
| `r` | 重置锁定目标 + 鼠标位置 |
| `q` | 退出 |

## 配置说明

`config.yaml` 包含以下配置项：

### 预设参数

| 预设 | 特点 |
|------|------|
| `default` | 均衡模式，适中的反应延迟和移动速度 |
| `first_lock` | 首次锁定，低过冲概率 |
| `tracking` | 持续跟踪，低延迟高速移动 |
| `flick_shot` | 快速甩枪，高速度高过冲 |

### 游戏设置

```yaml
game:
  sensitivity: 1.0
  screen_width: 1920
  screen_height: 1080
  fov_x: 90
  fov_y: 51
  dpi: 800
  in_game_sens: 1.0
```

### 串口设置

```yaml
serial:
  port: auto        # auto 为自动检测，或指定如 /dev/tty.usbmodem1101
  baud_rate: 115200
  step_interval_ms: 8
```

## 本地调试

无需 ESP32 硬件即可调试完整流程：

```bash
python aim_assist_pipeline.py
# 选择模式 2（合成视频），自动启动虚拟串口模拟器
```

### 独立测试

```bash
# 拟人化轨迹可视化
python test_human_mouse.py

# ESP32 检测逻辑测试
python test_esp32_detect.py

# ESP32 串口手动测试
python esp32_mouse_controller.py
```

## 数据采集

用于录制游戏画面素材，后续标注训练自定义模型：

```bash
python data_collector.py
```

| 按键 | 功能 |
|------|------|
| `r` | 开始 / 暂停自动录制 |
| `s` | 手动截取当前帧 |
| `+` / `-` | 调整自动抽帧间隔 |
| `1-6` | 切换场景分类 |

## ESP32 固件命令协议

| 命令 | 格式 | 说明 |
|------|------|------|
| 移动 | `M<dx>,<dy>` | dx/dy 范围 -127~127 |
| 点击 | `C<buttons>` | 1=左键, 2=右键, 4=中键 |
| 释放 | `R` | 释放所有按键 |
| 状态 | `S` | 查询设备状态 |
| 帮助 | `H` | 打印命令列表 |

## C+A 动态启停方案

通过武器类型检测 + 鼠标点击事件，实现智能的瞄准跟随启停：

```
游戏电脑
  ├── 用户鼠标 → game_pc_helper.py 监听点击 → UDP 上报 → Mac
  └── NDI 发送视频流 → Mac

Mac (分析端)
  ├── NDI 接收帧 → weapon_detector.py 检测武器类型 (A)
  ├── click_listener.py 接收点击事件 (C)
  └── 决策: 武器=枪械 AND 左键按下 → 启用跟随
           武器=投掷物 OR 无点击   → 暂停跟随
```

### 游戏端部署

在游戏电脑上运行点击上报工具：

```bash
pip install pynput
python game_pc_helper.py <Mac的IP地址> 9999
```

### 武器模板采集

运行主程序后，通过按键交互采集武器图标模板：

1. 按 `w` - 用鼠标框选画面中的武器图标区域（ROI）
2. 按 `t` - 将当前 ROI 区域截取为枪械模板
3. 按 `g` - 将当前 ROI 区域截取为投掷物模板

模板也可预先放在 `templates/gun/` 和 `templates/grenade/` 目录下（PNG/JPG 格式）。

### 手动控制

| 按键 | 功能 |
|------|------|
| `a` | 手动切换瞄准开关（覆盖自动判断） |
| `w` | 选择武器图标 ROI 区域 |
| `t` | 截取当前 ROI 为枪械模板 |
| `g` | 截取当前 ROI 为投掷物模板 |

### 决策逻辑

```
武器类型 = 枪械 AND 左键按下 → aim_active = True  (跟随)
武器类型 = 投掷物            → aim_active = False (不跟随)
武器类型 = 未知 AND 左键按下 → aim_active = True  (默认跟随)
无点击事件                   → aim_active = False (不跟随)
```

## 常见问题

### macOS 烧录权限被拒

在「系统设置 → 隐私与安全性」中授权终端访问串口，或插拔 USB 重置状态。

### 手动进入下载模式

按住 BOOT → 按一下 RESET → 松开 BOOT。

### NDI 源未发现

- 确认游戏电脑 NDI Tools 已启动并输出
- 确认两台设备在同一局域网
- 检查防火墙是否阻止了 NDI 流量
