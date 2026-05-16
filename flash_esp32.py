import os
import sys
import time
import glob
import subprocess
import serial
import serial.tools.list_ports

FIRMWARE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "firmware")
BUILD_DIR = os.path.join(FIRMWARE_DIR, "build", "esp32_s3_mouse")
BOOTLOADER_OFFSET = "0x0"
PARTITIONS_OFFSET = "0x8000"
FIRMWARE_OFFSET = "0x10000"
BAUD_RATE = 460800
VERIFY_TIMEOUT = 10
CHIP = "esp32s3"

ESP32_VIDS = {
    0x10C4: "CP210x",
    0x1A86: "CH340",
    0x303A: "ESP32-S3 native",
    0x0403: "FTDI",
}


def log(level, msg):
    colors = {"INFO": "\033[36m", "OK": "\033[32m", "WARN": "\033[33m", "ERR": "\033[31m"}
    reset = "\033[0m"
    prefix = f"{colors.get(level, '')}[{level}]{reset}"
    print(f"{prefix} {msg}")


def find_esp32_port():
    ports = serial.tools.list_ports.comports()
    candidates = []

    for p in ports:
        if p.vid and p.vid in ESP32_VIDS:
            candidates.append((p, f"VID:0x{p.vid:04X} ({ESP32_VIDS[p.vid]})"))
            continue

        desc_lower = (p.description or "").lower()
        hwid_lower = (p.hwid or "").lower()
        for kw in ["esp32", "cp210", "ch340", "usb serial", "uart"]:
            if kw in desc_lower or kw in hwid_lower:
                candidates.append((p, f"关键字:{kw}"))
                break

    if len(candidates) == 1:
        return candidates[0][0].device

    if len(candidates) > 1:
        log("WARN", f"发现 {len(candidates)} 个候选设备:")
        for i, (p, reason) in enumerate(candidates):
            print(f"  [{i}] {p.device} - {p.description} ({reason})")
        log("INFO", "尝试第一个设备")
        return candidates[0][0].device

    return None


def wait_for_esp32(timeout=120):
    log("INFO", f"等待 ESP32-S3 连接 (超时 {timeout}s)...")
    log("INFO", "请将 ESP32-S3 通过 USB 连接到电脑")

    start = time.time()
    last_ports = set()

    while time.time() - start < timeout:
        current_port = find_esp32_port()
        if current_port:
            return current_port

        ports = {p.device for p in serial.tools.list_ports.comports()}
        new_ports = ports - last_ports
        if new_ports:
            log("INFO", f"检测到新串口: {', '.join(new_ports)}")
            last_ports = ports

            for port in new_ports:
                try:
                    test_ser = serial.Serial(port, 115200, timeout=0.5)
                    test_ser.close()
                    return port
                except (serial.SerialException, OSError):
                    continue

        time.sleep(1)

    return None


def erase_flash(port):
    log("INFO", f"擦除 Flash: {port}")
    cmd = [
        "esptool", "--chip", CHIP, "--port", port,
        "--baud", str(BAUD_RATE), "erase_flash"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log("ERR", f"擦除失败:\n{result.stderr}")
        return False
    log("OK", "Flash 擦除完成")
    return True


def flash_firmware(port):
    bootloader = os.path.join(BUILD_DIR, "bootloader.bin")
    partitions = os.path.join(BUILD_DIR, "partitions.bin")
    firmware = os.path.join(BUILD_DIR, "firmware.bin")

    if not os.path.exists(firmware):
        log("INFO", "未找到预编译固件，尝试查找 .ino 编译产物...")
        firmware = find_compiled_firmware()
        if not firmware:
            log("ERR", "未找到固件文件，请先在 Arduino IDE 中编译")
            log("INFO", f"预期路径: {BUILD_DIR}")
            return False

    files = []
    if os.path.exists(bootloader):
        files.extend([BOOTLOADER_OFFSET, bootloader])
        log("INFO", f"  Bootloader: {bootloader}")
    if os.path.exists(partitions):
        files.extend([PARTITIONS_OFFSET, partitions])
        log("INFO", f"  Partitions: {partitions}")
    files.extend([FIRMWARE_OFFSET, firmware])
    log("INFO", f"  Firmware:   {firmware}")

    log("INFO", f"烧录固件到 {port}...")
    cmd = [
        "esptool", "--chip", CHIP, "--port", port,
        "--baud", str(BAUD_RATE),
        "--before", "default_reset", "--after", "hard_reset",
        "write_flash"
    ] + files

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log("ERR", f"烧录失败:\n{result.stderr}")
        return False

    log("OK", "固件烧录完成")
    return True


def find_compiled_firmware():
    arduino_paths = [
        os.path.expanduser("~/Library/Arduino15/packages/esp32/hardware/esp32/*/tools/"),
        os.path.expanduser("~/Documents/Arduino/"),
    ]

    search_dirs = [
        "/tmp/arduino_build_*",
        os.path.expanduser("~/tmp/arduino_build_*"),
    ]

    for pattern in search_dirs:
        for build_dir in glob.glob(pattern):
            for root, dirs, files in os.walk(build_dir):
                for f in files:
                    if f == "firmware.bin" or f == "esp32_s3_mouse.ino.bin":
                        return os.path.join(root, f)

    ino_path = os.path.join(FIRMWARE_DIR, "esp32_s3_mouse.ino")
    if os.path.exists(ino_path):
        log("INFO", "尝试使用 Arduino CLI 编译...")
        try:
            compile_cmd = [
                "arduino-cli", "compile",
                "--fqbn", "esp32:esp32:esp32s3:USBCDCOnBoot=cdc",
                "--build-path", BUILD_DIR,
                ino_path
            ]
            result = subprocess.run(compile_cmd, capture_output=True, text=True)
            if result.returncode == 0:
                compiled = os.path.join(BUILD_DIR, "firmware.bin")
                if os.path.exists(compiled):
                    return compiled
        except FileNotFoundError:
            pass

    return None


def verify_connection(port):
    log("INFO", f"验证连接: {port}")

    time.sleep(3)

    try:
        ser = serial.Serial(port, 115200, timeout=2)
    except serial.SerialException as e:
        log("ERR", f"无法打开串口: {e}")
        return False

    start = time.time()
    welcome_found = False

    while time.time() - start < VERIFY_TIMEOUT:
        if ser.in_waiting:
            raw = ser.readline().decode("utf-8", errors="ignore").strip()
            if raw:
                log("INFO", f"  收到: {raw}")
                if "ESP32-S3 HID Mouse Ready" in raw:
                    welcome_found = True
                    break

        time.sleep(0.1)

    if not welcome_found:
        log("INFO", "未收到启动信息，尝试发送状态查询...")
        ser.write(b"S\n")
        ser.flush()
        time.sleep(0.5)

        while ser.in_waiting:
            line = ser.readline().decode("utf-8", errors="ignore").strip()
            if line:
                log("INFO", f"  收到: {line}")
                if "ESP32-S3 HID Mouse" in line or "Ready" in line:
                    welcome_found = True
                    break

    if welcome_found:
        log("OK", "固件运行正常!")
    else:
        log("WARN", "未收到固件响应，可能需要检查")

    ser.write(b"S\n")
    ser.flush()
    time.sleep(0.3)
    while ser.in_waiting:
        line = ser.readline().decode("utf-8", errors="ignore").strip()
        if line:
            log("INFO", f"  状态: {line}")

    ser.close()
    return welcome_found


def main():
    print("=" * 50)
    print("  ESP32-S3 一键烧录工具")
    print("=" * 50)
    print()

    port = None
    erase = False
    verify_only = False

    i = 1
    while i < len(sys.argv):
        arg = sys.argv[i]
        if arg == "--port" and i + 1 < len(sys.argv):
            port = sys.argv[i + 1]
            i += 2
        elif arg == "--erase":
            erase = True
            i += 1
        elif arg == "--verify-only":
            verify_only = True
            i += 1
        elif arg == "--help":
            print("用法: python flash_esp32.py [选项]")
            print()
            print("选项:")
            print("  --port <端口>      指定串口 (默认自动检测)")
            print("  --erase            烧录前擦除 Flash")
            print("  --verify-only      仅验证连接，不烧录")
            print("  --help             显示帮助")
            return
        else:
            i += 1

    if not port:
        port = find_esp32_port()
        if not port:
            log("INFO", "当前未检测到 ESP32-S3")
            port = wait_for_esp32()
            if not port:
                log("ERR", "等待超时，未检测到 ESP32-S3")
                sys.exit(1)

    log("OK", f"检测到 ESP32-S3: {port}")
    print()

    if verify_only:
        success = verify_connection(port)
        sys.exit(0 if success else 1)

    if erase:
        if not erase_flash(port):
            sys.exit(1)
        print()

    if not flash_firmware(port):
        sys.exit(1)
    print()

    log("INFO", "重启设备并验证...")
    try:
        ser = serial.Serial(port, 115200, timeout=1)
        time.sleep(0.1)
        ser.setDTR(False)
        time.sleep(0.1)
        ser.setDTR(True)
        ser.close()
    except serial.SerialException:
        pass

    time.sleep(2)

    success = verify_connection(port)

    print()
    print("=" * 50)
    if success:
        log("OK", "烧录完成，固件运行正常!")
        print()
        print("下一步:")
        print(f"  python esp32_mouse_controller.py --port {port}")
    else:
        log("WARN", "烧录完成但验证未通过，请检查")
        print()
        print("排查:")
        print("  1. 确认 Arduino IDE 中 USB CDC On Boot = Enabled")
        print("  2. 手动按 RST 键重启设备")
        print(f"  3. 运行: python flash_esp32.py --verify-only --port {port}")
    print("=" * 50)


if __name__ == "__main__":
    main()
