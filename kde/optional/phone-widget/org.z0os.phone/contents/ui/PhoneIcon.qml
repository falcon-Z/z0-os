import QtQuick

Item {
    id: icon

    required property string connection
    required property bool checking
    required property color foreground
    required property color positive
    required property color neutral

    implicitWidth: 24
    implicitHeight: 24

    Rectangle {
        id: handset
        anchors.centerIn: parent
        height: Math.max(0, Math.floor(Math.min(parent.height, parent.width, 28)))
        width: 2 * Math.round(height * 0.35)
        radius: width * 0.22
        color: "transparent"
        border.color: icon.foreground
        border.width: 2
        antialiasing: true

        Rectangle {
            id: home
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 4
            width: 2 * Math.round(parent.width * 0.18)
            height: 2
            radius: 1
            color: icon.foreground
        }

        // Center the mark within the display above the home indicator.
        Canvas {
            anchors.fill: parent
            readonly property string mode: icon.checking ? "checking" : icon.connection
            readonly property color ink: icon.checking ? icon.neutral
                : (mode === "wifi" || mode === "usb") ? icon.positive : icon.foreground
            onInkChanged: requestPaint()
            onModeChanged: requestPaint()
            onPaint: {
                const ctx = getContext("2d");
                ctx.reset();
                const x = width / 2;
                const y = (handset.border.width + home.y) / 2;
                const unit = width / 16;
                ctx.translate(x, y);
                ctx.scale(unit, unit);
                ctx.strokeStyle = ink;
                ctx.fillStyle = ink;
                ctx.lineWidth = 1.8;
                ctx.lineCap = "round";
                ctx.lineJoin = "round";
                ctx.beginPath();
                if (mode === "checking") {
                    for (const offset of [-3.3, 0, 3.3]) {
                        ctx.moveTo(offset + 1.1, 0);
                        ctx.arc(offset, 0, 1.1, 0, 2 * Math.PI);
                    }
                    ctx.fill();
                } else if (mode === "wifi") {
                    ctx.lineWidth = 1.5;
                    for (const radius of [6.4, 3.65]) {
                        ctx.beginPath();
                        ctx.arc(0, 3, radius, -2.3, -0.84);
                        ctx.stroke();
                    }
                    ctx.beginPath();
                    ctx.arc(0, 2.8, 1.1, 0, 2 * Math.PI);
                    ctx.fill();
                } else if (mode === "usb") {
                    ctx.lineWidth = 1.25;
                    ctx.moveTo(0, 4);
                    ctx.lineTo(0, -3);
                    ctx.moveTo(0, 2);
                    ctx.lineTo(-3.4, 0);
                    ctx.lineTo(-3.4, -1.4);
                    ctx.moveTo(0, 0.5);
                    ctx.lineTo(3.4, -1.4);
                    ctx.lineTo(3.4, -2.5);
                    ctx.stroke();
                    ctx.beginPath();
                    ctx.moveTo(0, -5.5);
                    ctx.lineTo(1.8, -2.5);
                    ctx.lineTo(-1.8, -2.5);
                    ctx.closePath();
                    ctx.fill();
                    ctx.fillRect(2.3, -3.7, 2.2, 2.2);
                    ctx.beginPath();
                    ctx.arc(-3.4, -1.5, 1.15, 0, 2 * Math.PI);
                    ctx.fill();
                    ctx.beginPath();
                    ctx.arc(0, 4, 1.45, 0, 2 * Math.PI);
                    ctx.fill();
                } else {
                    ctx.moveTo(-2.6, -2.6);
                    ctx.lineTo(2.6, 2.6);
                    ctx.moveTo(-2.6, 2.6);
                    ctx.lineTo(2.6, -2.6);
                    ctx.stroke();
                }
            }
        }
    }
}
