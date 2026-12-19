import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const STATUS = {
    checking: 'Checking connection…',
    connecting: 'Connecting…',
    usb: 'Connected over USB',
    wifi: 'Connected over Wi-Fi',
    offline: 'Phone disconnected',
    unavailable: 'Phone launcher unavailable',
};

export default class PhoneExtension extends Extension {
    enable() {
        this._session = new Gio.Cancellable();
        this._apps = [];
        this._visibleApps = [];
        this._connection = 'checking';
        this._recovering = false;
        this._recoverQueued = false;
        this._catalogChecked = false;

        const indicator = new PanelMenu.Button(0, 'Phone');
        this._indicator = indicator;
        this._icon = new St.Icon({icon_name: 'phone-apple-iphone-symbolic', style_class: 'system-status-icon'});
        indicator.add_child(this._icon);
        const menu = indicator.menu;
        menu.box.add_style_class_name('z0-phone-menu');

        const status = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false, style_class: 'z0-phone-status'});
        this._status = new St.Label({x_expand: true});
        status.add_child(this._status);
        this._reconnect = new St.Button({label: 'Reconnect', style_class: 'button', can_focus: true});
        this._reconnect.connect('clicked', () => this._checkPhone(true));
        status.add_child(this._reconnect);
        menu.addMenuItem(status);
        this._mirror = menu.addAction('Mirror phone', () => this._launch('mirror'), 'video-display-symbolic');

        const searchRow = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        this._search = new St.Entry({hint_text: 'Search phone apps', style_class: 'search-entry', x_expand: true, can_focus: true});
        this._search.clutter_text.connect('text-changed', () => this._renderApps());
        this._search.clutter_text.connect('activate', () => {
            const [app] = this._visibleApps;
            if (this._connected && app) {
                this._indicator.menu.close();
                this._launch(app.id);
            }
        });
        searchRow.add_child(this._search);
        menu.addMenuItem(searchRow);

        this._results = new PopupMenu.PopupMenuSection();
        const scroll = new St.ScrollView({
            child: this._results.box,
            style_class: 'z0-phone-apps',
            hscrollbar_policy: St.PolicyType.NEVER,
            overlay_scrollbars: true,
        });
        this._results.actor = scroll;
        scroll._delegate = this._results;
        menu.addMenuItem(this._results);

        menu.connect('open-state-changed', (_menu, open) => {
            if (open) {
                this._catalogChecked = false;
                this._checkPhone();
            } else {
                this._search.set_text('');
            }
        });
        Main.panel.addToStatusArea(this.uuid, indicator);
        this._renderStatus();
        this._checkPhone();
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
            if (menu.isOpen || GLib.get_monotonic_time() - this._lastCheck >= 10 * GLib.USEC_PER_SEC)
                this._checkPhone();
            return GLib.SOURCE_CONTINUE;
        });
    }

    disable() {
        this._session.cancel();
        GLib.Source.remove(this._timer);
        this._indicator.destroy();
        this._session = null;
        this._indicator = null;
        this._status = null;
        this._reconnect = null;
        this._mirror = null;
        this._search = null;
        this._results = null;
        this._icon = null;
        this._probe = null;
    }

    get _connected() {
        return this._connection === 'usb' || this._connection === 'wifi';
    }

    _renderStatus() {
        const status = STATUS[this._recovering ? 'connecting' : this._connection];
        this._status.set_text(status);
        this._indicator.accessible_name = `Phone. ${status}`;
        this._icon.opacity = this._connected || this._recovering ? 255 : 120;
        this._reconnect.visible = !this._connected;
        this._reconnect.reactive = !this._recovering;
        this._reconnect.can_focus = !this._recovering;
        this._mirror.setSensitive(this._connected);
    }

    _renderApps() {
        const terms = this._search.get_text().trim().toLowerCase().split(/\s+/);
        this._visibleApps = this._apps.filter(app => {
            const text = `${app.name} ${app.id}`.toLowerCase();
            return terms.every(term => text.includes(term));
        });
        this._results.removeAll();
        for (const app of this._visibleApps) {
            const item = this._results.addAction(app.name, () => this._launch(app.id));
            item.setSensitive(this._connected);
        }
        if (!this._visibleApps.length && (this._connected || this._apps.length)) {
            const message = this._apps.length ? 'No matches' : 'Loading phone apps…';
            this._results.addMenuItem(new PopupMenu.PopupMenuItem(message, {reactive: false, can_focus: false}));
        }
    }

    _checkPhone(recover = false) {
        if (this._probe) {
            this._recoverQueued ||= recover && !this._recovering;
            return;
        }
        this._lastCheck = GLib.get_monotonic_time();
        this._recovering = recover;
        this._renderStatus();
        const helper = GLib.build_filenamev([GLib.get_user_data_dir(), 'z0-phone', 'phone-status.py']);
        const command = ['/usr/bin/python3', helper];
        if (recover)
            command.push('--recover');
        const session = this._session;
        try {
            this._probe = Gio.Subprocess.new(command, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE);
        } catch (error) {
            this._finishCheck(null);
            console.warn(`Z0 Phone: ${error.message}`);
            return;
        }
        this._probe.communicate_utf8_async(null, session, (process, result) => {
            if (this._session !== session)
                return;
            let status = null;
            try {
                const [, stdout] = process.communicate_utf8_finish(result);
                if (process.get_successful())
                    status = JSON.parse(stdout);
            } catch (error) {
                console.warn(`Z0 Phone: ${error.message}`);
            }
            this._finishCheck(status);
        });
    }

    _finishCheck(status) {
        this._probe = null;
        this._recovering = false;
        const connection = status?.connection ?? 'unavailable';
        const apps = status?.apps ?? [];
        const updateApps = connection !== this._connection || JSON.stringify(apps) !== JSON.stringify(this._apps);
        this._connection = connection;
        this._apps = apps;
        this._renderStatus();
        if (updateApps)
            this._renderApps();
        if (this._recoverQueued) {
            this._recoverQueued = false;
            if (!this._connected)
                this._checkPhone(true);
        }
        if (this._connected && this._indicator.menu.isOpen && !this._catalogChecked) {
            this._catalogChecked = true;
            // Match asks the shared runner to refresh a stale catalog in the background.
            this._callRunner('Match', new GLib.Variant('(s)', ['ph']));
        }
    }

    _launch(id) {
        this._callRunner('Run', new GLib.Variant('(ss)', [id, '']));
    }

    _callRunner(method, args) {
        const session = this._session;
        Gio.DBus.session.call('org.z0os.PhoneRunner', '/runner', 'org.kde.krunner1', method, args,
            null, Gio.DBusCallFlags.NONE, 5000, session, (bus, result) => {
                if (this._session !== session)
                    return;
                try {
                    bus.call_finish(result);
                } catch (error) {
                    Main.notifyError('Phone launcher unavailable', error.message);
                }
            });
    }
}
