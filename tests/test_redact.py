import logging

from lp.core.redact import RedactingFilter, redact, register_secret


def test_url_credentials_hidden():
    s = "failed rtsp://admin:S3cret@10.0.0.5:554/hosts/SRV/DeviceIpint.1/SourceEndpoint.video:0:1"
    out = redact(s)
    assert "admin" not in out and "S3cret" not in out
    assert out.startswith("failed rtsp://***@10.0.0.5:554/hosts/SRV")


def test_raw_at_sign_in_password_hidden():
    out = redact("rtsp://user:p@ss@host:554/x")
    assert out == "rtsp://***@host:554/x"


def test_registered_secret_hidden_anywhere():
    register_secret("Zebra-Horse-77")
    assert "Zebra" not in redact("auth failed for password Zebra-Horse-77")


def test_logging_filter(caplog):
    logger = logging.getLogger("t")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO):
        logger.info("opening %s", "rtsp://u:pw123@h/x")
    assert "pw123" not in caplog.text and "rtsp://***@h/x" in caplog.text
