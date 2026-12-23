"""Changes are sent once: an unclear outcome says the change may already have happened and is never retryable.

Covers the hand-written tools (client.py) and the generated tools (generated_client.py); also the plain-text secret tool.
"""
import asyncio
import json
import logging

import httpx
import pytest

from conftest import BASE_URL, TOKEN_A
from digitalocean_functions_mcp.middleware import credential_context
from digitalocean_functions_mcp.tools import generated as G, generated_notes as N
from digitalocean_functions_mcp.generated_client import GeneratedClient
from digitalocean_functions_mcp.tools.generated_ops import OPS
from test_generated import _args, _expected_path, _text, BY
from mcp.server.fastmcp import FastMCP


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def _fast(*a, **k):
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast)


def _patch(monkeypatch, make):
    sent = []

    async def send(client, request, **kw):
        sent.append(request)
        return make(request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return sent


UNCLEAR = {
    "500": lambda: httpx.Response(500, json={"message": "boom"}),
    "503": lambda: httpx.Response(503, text="down"),
    "302": lambda: httpx.Response(302, headers={"Location": "https://elsewhere.example/x"}),
    "empty200": lambda: httpx.Response(200),
    "html200": lambda: httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"}),
}


@pytest.mark.parametrize("kind", sorted(UNCLEAR))
@pytest.mark.parametrize("name", [
    "digitalocean_create_namespace", "digitalocean_delete_namespace", "digitalocean_update_trigger",
    "digitalocean_create_trigger", "digitalocean_delete_trigger", "digitalocean_create_access_key",
    "digitalocean_update_access_key", "digitalocean_delete_access_key",
])
async def test_hand_written_writes_unclear_outcome(tools, monkeypatch, name, kind):
    sent = _patch(monkeypatch, lambda req: UNCLEAR[kind]())
    args = {"namespace_id": "ns1", "trigger_name": "t1", "key_id": "k1", "label": "l", "region": "nyc1", "name": "n",
            "function": "f", "type": "SCHEDULED", "is_enabled": True, "scheduled_details": {"cron": "* * * * *"}}
    import inspect
    fn = tools[name]
    kw = {k: v for k, v in args.items() if k in inspect.signature(fn).parameters}
    with credential_context(TOKEN_A):
        out = json.loads(await fn(**kw))
    assert len(sent) == 1
    assert out["error"]["retryable"] is False
    assert "may already have been carried out" in out["error"]["message"]


async def test_hand_written_write_network_error_sent_once(tools, monkeypatch):
    calls = []

    async def send(client, request, **kw):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_delete_namespace"](namespace_id="ns1"))
    assert len(calls) == 1 and out["error"]["retryable"] is False
    assert "may already have been carried out" in out["error"]["message"]


async def test_hand_written_write_429_exhausted_says_not_done(tools, monkeypatch):
    sent = _patch(monkeypatch, lambda req: httpx.Response(429, json={"message": "slow down"}, headers={"Retry-After": "0"}))
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_delete_namespace"](namespace_id="ns1"))
    assert out["error"]["retryable"] is True and "Nothing was changed" in out["error"]["message"]
    assert len(sent) >= 1


async def test_hand_written_write_4xx_gives_vendor_reason(tools, monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(422, json={"message": "label taken"}))
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_create_namespace"](label="l", region="nyc1"))
    assert out["error"]["code"] == "invalid_argument" and "label taken" in out["error"]["message"]
    assert out["error"]["retryable"] is False


async def test_hand_written_read_non_json_is_an_error_not_a_crash(tools, monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(200, text="<html>"))
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_list_namespaces"]())
    assert out["error"]["code"] == "upstream_error"


def _gen_app():
    app = FastMCP("t")
    G.register(app, lambda: GeneratedClient("tok"), check_grant=lambda n: True, shape=N.shape)
    return app


WRITES = [o for o in OPS if o["cls"] in ("write", "high_risk")]


@pytest.mark.parametrize("kind", sorted(UNCLEAR))
@pytest.mark.parametrize("op", WRITES, ids=lambda o: o["name"])
async def test_generated_writes_unclear_outcome(monkeypatch, op, kind):
    sent = _patch(monkeypatch, lambda req: UNCLEAR[kind]())
    app = _gen_app()
    out = json.loads(_text(await app.call_tool(op["name"], _args(op))))
    assert len(sent) == 1
    assert out["error"]["retryable"] is False and "may already have been carried out" in out["error"]["message"]


async def test_generated_write_204_is_ok(monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(204))
    op = BY["digitalocean_functions_delete_trigger"]
    out = json.loads(_text(await _gen_app().call_tool(op["name"], _args(op))))
    assert out == {"ok": True}


async def test_generated_write_4xx_gives_vendor_reason(monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(409, json={"message": "name already used"}))
    op = BY["digitalocean_functions_access_key_create"]
    out = json.loads(_text(await _gen_app().call_tool(op["name"], _args(op))))
    assert "name already used" in out["error"]["message"] and out["error"]["retryable"] is False


# ---- the one tool that returns a secret ------------------------------------

SECRET = "fn_secret_" + "x" * 2500


async def test_access_key_create_returns_the_secret_whole(monkeypatch, caplog):
    _patch(monkeypatch, lambda req: httpx.Response(201, json={"access_key": {"id": "dof_v1_a", "name": "k", "secret": SECRET}}))
    op = BY["digitalocean_functions_access_key_create"]
    with caplog.at_level(logging.DEBUG):
        text = _text(await _gen_app().call_tool(op["name"], _args(op)))
    assert SECRET in text  # not cut at 600 characters
    assert SECRET not in caplog.text


async def test_secret_tool_description_and_other_tools_withhold(monkeypatch):
    app = _gen_app()
    tool = app._tool_manager.get_tool("digitalocean_functions_access_key_create")
    assert tool.description.startswith("Returns a password / secret in plain text.")
    for name, path_op in (("digitalocean_functions_access_key_list", "access_key_list"),):
        op = BY[name]
        _patch(monkeypatch, lambda req: httpx.Response(200, json={"access_keys": [{"id": "dof_v1_a", "name": "k", "expires_at": None}], "count": 1}))
        assert "dof_v1_a" in _text(await app.call_tool(name, _args(op)))  # a spec-shaped list is returned
        _patch(monkeypatch, lambda req: httpx.Response(200, json={"access_keys": [{"id": "dof_v1_a", "name": "k", "secret": SECRET}], "count": 1}))
        assert SECRET not in _text(await app.call_tool(name, _args(op)))  # a stray secret never leaves a normal tool
    _patch(monkeypatch, lambda req: httpx.Response(200, json={"namespace": {"namespace": "n", "secret": SECRET, "api_key": SECRET}}))
    op = BY["digitalocean_functions_get_namespace"]
    assert SECRET not in _text(await app.call_tool(op["name"], _args(op)))


async def test_key_update_returns_the_key_without_secret(monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(200, json={"access_key": {"id": "dof_v1_a", "name": "renamed"}}))
    op = BY["digitalocean_functions_access_key_update"]
    text = _text(await _gen_app().call_tool(op["name"], _args(op)))
    assert "dof_v1_a" in text and "renamed" in text


@pytest.mark.parametrize("name", ["digitalocean_functions_get_namespace", "digitalocean_functions_list_namespaces", "digitalocean_functions_create_namespace"])
async def test_namespace_key_is_withheld(monkeypatch, name):
    _patch(monkeypatch, lambda req: httpx.Response(200, json={"namespace": {"namespace": "fn-1", "label": "l", "key": "SECRETKEY"}}))
    out = _text(await _gen_app().call_tool(name, _args(BY[name])))
    assert "SECRETKEY" not in out


async def test_hand_written_write_disconnect_is_unknown_outcome(tools, monkeypatch):
    async def send(client, request, **kw):
        raise httpx.RemoteProtocolError("Server disconnected", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_delete_namespace"](namespace_id="ns1"))
    assert out["error"]["retryable"] is False and "may already have been carried out" in out["error"]["message"]


async def test_hand_written_write_huge_retry_after_still_says_not_done(tools, monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(429, json={"message": "x"}, headers={"Retry-After": "9999"}))
    with credential_context(TOKEN_A):
        out = json.loads(await tools["digitalocean_delete_namespace"](namespace_id="ns1"))
    assert out["error"]["retryable"] is True and "Nothing was changed" in out["error"]["message"]
