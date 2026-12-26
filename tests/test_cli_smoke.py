from typer.testing import CliRunner

from fathom.cli.app import app


def test_version():
    r = CliRunner().invoke(app, ["--version"])
    assert r.exit_code == 0 and "0.3.0" in r.stdout
