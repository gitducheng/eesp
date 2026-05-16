import os
import pty
import select
import threading
import time


class VirtualESP32:
    def __init__(self):
        self.master_fd, self.slave_fd = pty.openpty()
        self.slave_name = os.ttyname(self.slave_fd)
        self.running = False
        self.thread = None
        self.led_state = False
        self.mouse_active = False

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self.slave_name

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        os.close(self.master_fd)
        os.close(self.slave_fd)

    def _run(self):
        buffer = ""

        welcome = "ESP32-S3 HID Mouse Ready\r\nCommands: M<dx>,<dy> | C<buttons> | R | S | H\r\n"
        os.write(self.master_fd, welcome.encode())

        while self.running:
            try:
                r, _, _ = select.select([self.master_fd], [], [], 0.1)
                if r:
                    data = os.read(self.master_fd, 64).decode("utf-8", errors="ignore")
                    buffer += data

                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        line = line.strip()
                        if line:
                            response = self._process(line)
                            os.write(self.master_fd, (response + "\r\n").encode())
            except OSError:
                break

    def _process(self, cmd):
        if cmd.startswith("M"):
            return self._handle_move(cmd)
        elif cmd.startswith("C"):
            return self._handle_click(cmd)
        elif cmd == "R":
            self.mouse_active = False
            return "OK:RELEASE"
        elif cmd == "S":
            return self._handle_status()
        elif cmd == "H":
            return "--- ESP32-S3 HID Mouse Commands ---"
        else:
            return f"ERR:UNKNOWN:{cmd}"

    def _handle_move(self, cmd):
        try:
            parts = cmd[1:].split(",")
            dx, dy = int(parts[0]), int(parts[1])
            dx = max(-127, min(127, dx))
            dy = max(-127, min(127, dy))
            self.mouse_active = True
            self.led_state = True
            return f"OK:MOVE:{dx},{dy}"
        except (ValueError, IndexError):
            return f"ERR:PARSE:{cmd}"

    def _handle_click(self, cmd):
        try:
            buttons = int(cmd[1:]) if len(cmd) > 1 else 0
            if buttons & 0x01:
                return "OK:LEFT_PRESS"
            elif buttons & 0x02:
                return "OK:RIGHT_PRESS"
            elif buttons & 0x04:
                return "OK:MIDDLE_PRESS"
            else:
                return "OK:RELEASE"
        except ValueError:
            return f"ERR:PARSE:{cmd}"

    def _handle_status(self):
        lines = [
            "--- ESP32-S3 HID Mouse Status ---",
            f"Active: {'YES' if self.mouse_active else 'NO'}",
            "Serial Baud: 115200",
            "Ready",
        ]
        return "\r\n".join(lines)


if __name__ == "__main__":
    print("虚拟 ESP32-S3 串口模拟器")
    print("=" * 40)

    esp = VirtualESP32()
    port = esp.start()
    print(f"虚拟串口已创建: {port}")
    print()
    print("在另一个终端中运行:")
    print(f'  python esp32_mouse_controller.py --port {port}')
    print()
    print("或运行自动检测测试:")
    print(f"  python test_esp32_detect.py")
    print()
    print("按 Ctrl+C 退出")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass

    esp.stop()
    print("\n模拟器已停止")
