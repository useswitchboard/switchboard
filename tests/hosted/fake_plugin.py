"""A plugin for tests (CLOUD_PLUGINS=fake_plugin): it records what every hook got, and answers under /fake/."""
import json

INBOUND, OUTBOUND, EVENTS = [], [], []
API = []


def setup(api):
    API[:] = [api]
    api.on_inbound(lambda bot_id, app, update: INBOUND.append((bot_id, app, update)))
    api.on_outbound(lambda bot_id, app, method, params, result: OUTBOUND.append((bot_id, app, method, params, result)))
    api.on_event(lambda bot_id, kind, data: EVENTS.append((bot_id, kind, data)))

    def route(req):
        if req["path"] == "/fake/bots": return 200, {"Content-Type": "application/json"}, json.dumps(api.bots()).encode()
        if req["path"] == "/fake/profile": return 200, {"Content-Type": "application/json"}, json.dumps(
            {k: (v if k == "name" else v is not None) for k, v in api.bot_profile("3001").items()}).encode()
        if req["path"] == "/fake/groups": return 200, {"Content-Type": "application/json"}, json.dumps(
            {"groups": api.bot_groups("3001"), "owner": api.chat_info("3001", "52")}).encode()
        if req["path"] == "/fake/echo": return 200, {"Content-Type": "text/plain"}, req["body"]
        if req["path"] == "/fake/boom": raise RuntimeError("boom")
        return 404, {}, b"no"
    api.route("/fake/", route)
