import pytest

from lp.core.config import ConfigError, axxon_rtsp_url, load_cameras
from lp.core.redact import redact

ENV = {"AXXON_HOST": "10.1.2.3", "AXXON_SERVER_NAME": "STORE-SRV", "AXXON_USER": "viewer", "AXXON_PASSWORD": "p@ss/w:rd"}


@pytest.fixture
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AXXON_RTSP_PORT", raising=False)
    monkeypatch.delenv("AXXON_RTSP_MODE", raising=False)


def test_url_format_and_quoting(env):
    url = axxon_rtsp_url(22, "main")
    assert url == "rtsp://viewer:p%40ss%2Fw%3Ard@10.1.2.3:554/hosts/STORE-SRV/DeviceIpint.22/SourceEndpoint.video:0:0"
    assert axxon_rtsp_url(1).endswith("SourceEndpoint.video:0:1")  # sub stream by default
    assert "p%40ss" not in redact(url) and "viewer" not in redact(url)


def test_missing_env_is_clear_error(monkeypatch):
    monkeypatch.delenv("AXXON_HOST", raising=False)
    with pytest.raises(ConfigError, match="AXXON_HOST"):
        axxon_rtsp_url(1)


def write(tmp_path, text):
    (tmp_path / "config").mkdir()
    p = tmp_path / "config" / "cameras.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_load_cameras(env, tmp_path, monkeypatch):
    monkeypatch.setenv("CAM_X", "rtsp://a:b@h/x")
    p = write(tmp_path, """
defaults: {stream: sub}
cameras:
  - {id: cam01, device: 1, name: "כניסה", role: entrance}
  - {id: camx, url_env: CAM_X, role: checkout}
  - {id: f, file: data/v.mp4, role: other}
  - {id: cam09, device: 9, role: shelf, enabled: false}
""")
    cams = load_cameras(p)
    assert [c.id for c in cams] == ["cam01", "camx", "f"]
    assert cams[0].name == "כניסה" and cams[0].url.endswith("video:0:1")
    assert cams[2].is_file and cams[2].url == str(tmp_path / "data" / "v.mp4")
    assert "rtsp://" not in repr(cams[0]) and "viewer" not in repr(cams[0])  # url is excluded from repr
    assert len(load_cameras(p, only_enabled=False)) == 4


@pytest.mark.parametrize("entry,msg", [
    ("{id: a, role: entrance}", "exactly one"),
    ("{id: a, device: 1, file: x.mp4, role: entrance}", "exactly one"),
    ("{id: a, device: 1, role: thief}", "unknown role"),
    ("{id: off, device: 1, role: shelf}", "must be text"),
])
def test_bad_entries(env, tmp_path, entry, msg):
    p = write(tmp_path, f"cameras:\n  - {entry}\n")
    with pytest.raises(ConfigError, match=msg):
        load_cameras(p)


def test_duplicate_ids(env, tmp_path):
    p = write(tmp_path, "cameras:\n  - {id: a, device: 1, role: shelf}\n  - {id: a, device: 2, role: shelf}\n")
    with pytest.raises(ConfigError, match="duplicate"):
        load_cameras(p)


def test_only_ids_skips_cameras_with_missing_env(env, tmp_path, monkeypatch):
    monkeypatch.delenv("NOT_SET", raising=False)
    p = write(tmp_path, "cameras:\n  - {id: a, device: 1, role: shelf}\n  - {id: b, url_env: NOT_SET, role: shelf}\n")
    assert [c.id for c in load_cameras(p, only_ids={"a"})] == ["a"]
    with pytest.raises(ConfigError, match="NOT_SET"):
        load_cameras(p)
    with pytest.raises(ConfigError, match="unknown camera ids"):
        load_cameras(p, only_ids={"zzz"})


def test_http_tunnel_mode(env, tmp_path, monkeypatch):
    monkeypatch.setenv("AXXON_RTSP_MODE", "http")
    monkeypatch.setenv("AXXON_WEB_PORT", "82")
    assert axxon_rtsp_url(22).startswith("rtsp://viewer:p%40ss%2Fw%3Ard@10.1.2.3:82/rtspproxy/hosts/STORE-SRV/DeviceIpint.22/")
    p = write(tmp_path, "cameras:\n  - {id: a, device: 1, role: shelf}\n")
    assert load_cameras(p)[0].rtsp_transport == "http"
    monkeypatch.setenv("AXXON_RTSP_MODE", "carrier-pigeon")
    with pytest.raises(ConfigError, match="AXXON_RTSP_MODE"):
        axxon_rtsp_url(1)
