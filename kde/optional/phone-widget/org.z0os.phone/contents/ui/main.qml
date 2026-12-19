pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts

import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasma5support as Plasma5Support
import org.kde.plasma.plasmoid
import org.kde.plasma.workspace.dbus as DBus

PlasmoidItem {
    id: root

    readonly property bool inPanel: Plasmoid.formFactor === PlasmaCore.Types.Horizontal
        || Plasmoid.formFactor === PlasmaCore.Types.Vertical
    readonly property bool popupVisible: expanded || !inPanel
    readonly property bool connected: connection === "wifi" || connection === "usb"
    readonly property string statusText: {
        if (connecting) {
            return i18n("Connecting…")
        }
        switch (connection) {
        case "wifi": return i18n("Connected over Wi-Fi")
        case "usb": return i18n("Connected over USB")
        case "offline": return i18n("Phone disconnected")
        case "unavailable": return i18n("Phone launcher unavailable")
        default: return i18n("Checking connection…")
        }
    }
    property string connection: ""
    property string statusCommand: ""
    property bool connecting: false
    property bool recoveryPending: false
    property bool opening: false
    property string actionError: ""
    property var apps: []
    property string windowPlacement: ""
    property bool savingPlacement: false

    toolTipMainText: Plasmoid.title
    toolTipSubText: statusText
    preferredRepresentation: inPanel ? compactRepresentation : fullRepresentation

    function checkConnection(recover) {
        if (statusCommand) {
            recoveryPending = recoveryPending || (recover && !connecting);
            return;
        }
        connecting = recover && !connected;
        const url = Qt.resolvedUrl("../tools/phone-status.py").toString();
        const path = decodeURIComponent(url.slice("file://".length));
        const quotedPath = "'" + path.replace(/'/g, "'\\''") + "'";
        statusCommand = "/usr/bin/python3 " + quotedPath + (recover ? " --recover" : "");
        statusSource.connectSource(statusCommand);
    }

    function callRunner(method, args, onSuccess, onFailure, iface = "org.kde.krunner1") {
        DBus.SessionBus.asyncCall({
            service: "org.z0os.PhoneRunner",
            path: "/runner",
            iface: iface,
            member: method,
            arguments: args
        }, onSuccess, onFailure);
    }

    function setWindowPlacement(placement) {
        if (placement === windowPlacement) {
            return;
        }
        const previous = windowPlacement;
        actionError = "";
        savingPlacement = true;
        windowPlacement = placement;
        callRunner("SetWindowPlacement", [placement], () => {
            savingPlacement = false;
        }, () => {
            windowPlacement = previous;
            savingPlacement = false;
            actionError = i18n("Couldn’t save window placement.");
        }, "org.z0os.PhoneRunner");
    }

    function launch(appId) {
        if (!connected || opening) {
            return;
        }
        opening = true;
        actionError = "";
        callRunner("Run", [appId, ""], () => {
            opening = false;
            expanded = false;
        }, () => {
            opening = false;
            actionError = i18n("Couldn’t open phone.");
        });
    }

    function connectWhenVisible() {
        if (popupVisible) {
            actionError = "";
            checkConnection(true);
            if (!savingPlacement) {
                callRunner("GetWindowPlacement", [], reply => {
                    if (!savingPlacement) {
                        windowPlacement = reply.value;
                    }
                }, () => {}, "org.z0os.PhoneRunner");
            }
        }
    }

    onPopupVisibleChanged: Qt.callLater(connectWhenVisible)
    Component.onCompleted: {
        if (popupVisible) {
            Qt.callLater(connectWhenVisible);
        } else {
            Qt.callLater(() => checkConnection(false));
        }
    }

    Plasma5Support.DataSource {
        id: statusSource
        engine: "executable"
        connectedSources: []

        onNewData: (source, data) => {
            if (source !== root.statusCommand || data["exit code"] === undefined) {
                return;
            }
            disconnectSource(source);
            root.statusCommand = "";
            root.connecting = false;
            if (data["exit code"] === 0 && data.stdout) {
                const status = JSON.parse(data.stdout);
                root.connection = status.connection;
                if (JSON.stringify(root.apps) !== JSON.stringify(status.apps)) {
                    root.apps = status.apps;
                }
            } else {
                root.connection = "unavailable";
            }
            if (root.recoveryPending) {
                root.recoveryPending = false;
                if (root.popupVisible && !root.connected) {
                    root.checkConnection(true);
                    return;
                }
            }
            if (root.connected && root.popupVisible) {
                // Match also asks the existing runner to refresh a stale app cache.
                root.callRunner("Match", ["ph"], () => {}, () => {
                    root.connection = "unavailable";
                });
            }
        }
    }

    Timer {
        interval: root.popupVisible ? 5000 : 10000
        running: true
        repeat: true
        onTriggered: root.checkConnection(false)
    }

    compactRepresentation: PlasmaComponents.ToolButton {
        Accessible.name: Plasmoid.title
        Accessible.description: root.statusText
        onClicked: root.expanded = !root.expanded

        Layout.minimumWidth: Kirigami.Units.iconSizes.medium
        contentItem: Item {
            implicitWidth: Kirigami.Units.iconSizes.medium
            implicitHeight: implicitWidth

            Rectangle {
                id: handset
                anchors.centerIn: parent
                height: Math.max(0, Math.min(parent.height, parent.width, 28))
                width: Math.round(height * 0.68)
                radius: width * 0.22
                color: "transparent"
                border.color: Kirigami.Theme.textColor
                border.width: 2
                antialiasing: true
                readonly property bool checking: root.connecting || root.connection === ""

                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 3
                    width: parent.width * 0.36
                    height: 1.5
                    radius: 1
                    color: handset.border.color
                }

                // Distinct shapes keep the connection state readable without color.
                Text {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: -1
                    visible: !handset.checking
                    text: root.connected ? "✓" : "×"
                    font.pixelSize: Math.max(1, Math.round(handset.width * 0.86))
                    font.bold: true
                    color: root.connected ? Kirigami.Theme.positiveTextColor : handset.border.color
                }
                Row {
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: -1
                    visible: handset.checking
                    spacing: 1
                    Repeater {
                        model: 3
                        Rectangle {
                            width: Math.max(1, Math.floor(handset.width * 0.17))
                            height: width
                            radius: width / 2
                            color: Kirigami.Theme.neutralTextColor
                        }
                    }
                }
            }
        }
    }

    fullRepresentation: ColumnLayout {
        id: popup

        readonly property var filteredApps: {
            const terms = search.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
            return root.apps.filter(app => {
                const searchable = (app.name + " " + app.id).toLowerCase();
                return terms.every(term => searchable.includes(term));
            });
        }

        Layout.minimumWidth: Kirigami.Units.gridUnit * 13
        Layout.preferredWidth: Kirigami.Units.gridUnit * 16
        Layout.minimumHeight: Kirigami.Units.gridUnit * 13
        Layout.preferredHeight: Kirigami.Units.gridUnit * 18
        spacing: Kirigami.Units.smallSpacing

        Connections {
            target: root
            function onExpandedChanged() {
                if (root.expanded) {
                    search.forceActiveFocus();
                } else {
                    search.clear();
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true

            PlasmaComponents.Label {
                Layout.fillWidth: true
                text: root.statusText
                elide: Text.ElideRight
            }

            PlasmaComponents.ToolButton {
                text: i18n("Reconnect")
                icon.name: "view-refresh-symbolic"
                display: PlasmaComponents.ToolButton.IconOnly
                enabled: !root.connected && !root.connecting
                visible: !root.connected
                onClicked: root.checkConnection(true)
            }
        }

        PlasmaComponents.Button {
            Layout.fillWidth: true
            text: i18n("Mirror phone")
            icon.name: "video-display-symbolic"
            enabled: root.connected && !root.opening
            onClicked: root.launch("mirror")
        }

        PlasmaExtras.SearchField {
            id: search
            Layout.fillWidth: true
            placeholderText: i18n("Search apps")
            onAccepted: {
                if (text.trim() && popup.filteredApps.length > 0) {
                    root.launch(popup.filteredApps[0].id);
                }
            }
        }

        PlasmaComponents.ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: appList.count > 0

            ListView {
                id: appList
                clip: true
                model: popup.filteredApps
                onModelChanged: positionViewAtBeginning()

                delegate: PlasmaComponents.ItemDelegate {
                    required property var modelData
                    width: appList.width
                    text: modelData.name
                    enabled: root.connected && !root.opening
                    onClicked: root.launch(modelData.id)
                }
            }
        }

        PlasmaComponents.Label {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: appList.count === 0
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: root.apps.length > 0 ? i18n("No matches")
                : root.connected ? i18n("Loading apps…") : ""
        }

        RowLayout {
            Layout.fillWidth: true

            PlasmaComponents.Label {
                Layout.fillWidth: true
                text: i18n("Window placement")
            }

            PlasmaComponents.ComboBox {
                implicitWidth: Kirigami.Units.gridUnit * 7
                implicitHeight: Kirigami.Units.gridUnit * 1.5
                Accessible.name: i18n("Window placement")
                enabled: root.windowPlacement !== "" && !root.savingPlacement
                textRole: "label"
                valueRole: "mode"
                model: [
                    { label: i18n("Floating"), mode: "floating" },
                    { label: i18n("Dock left"), mode: "left" },
                    { label: i18n("Dock right"), mode: "right" }
                ]
                currentIndex: indexOfValue(root.windowPlacement)
                onActivated: root.setWindowPlacement(currentValue)
            }
        }

        PlasmaComponents.Label {
            Layout.fillWidth: true
            visible: root.actionError !== ""
            text: root.actionError
        }
    }
}
