"""Regression tests for bugs found by auditing the upstream toolkit.

Each test pins a failure that previously crashed the whole update run,
published a broken entry, or produced a traceback instead of a clean error.
"""

import os
import subprocess
import sys

import pytest

from l_toolkit.extract import extract
from l_toolkit.pipeline import render


def shadowsocks(**overrides):
    entry = {
        "type": "shadowsocks",
        "server": "192.0.2.11",
        "server_port": 443,
        "method": "aes-128-gcm",
        "password": "secret",
        "tag": "proxy-1",
    }
    entry.update(overrides)
    return entry


def response(outbounds, locations=None):
    body = {"options": {"outbounds": outbounds}}
    if locations is not None:
        body["outbound_locations"] = locations
    return body


@pytest.mark.parametrize("tag", [["a", "b"], {"a": 1}, 42, None])
def test_a_non_string_tag_does_not_crash_extraction(tag):
    result = extract(response([shadowsocks(tag=tag)], {"proxy-1": {"country_code": "DE"}}))
    assert result.counts["usable"] == 1
    assert result.proxies[0].country_code == ""


@pytest.mark.parametrize(
    "server",
    [":", "1.2.3.4:5", "..", "-", "999.999.999.999", "1.2.3", "a..b", "-bad.example", "bad-.example", "_bad.example"],
)
def test_a_malformed_server_is_skipped_not_fatal(server):
    result = extract(response([shadowsocks(server=server), shadowsocks(server="192.0.2.12")]))
    assert result.counts["usable"] == 1
    assert result.skipped == {"invalid_server:shadowsocks": 1}
    files, _ = render(result, 1)
    assert b"192.0.2.12" in files["sub.txt"]


@pytest.mark.parametrize(
    "server",
    ["192.0.2.11", "2001:db8::1", "proxy.example.com", "proxy.example.com.", "localhost"],
)
def test_a_valid_server_still_passes(server):
    result = extract(response([shadowsocks(server=server)]))
    assert result.counts["usable"] == 1


def test_an_unknown_type_cannot_inject_log_lines():
    result = extract(response([shadowsocks(type="evil\nFAKE LOG LINE"), shadowsocks(type="x" * 5000)]))
    for key in result.skipped:
        assert "\n" not in key
        assert len(key) <= len("unsupported_type:") + 32


def test_place_names_are_sanitised_and_capped():
    locations = {"proxy-1": {"country_code": "DE", "country": "Germany\nINJECT", "city": "x" * 300}}
    result = extract(response([shadowsocks()], locations))
    assert "\n" not in result.proxies[0].country
    assert len(result.proxies[0].city) <= 64


def test_an_implausible_outbound_count_is_refused():
    with pytest.raises(Exception, match="implausible"):
        extract(response([shadowsocks() for _ in range(10001)]))


def run_cli(env_extra, *argv):
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "l_toolkit", *argv],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def test_an_invalid_min_configs_env_is_a_clean_error():
    proc = run_cli({"L_MIN_CONFIGS": "abc"})
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr
    assert "L_MIN_CONFIGS" in proc.stderr


def test_an_invalid_country_is_a_clean_error():
    proc = run_cli({}, "--country", "IRAN!")
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr
