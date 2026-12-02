import base64
import json
from pathlib import Path

from jobflow.helper import install

# A fixed RSA-2048 SPKI (public key only). EXPECTED_ID was derived once, independently of the
# Python code, in PowerShell: SHA256 of the DER, first 32 hex chars, each hex digit 0-f -> a-p.
FIXED_TEST_KEY = (
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0dwlzD3NcvgfD9egJQv1ci3KVLAwVl3Vi4cTSmOVWnoBptlAtlkJ31QIgDf9"
    "zZO18L+z9eWupkZEsHq2HM2pcFLz13nQQMJMUifYlpJx69PffpGAE0i4orGlw/KJe5acy1ZfswzmuEocLC6R8B4IyKvPKQVBRtKMECpG"
    "GxPos7uO9anWe/VJgbUfxtqBIFDB5u72gaTeuwPKrrx4kfi0/gZSXpWQbiu57pkynUZ3x07A+Q8XmvvnfNdYX8ph9g92yowx0DqCq77s"
    "ggtn3guSeqe+JWEevre9btwkPe1klTW2cekVVGSpDuRp3oDrvthJqClu2gM8q9/ACIBO8fR86QIDAQAB"
)
EXPECTED_ID = "iinbakpcfmejgnliijmhefokchgdhohb"


def test_extension_id_known_vector():
    der = base64.b64decode(FIXED_TEST_KEY)
    got = install.extension_id(der)
    assert got == EXPECTED_ID
    assert len(got) == 32 and set(got) <= set("abcdefghijklmnop")


def test_install_writes_manifest_cmd_and_registry(tmp_path):
    writes = []
    r = install.install(tmp_path, FIXED_TEST_KEY, write_registry=lambda k, v: writes.append((k, v)))
    m = json.loads(Path(r["manifest"]).read_text())
    assert r["extension_id"] == EXPECTED_ID
    assert m["allowed_origins"] == [f"chrome-extension://{EXPECTED_ID}/"] and m["type"] == "stdio"
    assert m["name"] == "com.jobcopilot.helper"
    assert writes == [(r"Software\Google\Chrome\NativeMessagingHosts\com.jobcopilot.helper", r["manifest"])]
    cmd = Path(m["path"]).read_text()
    assert "JOBFLOW_HOME" in cmd and "-m jobflow.helper" in cmd and str(tmp_path) in cmd
    assert Path(r["manifest"]).parent == tmp_path / "data" / "native-host"


def test_install_writes_absolute_paths_for_a_relative_home(tmp_path, monkeypatch):
    """Chrome starts the host from its own folder: JOBFLOW_HOME and the manifest path must not be relative."""
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path)
    r = install.install(Path("work"), FIXED_TEST_KEY, write_registry=lambda k, v: None)
    home = (tmp_path / "work").resolve()
    assert Path(r["manifest"]).is_absolute() and Path(r["manifest"]) == home / "data" / "native-host" / Path(r["manifest"]).name
    m = json.loads(Path(r["manifest"]).read_text())
    assert Path(m["path"]).is_absolute()
    assert f'set "JOBFLOW_HOME={home}"' in Path(m["path"]).read_text()
