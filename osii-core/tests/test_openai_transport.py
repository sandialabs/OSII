import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
import requests

from osii.openai_settings import parse_openai_settings
from osii.openai_transport import ModelRequestLimit, request_openai

ENDPOINT = "https://models.example.test/v1"


def provider_response(status=200, payload=None, headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload or {}).encode()
    response.headers.update(headers or {})
    return response


def test_advanced_chat_controls_preserve_task_budget_and_schema():
    settings = parse_openai_settings({
        "organization": "org-42", "project": "proj-42", "read_timeout_seconds": 11,
        "chat": {
            "max_output_tokens": 200, "token_parameter": "max_completion_tokens", "temperature": 0,
            "reasoning_effort": "low", "store": False,
            "extra_json": '{"stop":["END"],"logprobs":true}',
        },
    })
    seen = {}

    def send(url, **kwargs):
        seen.update(url=url, **kwargs)
        return provider_response()

    payload = {"model": "writer", "messages": [{"role": "user", "content": "Test"}],
               "max_tokens": 350, "response_format": {"type": "json_object"}}
    request_openai(send, ENDPOINT, "/chat/completions", payload=payload, headers={}, timeout=(3, 60), advanced=settings)
    assert seen["json"] == {
        "model": "writer", "messages": payload["messages"], "max_completion_tokens": 200,
        "response_format": {"type": "json_object"}, "temperature": 0,
        "reasoning_effort": "low", "store": False, "stop": ["END"], "logprobs": True,
    }
    assert seen["headers"] == {"OpenAI-Organization": "org-42", "OpenAI-Project": "proj-42"}
    assert seen["timeout"] == (3, 11)
    assert payload["max_tokens"] == 350


@pytest.mark.parametrize("extra", ['{"model":"override"}', '{"stream":true}', '[]', '{"a":NaN}'])
def test_additional_json_cannot_change_the_request_contract(extra):
    with pytest.raises(ValueError, match="Invalid advanced API settings"):
        parse_openai_settings({"chat": {"extra_json": extra}})


def test_quota_shared_between_processes_and_endpoints_are_independent(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path))
    advanced = {"limits": {"requests_per_minute": 1, "wait_seconds": 0}}
    request_openai(lambda *_a, **_kw: provider_response(), ENDPOINT, "/chat/completions",
                   payload={"model": "writer"}, timeout=10, headers={}, advanced=advanced)
    # Use the same on-disk budget from a fresh process to make sure the Core
    # and bridge also see a shared limit on requests.
    script = """
import sys
from osii.openai_transport import ModelRequestLimit, request_openai
try:
    request_openai(lambda *_a, **_kw: None, sys.argv[1], "/embeddings", payload={"input": ["x"]},
                   headers={}, timeout=10, advanced={"limits": {"requests_per_minute": 1, "wait_seconds": 0}})
except ModelRequestLimit:
    sys.exit(3)
"""
    assert subprocess.run([sys.executable, "-c", script, ENDPOINT], env=dict(os.environ)).returncode == 3
    response = request_openai(lambda *_a, **_kw: provider_response(), "https://other.test/v1", "/embeddings",
                              payload={"input": ["x"]}, timeout=10, headers={}, advanced=advanced)
    assert response.status_code == 200


def test_token_and_concurrent_limits_do_not_send_rejected_requests(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path))
    started, release = Event(), Event()

    def send(*_a, **_kw):
        started.set()
        assert release.wait(5)
        return provider_response()

    advanced = {"limits": {"max_concurrent_requests": 1, "tokens_per_day": 100, "wait_seconds": 0}}

    def request(output):
        return request_openai(send, ENDPOINT, "/chat/completions", payload={"max_tokens": output},
                              headers={}, timeout=10, advanced=advanced)

    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(request, 30)
        try:
            assert started.wait(5)
            with pytest.raises(ModelRequestLimit, match="concurrent-request limit"):
                request(30)
        finally:
            release.set()
        assert pending.result().status_code == 200
    with pytest.raises(ModelRequestLimit, match="above the configured 100 per day"):
        request(100)


def test_retries_retry_after_and_never_retries_exhausted_quota(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path))
    outgoing = iter([provider_response(429, headers={"Retry-After": "0.02"}), provider_response(),
                     provider_response(429, {"error": {"code": "insufficient_quota"}})])
    durations = []

    def send(*_a, **_kw):
        return next(outgoing)

    from osii import openai_transport
    real_sleep = openai_transport.time.sleep

    def sleep(delay):
        durations.append(delay)
        real_sleep(delay)

    monkeypatch.setattr(openai_transport.time, "sleep", sleep)
    advanced = {"limits": {"max_retries": 2, "wait_seconds": 1,
                           "retry_base_seconds": 0.01, "retry_max_seconds": 0.01}}
    assert request_openai(send, ENDPOINT, "/embeddings", payload={"input": ["x"]},
                         headers={}, timeout=10, advanced=advanced).status_code == 200
    assert sum(durations) >= 0.02
    assert request_openai(send, ENDPOINT, "/embeddings", payload={"input": ["x"]},
                         headers={}, timeout=10, advanced=advanced).status_code == 429
