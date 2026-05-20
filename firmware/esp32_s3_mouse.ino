#include <USB.h>
#include <USBHIDMouse.h>

USBHIDMouse Mouse;

#define SERIAL_BAUD 115200
#define CMD_BUFFER_SIZE 64
#define MOVE_STEP_MAX 127

char cmdBuffer[CMD_BUFFER_SIZE];
uint8_t cmdIndex = 0;

bool mouseActive = false;

void setup() {
    Serial.begin(SERIAL_BAUD);

    USB.productName("USB Mouse");
    USB.manufacturerName("ESP32-S3");
    USB.begin();

    Mouse.begin();

    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, LOW);

    Serial.println("ESP32-S3 HID Mouse Ready (Dual USB)");
    Serial.println("USB-OTG: HID Mouse -> Game PC");
    Serial.println("UART0/CH340: Serial Command -> Analysis PC");
    Serial.println("Commands: M<dx>,<dy> | C<buttons> | R | S | H");
}

void loop() {
    while (Serial.available()) {
        char c = Serial.read();

        if (c == '\n' || c == '\r') {
            if (cmdIndex > 0) {
                cmdBuffer[cmdIndex] = '\0';
                processCommand(cmdBuffer);
                cmdIndex = 0;
            }
        } else if (cmdIndex < CMD_BUFFER_SIZE - 1) {
            cmdBuffer[cmdIndex++] = c;
        }
    }
}

void processCommand(const char* cmd) {
    switch (cmd[0]) {
        case 'M':
            handleMove(cmd);
            break;
        case 'C':
            handleClick(cmd);
            break;
        case 'R':
            Mouse.release();
            Serial.println("OK:RELEASE");
            break;
        case 'S':
            printStatus();
            break;
        case 'E':
            handleEvent(cmd);
            break;
        case 'H':
            printHelp();
            break;
        default:
            Serial.print("ERR:UNKNOWN:");
            Serial.println(cmd);
            break;
    }
}

void handleMove(const char* cmd) {
    int dx = 0, dy = 0;

    if (sscanf(cmd + 1, "%d,%d", &dx, &dy) == 2) {
        dx = constrain(dx, -MOVE_STEP_MAX, MOVE_STEP_MAX);
        dy = constrain(dy, -MOVE_STEP_MAX, MOVE_STEP_MAX);

        Mouse.move(dx, dy);

        if (!mouseActive) {
            mouseActive = true;
            digitalWrite(LED_BUILTIN, HIGH);
        }

        Serial.print("OK:MOVE:");
        Serial.print(dx);
        Serial.print(",");
        Serial.println(dy);
    } else {
        Serial.print("ERR:PARSE:");
        Serial.println(cmd);
    }
}

void handleClick(const char* cmd) {
    uint8_t buttons = 0;

    if (strlen(cmd) > 1) {
        buttons = atoi(cmd + 1);
    }

    if (buttons & 0x01) {
        Mouse.press(MOUSE_LEFT);
        Serial.println("OK:LEFT_PRESS");
    } else if (buttons & 0x02) {
        Mouse.press(MOUSE_RIGHT);
        Serial.println("OK:RIGHT_PRESS");
    } else if (buttons & 0x04) {
        Mouse.press(MOUSE_MIDDLE);
        Serial.println("OK:MIDDLE_PRESS");
    } else {
        Mouse.release();
        Serial.println("OK:RELEASE");
    }
}

void printStatus() {
    Serial.println("--- ESP32-S3 HID Mouse Status ---");
    Serial.print("Active: ");
    Serial.println(mouseActive ? "YES" : "NO");
    Serial.print("Serial Baud: ");
    Serial.println(SERIAL_BAUD);
    Serial.println("Mode: Dual USB (OTG=HID, UART0/CH340=Serial)");
    Serial.println("Ready");
}

void handleEvent(const char* cmd) {
    if (strlen(cmd) < 2) {
        Serial.println("ERR:EVENT:NO_DATA");
        return;
    }

    Serial.print("EVT:");
    Serial.println(cmd + 1);
}

void printHelp() {
    Serial.println("--- ESP32-S3 HID Mouse Commands ---");
    Serial.println("M<dx>,<dy>  - Move mouse (dx,dy: -127~127)");
    Serial.println("C<buttons>  - Click (1=LEFT, 2=RIGHT, 4=MIDDLE)");
    Serial.println("R           - Release all buttons");
    Serial.println("E<data>     - Echo event (for future bidirectional use)");
    Serial.println("S           - Print status");
    Serial.println("H           - Print this help");
}
