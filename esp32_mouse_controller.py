import time
import serial
import serial.tools.list_ports


ESP32_VIDS = {
    0x10C4: "CP210x (Silicon Labs)",
    0x1A86: "CH340/CH341 (WCH)",
    0x303A: "ESP32-S3 native USB (Espressif)",
    0x0403: "FTDI FT232",
    0x2341: "Arduino",
    0x239A: "Adafruit",
}

ESP32_KEYWORDS = [
    "esp32", "cp210", "ch340", "ch341", "silicon labs",
    "usb serial", "usb-serial", "uart", "ftdi",
]

ESP32_HID_KEYWORDS = [
    "hid mouse", "usb mouse",
]


class ESP32MouseController:
    BAUD_RATE = 115200
    TIMEOUT = 0.1
    MOVE_MAX = 127

    def __init__(self, port=None, auto_detect=True):
        self.serial = None
        self.port = port

        if port:
            self._connect(port)
        elif auto_detect:
            self._auto_detect()

    def _is_esp32_port(self, port_info):
        if port_info.vid and port_info.vid in ESP32_VIDS:
            return True, f"VID匹配: {ESP32_VIDS[port_info.vid]}"

        desc_lower = (port_info.description or "").lower()
        hwid_lower = (port_info.hwid or "").lower()
        manufacturer_lower = (port_info.manufacturer or "").lower()

        for kw in ESP32_KEYWORDS:
            if kw in desc_lower or kw in hwid_lower or kw in manufacturer_lower:
                return True, f"关键字匹配: {kw}"

        return False, ""

    def _is_hid_mouse_port(self, port_info):
        desc_lower = (port_info.description or "").lower()
        hwid_lower = (port_info.hwid or "").lower()

        for kw in ESP32_HID_KEYWORDS:
            if kw in desc_lower or kw in hwid_lower:
                return True
        return False

    def _auto_detect(self):
        ports = serial.tools.list_ports.comports()

        candidates = []
        for p in ports:
            is_esp, reason = self._is_esp32_port(p)
            if is_esp:
                candidates.append((p, reason))

        if not candidates:
            print("未检测到 ESP32 设备")
            print()
            print("排查建议:")
            print("  1. 确认 ESP32-S3 已通过 USB 连接")
            print("  2. 确认已安装驱动:")
            print("     - CP210x: https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers")
            print("     - CH340:  http://www.wch-ic.com/downloads/CH341SER_EXE.html")
            print("  3. macOS 查看: system_profiler SPUSBDataType | grep -A5 ESP")
            print()
            self._list_all_ports(ports)
            return

        if len(candidates) == 1:
            p, reason = candidates[0]
            print(f"发现 ESP32 设备: {p.device}")
            print(f"  描述: {p.description}")
            print(f"  厂商: {p.manufacturer}")
            print(f"  识别方式: {reason}")
            self._connect(p.device)
            return

        print(f"发现 {len(candidates)} 个可能的 ESP32 设备:")
        for i, (p, reason) in enumerate(candidates):
            print(f"  [{i}] {p.device} - {p.description} ({reason})")

        if len(candidates) > 1:
            for p, reason in candidates:
                try:
                    test_ser = serial.Serial(p.device, self.BAUD_RATE, timeout=0.5)
                    test_ser.write(b"S\n")
                    test_ser.flush()
                    time.sleep(0.3)
                    if test_ser.in_waiting:
                        resp = test_ser.readline().decode("utf-8", errors="ignore").strip()
                        if "ESP32-S3 HID Mouse" in resp or "Ready" in resp:
                            test_ser.close()
                            print(f"  -> 通过握手确认: {p.device}")
                            self._connect(p.device)
                            return
                    test_ser.close()
                except (serial.SerialException, OSError):
                    continue

            print("  无法通过握手确认，尝试连接第一个")
            p, _ = candidates[0]
            self._connect(p.device)

    def _list_all_ports(self, ports):
        if not ports:
            print("系统中没有任何串口设备")
            return

        print("系统中所有串口设备:")
        for p in ports:
            vid_info = f"VID:0x{p.vid:04X} PID:0x{p.pid:04X}" if p.vid else "VID:未知"
            print(f"  {p.device}")
            print(f"    描述: {p.description}")
            print(f"    厂商: {p.manufacturer}")
            print(f"    {vid_info}")
            print(f"    HWID: {p.hwid}")

    def _connect(self, port):
        try:
            self.serial = serial.Serial(port, self.BAUD_RATE, timeout=self.TIMEOUT)
            self.port = port
            time.sleep(2)

            while self.serial.in_waiting:
                line = self.serial.readline().decode("utf-8", errors="ignore").strip()
                if line:
                    print(f"[ESP32] {line}")

            print(f"已连接到 ESP32-S3: {port}")
            self._send_command("S")
        except serial.SerialException as e:
            print(f"连接失败: {e}")
            self.serial = None

    def is_connected(self):
        return self.serial is not None and self.serial.is_open

    def move(self, dx, dy):
        if not self.is_connected():
            return False

        dx = max(-self.MOVE_MAX, min(self.MOVE_MAX, int(dx)))
        dy = max(-self.MOVE_MAX, min(self.MOVE_MAX, int(dy)))

        return self._send_command(f"M{dx},{dy}")

    def move_large(self, dx, dy):
        if not self.is_connected():
            return False

        steps_x = self._calc_steps(dx)
        steps_y = self._calc_steps(dy)
        max_steps = max(steps_x, steps_y)

        if max_steps == 0:
            return True

        remaining_x = float(dx)
        remaining_y = float(dy)

        for _ in range(max_steps):
            step_dx = max(-self.MOVE_MAX, min(self.MOVE_MAX, int(remaining_x / max_steps * steps_x)))
            step_dy = max(-self.MOVE_MAX, min(self.MOVE_MAX, int(remaining_y / max_steps * steps_y)))

            if step_dx != 0 or step_dy != 0:
                self.move(step_dx, step_dy)

            remaining_x -= step_dx
            remaining_y -= step_dy

        return True

    def _calc_steps(self, delta):
        return (abs(delta) + self.MOVE_MAX - 1) // self.MOVE_MAX

    def click_left(self):
        return self._send_command("C1")

    def click_right(self):
        return self._send_command("C2")

    def click_middle(self):
        return self._send_command("C4")

    def release(self):
        return self._send_command("R")

    def get_status(self):
        return self._send_command("S")

    def _send_command(self, cmd):
        if not self.is_connected():
            return False

        try:
            self.serial.write((cmd + "\n").encode("utf-8"))
            self.serial.flush()

            if self.serial.in_waiting:
                response = self.serial.readline().decode("utf-8", errors="ignore").strip()
                if response:
                    return response.startswith("OK")

            return True
        except serial.SerialException as e:
            print(f"发送失败: {e}")
            return False

    def disconnect(self):
        if self.serial and self.serial.is_open:
            self.serial.close()
            print("已断开 ESP32-S3 连接")

    def __del__(self):
        self.disconnect()


if __name__ == "__main__":
    print("ESP32-S3 串口鼠标控制器 - 测试模式")
    print()

    controller = ESP32MouseController()

    if not controller.is_connected():
        port = input("请输入 ESP32 串口路径 (如 /dev/ttyUSB0): ").strip()
        if port:
            controller = ESP32MouseController(port=port, auto_detect=False)

    if not controller.is_connected():
        print("无法连接，退出")
        exit()

    print()
    print("测试菜单:")
    print("  1 - 右移 50px")
    print("  2 - 左移 50px")
    print("  3 - 下移 50px")
    print("  4 - 上移 50px")
    print("  5 - 大范围移动 (300, 200)")
    print("  6 - 左键点击")
    print("  7 - 释放按键")
    print("  8 - 查看状态")
    print("  q - 退出")

    while True:
        choice = input("\n选择: ").strip()
        if choice == "1":
            controller.move(50, 0)
        elif choice == "2":
            controller.move(-50, 0)
        elif choice == "3":
            controller.move(0, 50)
        elif choice == "4":
            controller.move(0, -50)
        elif choice == "5":
            controller.move_large(300, 200)
        elif choice == "6":
            controller.click_left()
            time.sleep(0.05)
            controller.release()
        elif choice == "7":
            controller.release()
        elif choice == "8":
            controller.get_status()
        elif choice == "q":
            break

    controller.disconnect()
    print("测试结束")
