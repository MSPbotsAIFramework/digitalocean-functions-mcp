"""Per-tool wording and flags for the generated DigitalOcean Functions tools (read by generated.py)."""

NEVER_SERVED = ()
UNTESTED = True
DROP_FIELDS = ("key", "password")  # the namespace object carries its auth key as `key`
SECRET_TOOLS = {
    "digitalocean_functions_access_key_create": (
        "The response carries the new key's secret, which DigitalOcean shows only once at creation; "
        "copy it now, it cannot be read again."
    ),
}
EFFECTS = {
    "digitalocean_functions_create_namespace": "Creates a new namespace in the given region. Can be undone by deleting the namespace.",
    "digitalocean_functions_delete_namespace": (
        "Permanently deletes the namespace with all its packages, functions and triggers. Cannot be undone "
        "(only activation metadata is kept by DigitalOcean)."
    ),
    "digitalocean_functions_create_trigger": "Creates a trigger for a function in the namespace. Can be undone by deleting the trigger.",
    "digitalocean_functions_update_trigger": (
        "Changes is_enabled and/or scheduled_details of the trigger. Can be undone by sending the old values again "
        "(read them first with digitalocean_functions_get_trigger)."
    ),
    "digitalocean_functions_delete_trigger": "Permanently deletes the trigger. Cannot be undone; it can be created again with the same settings.",
    "digitalocean_functions_access_key_create": (
        "Creates a new access key for the namespace (a credential for calling its functions). "
        "Can be undone by deleting the key."
    ),
    "digitalocean_functions_access_key_update": "Renames the access key. Can be undone by sending the old name again.",
    "digitalocean_functions_access_key_delete": (
        "Permanently deletes the access key; anything using it loses access at once. Cannot be undone: "
        "a new key has a new secret."
    ),
    "digitalocean_functions_list_namespaces": "Returns every namespace of the account with its region, label and API host.",
    "digitalocean_functions_get_namespace": "Returns one namespace with its region, label and API host.",
    "digitalocean_functions_access_key_list": "Returns the namespace's access keys (id, name, expiry); key secrets are never returned.",
}


def shape(op, args, data):
    """The generic secret-name filter would drop the `access_keys` / `access_key` wrappers (their rows carry no secret): rename them."""
    if op["name"] not in ("digitalocean_functions_access_key_list", "digitalocean_functions_access_key_update") or not isinstance(data, dict):
        return None
    from . import generated

    renamed = {("items" if k == "access_keys" else "item" if k == "access_key" else k): v for k, v in data.items()}
    return generated.render(renamed, frozenset(a["py"] for a in op["params"]))
