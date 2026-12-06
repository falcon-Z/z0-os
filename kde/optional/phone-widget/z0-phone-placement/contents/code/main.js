function placeWindow(window, left) {
    if (!window || window.deleted || !window.moveable || window.fullScreen) {
        return;
    }

    // MaximizeArea is this monitor's usable area, excluding panels.
    const area = workspace.clientArea(KWin.MaximizeArea, window);
    const frame = window.frameGeometry;
    const scale = Math.min(1, area.width / frame.width, area.height / frame.height);
    const width = Math.floor(frame.width * scale);
    const height = Math.floor(frame.height * scale);
    window.frameGeometry = {
        x: left ? area.x : area.x + area.width - width,
        y: area.y + Math.floor((area.height - height) / 2),
        width,
        height
    };
}

workspace.windowAdded.connect(window => {
    const appId = window.resourceClass.toString().toLowerCase();
    const left = appId === "org.z0os.phone.left";
    if (!window.normalWindow || (!left && appId !== "org.z0os.phone.right")) {
        return;
    }

    // SDL can send a final centering request just after the X11 window maps.
    const timer = new QTimer();
    timer.singleShot = true;
    timer.interval = 50;
    timer.timeout.connect(() => placeWindow(window, left));
    timer.start();
});
