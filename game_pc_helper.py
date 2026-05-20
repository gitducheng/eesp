import socket
import time
import json
import sys


DEFAULT_MAC_IP = "192.168.1.100"
DEFAULT_PORT = 9999
REPORT_INTERVAL = 0.016


def get_mac_address():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "0.0.0.0"


def run_helper(mac_ip=None, port=None):
    try:
        from pynput import mouse
    except ImportError:
        print("需要安装 pynput: pip install pynput")
        sys.exit(1)

    if mac_ip is None:
        mac_ip = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MAC_IP
    if port is None:
        port = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_PORT

    local_ip = get_mac_address()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    addr = (mac_ip, port)

    print("=" * 50)
    print("  游戏端鼠标点击上报工具")
    print("=" * 50)
    print()
    print(f"本机 IP: {local_ip}")
    print(f"目标 Mac: {mac_ip}:{port}")
    print()
    print("左键按下/松开事件将通过 UDP 上报给 Mac")
    print("按 Ctrl+C 退出")
    print()

    def send_event(event_type, button="left"):
        msg = json.dumps({
            "type": event_type,
            "button": button,
            "ts": time.time(),
            "src": local_ip,
        })
        try:
            sock.sendto(msg.encode("utf-8"), addr)
        except Exception as e:
            print(f"发送失败: {e}")

    def on_press(x, y, button, pressed):
        if button == mouse.Button.left:
            event = "press" if pressed else "release"
            send_event(event, "left")
        elif button == mouse.Button.right:
            event = "press" if pressed else "release"
            send_event(event, "right")

    listener = mouse.Listener(on_click=on_press)
    listener.start()

    try:
        while listener.is_alive():
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        listener.stop()
        sock.close()
        print("\n已停止")


if __name__ == "__main__":
    run_helper()
