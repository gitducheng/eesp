import json
import socket
import threading
import time


class ClickListener:
    def __init__(self, port=9999, timeout=2.0):
        self.port = port
        self.timeout = timeout
        self.running = False
        self.thread = None
        self.sock = None

        self.left_pressed = False
        self.right_pressed = False
        self.last_left_press_time = 0
        self.last_left_release_time = 0
        self.last_event_time = 0

        self.event_count = 0

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

        time.sleep(0.3)

        if self.sock:
            print(f"[点击监听] 已启动，端口: {self.port}")
        else:
            print(f"[点击监听] 启动失败，将使用键盘触发模式")

    def stop(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
        if self.thread:
            self.thread.join(timeout=2)
        print(f"[点击监听] 已停止，共接收 {self.event_count} 个事件")

    def _run(self):
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind(("0.0.0.0", self.port))
            self.sock.settimeout(0.5)
        except Exception as e:
            print(f"[点击监听] 绑定端口失败: {e}")
            self.sock = None
            return

        while self.running:
            try:
                data, addr = self.sock.recvfrom(1024)
                msg = json.loads(data.decode("utf-8"))
                self._handle_event(msg)
            except socket.timeout:
                continue
            except json.JSONDecodeError:
                continue
            except OSError:
                break

    def _handle_event(self, msg):
        event_type = msg.get("type", "")
        button = msg.get("button", "")
        self.last_event_time = time.time()
        self.event_count += 1

        if button == "left":
            if event_type == "press":
                self.left_pressed = True
                self.last_left_press_time = time.time()
            elif event_type == "release":
                self.left_pressed = False
                self.last_left_release_time = time.time()
        elif button == "right":
            if event_type == "press":
                self.right_pressed = True
            elif event_type == "release":
                self.right_pressed = False

    def is_left_pressed(self):
        if self.last_event_time > 0 and time.time() - self.last_event_time > self.timeout:
            self.left_pressed = False
            self.right_pressed = False
        return self.left_pressed

    def is_right_pressed(self):
        if self.last_event_time > 0 and time.time() - self.last_event_time > self.timeout:
            self.left_pressed = False
            self.right_pressed = False
        return self.right_pressed

    def is_connected(self):
        if self.last_event_time == 0:
            return False
        return time.time() - self.last_event_time < self.timeout * 3

    def get_status(self):
        return {
            "left_pressed": self.left_pressed,
            "right_pressed": self.right_pressed,
            "connected": self.is_connected(),
            "events": self.event_count,
        }
