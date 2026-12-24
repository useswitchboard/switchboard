"""A plugin for tests whose hooks raise: the server must not notice."""
CALLS = []


def setup(api):
    def bad(*a):
        CALLS.append(a); raise RuntimeError("a broken plugin")
    api.on_inbound(bad); api.on_outbound(bad); api.on_event(bad)
