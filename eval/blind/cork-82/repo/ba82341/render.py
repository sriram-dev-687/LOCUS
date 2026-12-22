def label(payload):
    return (payload.get("zone") or "local").upper()
