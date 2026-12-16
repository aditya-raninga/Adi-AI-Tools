"""Example connector: copy this file, rename it (for example dropbox_contracts.py), and list its name under
[data] connectors in settings.ini. Contract Guard calls fetch_documents(settings, env) and reviews what it returns.

It must only READ from your system. Return a list of {"title": "...", "text": "..."}; the file name (source) is the connector name.
"""


def fetch_documents(settings, env):
    return []
