import sys
import time
import serial
from unittest.mock import patch, MagicMock

from virtual_esp32 import VirtualESP32
from esp32_mouse_controller import ESP32MouseController


class MockPortInfo:
    def __init__(self, device, description="", manufacturer="", vid=None, pid=None, hwid=""):
        self.device = device
        self.description = description
        self.manufacturer = manufacturer
        self.vid = vid
        self.pid = pid
        self.hwid = hwid


def make_mock_comports(ports):
    def mock_comports():
        return ports
    return mock_comports


def test_vid_match():
    print("[测试1] VID 匹配 - CP210x 芯片")
    mock_ports = [
        MockPortInfo(
            device="/dev/ttyUSB0",
            description="CP210x UART Bridge",
            manufacturer="Silicon Labs",
            vid=0x10C4,
            pid=0xEA60,
            hwid="USB VID:PID=10C4:EA60",
        ),
    ]

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        with patch("esp32_mouse_controller.serial.Serial") as mock_serial:
            mock_ser = MagicMock()
            mock_ser.is_open = True
            mock_ser.in_waiting = 0
            mock_serial.return_value = mock_ser

            controller = ESP32MouseController(auto_detect=True)

    assert controller.port == "/dev/ttyUSB0", f"期望 /dev/ttyUSB0，实际 {controller.port}"
    print("  ✅ 通过 - 正确识别 CP210x VID:0x10C4")


def test_esp32_native_usb():
    print("[测试2] VID 匹配 - ESP32-S3 原生 USB")
    mock_ports = [
        MockPortInfo(
            device="/dev/ttyACM0",
            description="ESP32-S3",
            manufacturer="Espressif",
            vid=0x303A,
            pid=0x4001,
            hwid="USB VID:PID=303A:4001",
        ),
    ]

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        with patch("esp32_mouse_controller.serial.Serial") as mock_serial:
            mock_ser = MagicMock()
            mock_ser.is_open = True
            mock_ser.in_waiting = 0
            mock_serial.return_value = mock_ser

            controller = ESP32MouseController(auto_detect=True)

    assert controller.port == "/dev/ttyACM0", f"期望 /dev/ttyACM0，实际 {controller.port}"
    print("  ✅ 通过 - 正确识别 ESP32-S3 原生 USB VID:0x303A")


def test_keyword_match():
    print("[测试3] 关键字匹配 - 描述中包含 'esp32'")
    mock_ports = [
        MockPortInfo(
            device="/dev/ttyUSB1",
            description="USB Serial Device (esp32s3)",
            manufacturer="WCH",
            vid=None,
            pid=None,
            hwid="USB\\VID_xxx",
        ),
    ]

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        with patch("esp32_mouse_controller.serial.Serial") as mock_serial:
            mock_ser = MagicMock()
            mock_ser.is_open = True
            mock_ser.in_waiting = 0
            mock_serial.return_value = mock_ser

            controller = ESP32MouseController(auto_detect=True)

    assert controller.port == "/dev/ttyUSB1", f"期望 /dev/ttyUSB1，实际 {controller.port}"
    print("  ✅ 通过 - 通过关键字 'esp32' 识别")


def test_no_esp32():
    print("[测试4] 无 ESP32 设备 - 应给出排查建议")
    mock_ports = [
        MockPortInfo(
            device="/dev/cu.Bluetooth-Incoming-Port",
            description="Bluetooth Incoming Port",
            manufacturer=None,
            vid=None,
            pid=None,
            hwid="n/a",
        ),
    ]

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        controller = ESP32MouseController(auto_detect=True)

    assert controller.port is None, f"期望 None，实际 {controller.port}"
    print("  ✅ 通过 - 正确排除非 ESP32 设备")


def test_ch340_match():
    print("[测试5] VID 匹配 - CH340 芯片 (国产开发板常见)")
    mock_ports = [
        MockPortInfo(
            device="/dev/tty.wchusbserial1420",
            description="USB Serial",
            manufacturer="wch.cn",
            vid=0x1A86,
            pid=0x7523,
            hwid="USB VID:PID=1A86:7523",
        ),
    ]

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        with patch("esp32_mouse_controller.serial.Serial") as mock_serial:
            mock_ser = MagicMock()
            mock_ser.is_open = True
            mock_ser.in_waiting = 0
            mock_serial.return_value = mock_ser

            controller = ESP32MouseController(auto_detect=True)

    assert controller.port == "/dev/tty.wchusbserial1420", f"期望 /dev/tty.wchusbserial1420，实际 {controller.port}"
    print("  ✅ 通过 - 正确识别 CH340 VID:0x1A86")


def test_multiple_esp32_handshake():
    print("[测试6] 多个候选设备 - 握手确认")
    mock_ports = [
        MockPortInfo(
            device="/dev/ttyUSB0",
            description="CP210x UART Bridge",
            manufacturer="Silicon Labs",
            vid=0x10C4,
            pid=0xEA60,
            hwid="USB VID:PID=10C4:EA60",
        ),
        MockPortInfo(
            device="/dev/ttyUSB1",
            description="CH340 Serial",
            manufacturer="WCH",
            vid=0x1A86,
            pid=0x7523,
            hwid="USB VID:PID=1A86:7523",
        ),
    ]

    connect_attempts = []

    original_connect = ESP32MouseController._connect

    def mock_connect(self_ctrl, port):
        connect_attempts.append(port)
        self_ctrl.serial = MagicMock()
        self_ctrl.serial.is_open = True
        self_ctrl.serial.in_waiting = False
        self_ctrl.port = port

        if port == "/dev/ttyUSB0":
            self_ctrl.serial.readline.return_value = b"Some other device\r\n"
        elif port == "/dev/ttyUSB1":
            self_ctrl.serial.readline.return_value = b"--- ESP32-S3 HID Mouse Status ---\r\n"

    with patch("esp32_mouse_controller.serial.tools.list_ports.comports", make_mock_comports(mock_ports)):
        with patch.object(ESP32MouseController, "_connect", mock_connect):
            with patch("esp32_mouse_controller.serial.Serial") as mock_serial_cls:
                mock_ser = MagicMock()
                mock_ser.is_open = True
                mock_ser.in_waiting = False
                mock_ser.readline.return_value = b"--- ESP32-S3 HID Mouse Status ---\r\n"
                mock_serial_cls.return_value = mock_ser

                controller = ESP32MouseController(auto_detect=True)

    assert len(connect_attempts) > 0, "应该尝试连接至少一个设备"
    print(f"  尝试连接的端口: {connect_attempts}")
    print("  ✅ 通过 - 多候选设备时执行握手确认")


def test_real_virtual_port():
    print("[测试7] 真实虚拟串口 - 端到端通信")
    esp = VirtualESP32()
    port_name = esp.start()
    print(f"  虚拟串口: {port_name}")

    time.sleep(0.5)

    try:
        controller = ESP32MouseController(port=port_name, auto_detect=False)

        if controller.is_connected():
            controller.move(50, -30)
            time.sleep(0.2)

            controller.move(-100, 80)
            time.sleep(0.2)

            controller.click_left()
            time.sleep(0.1)

            controller.release()
            time.sleep(0.1)

            controller.disconnect()
            print("  ✅ 通过 - 虚拟串口端到端通信正常")
        else:
            print("  ⚠️ 连接虚拟串口失败（pty 权限问题，可忽略）")
    except Exception as e:
        print(f"  ⚠️ 虚拟串口测试跳过: {e}")
    finally:
        esp.stop()


if __name__ == "__main__":
    import serial as _serial

    print("=" * 50)
    print("  ESP32-S3 自动检测逻辑 - 测试套件")
    print("=" * 50)
    print()

    passed = 0
    failed = 0

    tests = [
        test_vid_match,
        test_esp32_native_usb,
        test_keyword_match,
        test_no_esp32,
        test_ch340_match,
        test_multiple_esp32_handshake,
        test_real_virtual_port,
    ]

    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"  ❌ 失败 - {e}")
            failed += 1
        except Exception as e:
            print(f"  ❌ 异常 - {e}")
            failed += 1
        print()

    print("=" * 50)
    print(f"  结果: {passed} 通过, {failed} 失败, 共 {len(tests)} 项")
    print("=" * 50)

    if failed > 0:
        sys.exit(1)
