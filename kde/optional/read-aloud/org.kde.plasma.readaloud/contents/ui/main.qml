pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasmoid
import org.kde.plasma.workspace.dbus as DBus

PlasmoidItem {
    id: root

    readonly property string serviceName: "org.kde.PlasmaReadAloud"
    readonly property string objectPath: "/PlasmaReadAloud"
    readonly property string phase: reader.properties.Phase ?? ""
    readonly property string savedVoice: reader.properties.VoiceId ?? ""
    readonly property real rate: reader.properties.Rate ?? 1.2
    readonly property var voices: JSON.parse(reader.properties.Voices ?? "[]")
    readonly property bool ready: phase !== ""
    readonly property bool previewing: phase === "preparing preview" || phase === "previewing"
    readonly property bool reading: ready && phase !== "idle" && !previewing
    readonly property bool paused: phase === "paused"
    readonly property bool canControlPlayback: paused || phase === "speaking" || phase === "preparing audio"
    readonly property string readingError: reader.properties.ReadingError ?? ""
    readonly property string statusText: {
        switch (phase) {
        case "idle": return readingError || i18n("Ready to read")
        case "finding text": return i18n("Finding text…")
        case "recognizing text": return i18n("Recognizing text…")
        case "preparing audio": return i18n("Getting ready to read…")
        case "speaking": return i18n("Reading aloud")
        case "paused": return i18n("Paused")
        case "announcing status": return i18n("Couldn’t read this text")
        case "preparing preview": return i18n("Preparing preview…")
        case "previewing": return i18n("Playing preview")
        default: return i18n("Read Aloud is unavailable.")
        }
    }
    property string requestError: ""

    Plasmoid.icon: Qt.resolvedUrl("../icons/plasma-read-aloud.svg").toString()
    Plasmoid.status: PlasmaCore.Types.ActiveStatus
    toolTipMainText: Plasmoid.title
    toolTipSubText: statusText

    DBus.DBusServiceWatcher {
        id: serviceWatcher
        watchedService: root.serviceName
    }

    DBus.Properties {
        id: reader
        service: serviceWatcher.registered ? root.serviceName : ""
        path: root.objectPath
        iface: root.serviceName
    }

    function callReader(method, args, finished = () => {}) {
        requestError = ""
        DBus.SessionBus.asyncCall({
            service: serviceName,
            path: objectPath,
            iface: serviceName,
            member: method,
            arguments: args
        }, () => finished(), reply => {
            root.requestError = reply.error.message;
            finished();
        });
    }

    fullRepresentation: PlasmaExtras.Representation {
        id: popup

        property string pendingVoice: ""
        readonly property bool showShortcut: root.phase === "idle" && !root.readingError

        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.preferredWidth: Kirigami.Units.gridUnit * 21
        Layout.minimumHeight: controls.implicitHeight + Kirigami.Units.largeSpacing * 2
            + (heading.visible ? heading.implicitHeight : 0)
        Layout.preferredHeight: Layout.minimumHeight

        header: PlasmaExtras.PlasmoidHeading {
            id: heading
            visible: !(Plasmoid.containmentDisplayHints & PlasmaCore.Types.ContainmentDrawsPlasmoidHeading)
            leftPadding: Kirigami.Units.largeSpacing
            rightPadding: Kirigami.Units.largeSpacing

            contentItem: PlasmaExtras.Heading {
                level: 1
                text: Plasmoid.title
                elide: Text.ElideRight
            }
        }

        contentItem: Item {
            ColumnLayout {
                id: controls
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: Kirigami.Units.largeSpacing
                spacing: Kirigami.Units.largeSpacing

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing

                    PlasmaComponents.Label {
                        Layout.fillWidth: true
                        text: popup.showShortcut
                            ? i18n("Read at the pointer with %1 by default.", i18n("Ctrl+Alt+R"))
                            : root.statusText
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: root.reading

                        PlaybackButton {
                            text: i18n("Previous sentence")
                            icon.name: "media-skip-backward"
                            enabled: reader.properties.CanGoBack === true
                            onClicked: root.callReader("PreviousSentence", [])
                        }

                        PlaybackButton {
                            text: root.paused ? i18n("Resume reading") : i18n("Pause reading")
                            icon.name: root.paused ? "media-playback-start" : "media-playback-pause"
                            flat: false
                            enabled: root.canControlPlayback
                            onClicked: root.callReader("TogglePause", [])
                        }

                        PlaybackButton {
                            text: i18n("Next sentence")
                            icon.name: "media-skip-forward"
                            enabled: reader.properties.CanGoForward === true
                            onClicked: root.callReader("NextSentence", [])
                        }

                        PlaybackButton {
                            text: i18n("Stop reading")
                            icon.name: "media-playback-stop"
                            onClicked: root.callReader("Stop", [])
                        }
                    }
                }

                Kirigami.Separator {
                    Layout.fillWidth: true
                    visible: root.ready
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    visible: root.ready
                    spacing: Kirigami.Units.smallSpacing

                    PlasmaComponents.Label {
                        text: i18n("Voice")
                    }

                    RowLayout {
                        Layout.fillWidth: true

                        PlasmaComponents.ComboBox {
                            id: voicePicker

                            implicitWidth: Kirigami.Units.gridUnit * 12
                            implicitHeight: previewButton.implicitHeight
                            Layout.fillWidth: true
                            visible: root.voices.length > 1
                            enabled: !root.previewing && !popup.pendingVoice
                            model: root.voices
                            textRole: "label"
                            valueRole: "id"
                            currentValue: popup.pendingVoice || root.savedVoice
                            Accessible.name: i18n("Voice")
                            Accessible.onPressAction: voicePicker.popup.open()
                            onActivated: index => {
                                const voice = root.voices[index].id;
                                if (voice !== root.savedVoice) {
                                    popup.pendingVoice = voice;
                                    root.callReader("SetVoice", [voice], () => {
                                        popup.pendingVoice = "";
                                    });
                                }
                            }
                        }

                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            visible: root.voices.length === 1
                            text: root.voices[0]?.label ?? ""
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }

                        PlasmaComponents.Button {
                            id: previewButton

                            visible: !root.reading
                            text: root.previewing ? i18n("Stop") : i18n("Preview")
                            Accessible.name: root.previewing ? i18n("Stop voice preview") : i18n("Preview voice")
                            enabled: root.previewing || (!!root.savedVoice && !popup.pendingVoice)
                            onClicked: {
                                if (root.previewing) {
                                    root.callReader("Stop", []);
                                } else {
                                    root.callReader("PreviewVoice", [root.savedVoice]);
                                }
                            }
                        }
                    }

                    PlasmaComponents.Label {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: reader.properties.PreviewError ?? ""
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: Kirigami.Theme.negativeTextColor
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    visible: root.ready
                    spacing: Kirigami.Units.smallSpacing

                    RowLayout {
                        Layout.fillWidth: true

                        PlasmaComponents.Label {
                            Layout.fillWidth: true
                            text: i18n("Speed")
                        }

                        PlasmaComponents.Label {
                            text: i18n("%1×", speed.value.toFixed(2))
                        }
                    }

                    PlasmaComponents.Slider {
                        id: speed

                        Layout.fillWidth: true
                        from: 0.5
                        to: 2.0
                        stepSize: 0.05
                        value: root.rate
                        Accessible.name: i18n("Speech speed")
                        Accessible.onDecreaseAction: {
                            speed.decrease();
                            rateDelay.restart();
                        }
                        Accessible.onIncreaseAction: {
                            speed.increase();
                            rateDelay.restart();
                        }
                        onMoved: rateDelay.restart()

                        Timer {
                            id: rateDelay
                            interval: 120
                            onTriggered: root.callReader("SetRate", [speed.value])
                        }
                    }
                }

                PlasmaComponents.Label {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: root.requestError
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: Kirigami.Theme.negativeTextColor
                }
            }
        }
    }

    component PlaybackButton: PlasmaComponents.Button {
        Layout.fillWidth: true
        display: PlasmaComponents.Button.IconOnly
        flat: true
        Accessible.name: text
        QQC.ToolTip.text: text
        QQC.ToolTip.visible: hovered || visualFocus
        QQC.ToolTip.delay: Kirigami.Units.toolTipDelay
    }
}
