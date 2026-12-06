"""Offer the existing Z0 Phone app launcher in GNOME Shell search."""
import sys

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import Gio, GLib


SERVICE = "org.z0os.PhoneSearch"
OBJECT = "/org/z0os/PhoneSearch"
INTERFACE = "org.gnome.Shell.SearchProvider2"
RUNNER = "org.z0os.PhoneRunner"
RUNNER_INTERFACE = "org.kde.krunner1"


def phone_query(terms):
    words = " ".join(terms).strip().split(maxsplit=1)
    if not words:
        return None
    prefix = words[0].casefold()
    suffix = words[1] if len(words) > 1 else ""
    if prefix == "phmirror" and not suffix:
        return "phmirror"
    if prefix in {"kdeconnect", "ph", "phone"}:
        return f"ph {suffix}".rstrip()
    return None


def runner_interface(bus):
    return dbus.Interface(bus.get_object(RUNNER, "/runner", introspect=False), RUNNER_INTERFACE)


class PhoneSearch(dbus.service.Object):
    def __init__(self, name, bus):
        super().__init__(name, OBJECT)
        self.bus = bus
        self.metas = {}

    def match(self, query, reply, error):
        try:
            runner_interface(self.bus).Match(query, reply_handler=reply, error_handler=error, timeout=5)
        except dbus.DBusException as exc:
            error(exc)

    def search(self, terms, reply, error):
        query = phone_query(terms)
        if query is None:
            reply([])
            return

        def matched(matches):
            identifiers = []
            for identifier, label, icon, _category, _rank, details in matches:
                identifiers.append(identifier)
                serialized = Gio.ThemedIcon.new(str(icon)).serialize()
                kind, names = serialized.unpack()
                self.metas[identifier] = {
                    "id": identifier, "name": label, "description": details.get("subtext", ""),
                    "icon": dbus.Struct((kind, dbus.Array(names, signature="s", variant_level=1)), signature="sv"),
                }
            reply(identifiers)

        self.match(query, matched, error)

    @dbus.service.method(INTERFACE, in_signature="as", out_signature="as", async_callbacks=("reply", "error"))
    def GetInitialResultSet(self, terms, reply, error):
        self.search(terms, reply, error)

    @dbus.service.method(INTERFACE, in_signature="asas", out_signature="as", async_callbacks=("reply", "error"))
    def GetSubsearchResultSet(self, previous, terms, reply, error):
        self.search(terms, reply, error)

    @dbus.service.method(INTERFACE, in_signature="as", out_signature="aa{sv}")
    def GetResultMetas(self, identifiers):
        return [self.metas[identifier] for identifier in identifiers if identifier in self.metas]

    @dbus.service.method(INTERFACE, in_signature="sasu", async_callbacks=("reply", "error"))
    def ActivateResult(self, identifier, terms, timestamp, reply, error):
        if phone_query(terms) is None or identifier not in self.metas:
            reply()
            return
        runner_interface(self.bus).Run(identifier, "", reply_handler=reply, error_handler=error, timeout=5)

    @dbus.service.method(INTERFACE, in_signature="asu", async_callbacks=("reply", "error"))
    def LaunchSearch(self, terms, timestamp, reply, error):
        query = phone_query(terms)
        if query is None:
            reply()
            return

        def launch_first(matches):
            if matches:
                runner_interface(self.bus).Run(matches[0][0], "", reply_handler=reply, error_handler=error, timeout=5)
            else:
                reply()

        self.match(query, launch_first, error)


def main():
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    if sys.argv[1:] == ["--mirror"]:
        runner_interface(bus).Run("mirror", "")
        return
    name = dbus.service.BusName(SERVICE, bus=bus, do_not_queue=True)
    provider = PhoneSearch(name, bus)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
