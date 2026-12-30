from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request

import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("osii_dev_stack", ROOT / "scripts" / "dev_stack.py")
assert SPEC and SPEC.loader
DEV_STACK = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = DEV_STACK
SPEC.loader.exec_module(DEV_STACK)


STARTUP_TRUST_KEYS = (
    "UV_SYSTEM_CERTS", "UV_NATIVE_TLS", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE", "PIP_CERT", "NODE_EXTRA_CA_CERTS",
)


@pytest.fixture
def trust_startup(tmp_path):
    checkout = tmp_path / "fresh checkout"
    checkout.mkdir()
    shutil.copyfile(ROOT / "Makefile", checkout / "Makefile")
    (checkout / "scripts").mkdir()
    shutil.copyfile(ROOT / "scripts/osii.ps1", checkout / "scripts/osii.ps1")
    bundle = tmp_path / "corporate # roots.crt"
    bundle.write_text("-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----\n")
    # The stub observes the first uv process without selecting/installing Python.
    stub = tmp_path / "uv-stub.py"
    stub.write_text("import os, json\n"
                    f"print(json.dumps({{key: os.getenv(key) for key in {STARTUP_TRUST_KEYS!r}}}))\n")
    uv = tmp_path / ("uv.cmd" if os.name == "nt" else "uv")
    if os.name == "nt":
        uv.write_text(f'@"{sys.executable}" "{stub}"\r\n')
    else:
        uv.write_text(f"#!{sys.executable}\n" + stub.read_text())
        uv.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in STARTUP_TRUST_KEYS}
    env["PATH"] = str(tmp_path) + os.pathsep + env["PATH"]
    return checkout, bundle, uv, env


def invoke_trust_startup(fixture, launcher, *, env=None, env_file=None):
    checkout, _, uv, original_env = fixture
    if launcher == "make":
        executable = shutil.which("make")
        if not executable:
            pytest.skip("Make is not installed")
        command = [executable, "dev", f"UV={shlex.quote(str(uv))}"]
        if env_file is not None:
            command.append(f"ENV_FILE={env_file}")
    else:
        executable = shutil.which("pwsh") or shutil.which("powershell")
        if not executable:
            pytest.skip("PowerShell is not installed")
        command = [executable, "-NoProfile", "-File", str(checkout / "scripts/osii.ps1"), "dev", "-DryRun"]
        if env_file is not None:
            command.extend(["-EnvFile", env_file])
    return subprocess.run(command, cwd=checkout, env=env or original_env,
                          text=True, capture_output=True)


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_trust_is_loaded_before_the_first_uv_invocation(trust_startup, launcher):
    checkout, bundle, _, _ = trust_startup
    (checkout / ".env").write_text(
        f'  export   SSL_CERT_FILE = "{bundle}" # IT bundle\r\n'
        f"REQUESTS_CA_BUNDLE='{bundle}'\r\n"
        f'NODE_EXTRA_CA_CERTS="{bundle}"\r\n'
        'UV_SYSTEM_CERTS=false\r\nUV_SYSTEM_CERTS=true # use OS trust\r\n'
        'UNRELATED=$(touch must-not-execute)\r\n', encoding="utf-8")
    result = invoke_trust_startup(trust_startup, launcher)
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values["SSL_CERT_FILE"] == str(bundle)
    assert values["REQUESTS_CA_BUNDLE"] == str(bundle)
    assert values["NODE_EXTRA_CA_CERTS"] == str(bundle)
    assert values["UV_SYSTEM_CERTS"] == "true"
    assert not (checkout / "must-not-execute").exists()


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_startup_trust_preserves_shell_overrides(trust_startup, launcher):
    checkout, _, _, env = trust_startup
    (checkout / ".env").write_text('UV_SYSTEM_CERTS=true\nSSL_CERT_FILE="missing.crt"\n')
    env.update(UV_SYSTEM_CERTS="false", SSL_CERT_FILE="")
    result = invoke_trust_startup(trust_startup, launcher)
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values["UV_SYSTEM_CERTS"] == "false"
    assert not values["SSL_CERT_FILE"]


@pytest.mark.parametrize("launcher", ["make", "powershell"])
@pytest.mark.parametrize("contents", [None, "not a PEM certificate"])
def test_bad_ca_bundle_fails_before_uv(trust_startup, launcher, contents):
    checkout, bundle, _, _ = trust_startup
    if contents is None:
        bundle.unlink()
    else:
        bundle.write_text(contents)
    (checkout / ".env").write_text(f'SSL_CERT_FILE="{bundle}"\n')
    result = invoke_trust_startup(trust_startup, launcher)
    assert result.returncode != 0
    assert "PEM CA bundle" in result.stderr
    assert not result.stdout.strip()


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_startup_without_dotenv_still_works(trust_startup, launcher):
    result = invoke_trust_startup(trust_startup, launcher)
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values.pop("UV_SYSTEM_CERTS") == "true"
    assert not any(values.values())


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_selected_profile_supplies_early_trust(trust_startup, launcher):
    checkout, bundle, _, _ = trust_startup
    (checkout / ".env").write_text('SSL_CERT_FILE="must-not-use-this.crt"\n')
    profile = checkout / ".env corporate"
    profile.write_text(f'UV_SYSTEM_CERTS=true\nSSL_CERT_FILE="{bundle}"\n')
    result = invoke_trust_startup(trust_startup, launcher, env_file=profile.name)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["SSL_CERT_FILE"] == str(bundle)


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_missing_selected_profile_fails_before_uv(trust_startup, launcher):
    result = invoke_trust_startup(trust_startup, launcher, env_file=".env.missing")
    assert result.returncode != 0
    assert "Startup env file not found" in result.stderr
    assert not result.stdout.strip()


@pytest.mark.parametrize("launcher", ["make", "powershell"])
def test_unclosed_certificate_setting_is_actionable(trust_startup, launcher):
    checkout, _, _, _ = trust_startup
    (checkout / ".env").write_text('UV_SYSTEM_CERTS="\n')
    result = invoke_trust_startup(trust_startup, launcher)
    assert result.returncode != 0
    assert "UV_SYSTEM_CERTS" in result.stderr
    assert not result.stdout.strip()


def test_powershell_reloads_trust_settings_without_polluting_the_shell(trust_startup):
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if not powershell:
        pytest.skip("PowerShell is not installed")
    checkout, _, _, env = trust_startup
    (checkout / ".env").write_text("UV_SYSTEM_CERTS=true\n")
    result = subprocess.run([
        powershell, "-NoProfile", "-Command",
        "$ErrorActionPreference = 'Stop'; "
        "& ./scripts/osii.ps1 dev -DryRun; "
        "if (Test-Path Env:UV_SYSTEM_CERTS) { throw 'Trust settings leaked' }; "
        "Set-Content .env 'UV_SYSTEM_CERTS=false'; "
        "& ./scripts/osii.ps1 dev -DryRun",
    ], cwd=checkout, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert [json.loads(line)["UV_SYSTEM_CERTS"] for line in result.stdout.splitlines()] == ["true", "false"]


def test_supervisor_http_requires_private_token(tmp_path):
    supervisor = DEV_STACK.CapabilitySupervisor(
        services=[],
        env={},
        uv="uv",
        token="private-token",
    )
    supervisor.start_http(0)
    assert supervisor.server is not None
    port = supervisor.server.server_address[1]
    try:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/services"):
                raise AssertionError("unauthenticated request unexpectedly succeeded")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/services",
            headers={"Authorization": "Bearer private-token"},
        )
        with urllib.request.urlopen(request) as response:
            payload = json.load(response)
        assert payload["services"] == []  # No implicit Apache Tika service.
    finally:
        supervisor.close()


def test_supervisor_rejects_unknown_services_and_actions():
    supervisor = DEV_STACK.CapabilitySupervisor(
        services=DEV_STACK.processor_module_services("uv", {"OSII_START_PROCESSOR_MODULES": "false"}),
        env={},
        uv="uv",
        token="private-token",
    )
    try:
        supervisor.action("arbitrary-command", "start")
        raise AssertionError("unknown service unexpectedly accepted")
    except KeyError:
        pass
    try:
        supervisor.action("banyan", "run-shell")
        raise AssertionError("unknown action unexpectedly accepted")
    except ValueError:
        pass


def test_service_plan_uses_nested_components_without_concurrent_uv_sync():
    services = DEV_STACK.service_commands(
        "uv",
        "npm",
        {
            "OSII_API_PORT": "8511",
            "OSII_DASHBOARD_PORT": "5173",
            "OSII_ENABLE_MCP": "true",  # Legacy settings cannot restart the separate tool.
            "OSII_EMBEDDINGS_PORT": "8085",
        },
        core_only=False,
    )

    by_name = {service.name: service for service in services}
    assert "mcp" not in by_name
    assert by_name["api"].working_directory == ROOT / "osii-core"
    assert by_name["extractor"].working_directory == (
        ROOT / "osii-core" / "services" / "local-extractor"
    )
    assert by_name["ocr"].working_directory == (
        ROOT / "osii-core" / "services" / "local-tesseract"
    )
    assert by_name["ocr"].port == 8080
    for service in services:
        if service.command[0] == "uv" and service.start_automatically:
            assert "--no-sync" in service.command
    assert by_name["readable-wiki"].start_automatically is True
    assert by_name["readable-wiki"].working_directory == (
        ROOT / "osii-processor-modules" / "llm-wiki-enrichers"
    )
    assert by_name["concept-entity-wiki"].port == 8100
    assert "tesseract-opencv" not in by_name
    assert by_name["csv-extractor"].port == 8097
    assert by_name["collection-table"].port == 8098
    assert by_name["structured-evidence"].port == 8115
    assert by_name["banyan"].port == 8101
    assert by_name["banyan"].working_directory == ROOT / "osii-processor-modules" / "banyan"
    assert "banyan_extract.integrations.osii_extractor:app" in by_name["banyan"].command
    environments = {dict(service.environment)["UV_PROJECT_ENVIRONMENT"]
                    for service in services if service.working_directory.is_relative_to(ROOT / "osii-processor-modules")}
    assert by_name["semantic-evidence"].port == 8116
    assert len(environments) == len({
        service.working_directory for service in services
        if service.working_directory.is_relative_to(ROOT / "osii-processor-modules")
    })
    assert "tika" not in by_name
    assert str(ROOT / "osii-env") not in environments


def test_toolbox_opt_out_retains_manual_controls_and_core_only_omits_services():
    env = {"OSII_START_PROCESSOR_MODULES": "false"}
    services = DEV_STACK.service_commands("uv", "npm", env, core_only=False)
    tools = [s for s in services if s.working_directory.is_relative_to(ROOT / "osii-processor-modules")]
    assert tools and all(not s.start_automatically for s in tools)
    assert all("--no-sync" not in s.command for s in tools)
    core = DEV_STACK.service_commands("uv", "npm", {}, core_only=True)
    assert {s.name for s in core} == {"api", "worker", "dashboard"}
    by_name = {s.name: s for s in core}
    assert "osii.main:app" in by_name["api"].command
    assert "osii.worker.main" in by_name["worker"].command
    assert "--target-type" in by_name["worker"].command
    assert "inventory-worker" not in by_name


def test_toolbox_environment_registers_custom_ports_without_changing_routes(monkeypatch, tmp_path):
    (tmp_path / "source").mkdir()
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setenv("OSII_SOURCE_DIR", str(tmp_path / "source"))
    monkeypatch.setenv("OSII_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OSII_START_PROCESSOR_MODULES", "true")
    monkeypatch.setenv("OSII_TESSERACT_OPENCV_PORT", "18081")
    monkeypatch.setenv("OSII_ENABLE_TESSERACT_OPENCV", "true")
    monkeypatch.setenv("OSII_BANYAN_PORT", "18101")
    monkeypatch.setenv("OSII_PROCESSORS", "http://processor.test:9999")
    env = DEV_STACK.build_environment(core_only=False)
    urls = env["OSII_PROCESSORS"].split(",")
    assert "http://127.0.0.1:18081" not in urls
    assert "http://127.0.0.1:8081" not in urls
    assert "http://127.0.0.1:8097" in urls
    assert "http://127.0.0.1:8098" in urls
    assert "http://127.0.0.1:18101" in urls
    assert "http://processor.test:9999" in urls
    assert env["OSII_DEFAULT_EXTRACTOR"] == "local.native-text"
    monkeypatch.setenv("OSII_START_PROCESSOR_MODULES", "false")
    assert "http://127.0.0.1:18101" in DEV_STACK.build_environment(False)["OSII_PROCESSORS"].split(",")


@pytest.mark.parametrize("enabled, core_only", [(True, False), (False, False), (True, True)])
def test_toolbox_dependencies_prepare_once_per_isolated_environment(monkeypatch, tmp_path, enabled, core_only):
    manifests = list((ROOT / "osii-processor-modules").glob("*/processor-module.toml"))
    expected = sum(
        any(item.get("enabled_by_default", True) for item in tomllib.loads(path.read_text())["processors"])
        for path in manifests
    ) if enabled and not core_only else 0
    for manifest in manifests:
        target = tmp_path / "osii-processor-modules" / manifest.parent.name
        target.mkdir(parents=True)
        shutil.copyfile(manifest, target / manifest.name)
        (target / "pyproject.toml").write_text('[project]\nname="fixture"\nversion="0.1.0"\n')
    dashboard = tmp_path / "osii-dashboard" / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "package-lock.json").write_text("{}")
    (dashboard / "node_modules").mkdir()
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", tmp_path)
    calls = []
    monkeypatch.setattr(DEV_STACK.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    env = {"UV_PROJECT_ENVIRONMENT": str(tmp_path / "osii-env"), "OSII_START_PROCESSOR_MODULES": str(enabled)}
    DEV_STACK.prepare_dependencies("uv", "npm", env, core_only=core_only)
    tool_calls = [(cmd, kw) for cmd, kw in calls if kw["cwd"].is_relative_to(tmp_path / "osii-processor-modules")]
    assert len(tool_calls) == expected
    assert len({kw["env"]["UV_PROJECT_ENVIRONMENT"] for _, kw in tool_calls}) == expected
    assert all(kw["env"]["UV_PROJECT_ENVIRONMENT"] != env["UV_PROJECT_ENVIRONMENT"] for _, kw in tool_calls)


def test_host_environment_uses_shared_python_default(monkeypatch):
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.delenv("OSII_PYTHON_VERSION", raising=False)
    env = DEV_STACK.build_environment(core_only=True)
    assert env["UV_PYTHON"] == "3.12"

    monkeypatch.setenv("OSII_PYTHON_VERSION", "3.13")
    env = DEV_STACK.build_environment(core_only=True)
    assert env["UV_PYTHON"] == "3.13"


@pytest.mark.parametrize("backend",["sidecar","postgres"])
def test_optional_postgres_dependency_setup_and_private_core_environment(monkeypatch,tmp_path,backend):
    dashboard=tmp_path/"osii-dashboard/dashboard"
    dashboard.mkdir(parents=True);(dashboard/"package-lock.json").write_text("{}")
    (dashboard/"node_modules").mkdir()
    monkeypatch.setattr(DEV_STACK,"REPOSITORY_ROOT",tmp_path)
    calls=[]
    monkeypatch.setattr(DEV_STACK.subprocess,"run",lambda command,**kw:calls.append(command))
    env={"OSII_STORAGE_BACKEND":backend,"DATABASE_URL":"postgresql://private:secret@host/library","UV_PROJECT_ENVIRONMENT":str(tmp_path/"osii-env")}
    DEV_STACK.prepare_dependencies("uv","npm",env,core_only=True)
    assert ("postgres" in calls[0])==(backend=="postgres")
    for name in ("api","worker","inventory-worker","dashboard","readable-wiki","extractor","model-bridge"):
        service=DEV_STACK.Service(name,("python",),tmp_path,0)
        child=DEV_STACK.service_environment(service,env)
        assert ("DATABASE_URL" in child)==(name in {"api","worker"})
    assert env["DATABASE_URL"].startswith("postgresql://private")


def test_shared_drive_environment_keeps_artifacts_in_separate_local_root(monkeypatch, tmp_path):
    source = tmp_path / "mounted-share"
    source.mkdir()
    runtime = tmp_path / "local-runtime"
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setenv("OSII_SOURCE_DIR", str(source))
    monkeypatch.setenv("OSII_RUNTIME_DIR", str(runtime))
    profile_config = tmp_path / "profiles" / "development" / "deployment"
    monkeypatch.setenv("OSII_CONFIG_DIR_HOST", str(profile_config))
    monkeypatch.delenv("OSII_CONFIG_DIR", raising=False)
    monkeypatch.setenv("OSII_SOURCE_KIND", "shared")
    monkeypatch.delenv("OSII_ROOT", raising=False)
    monkeypatch.delenv("UPLOAD_ORIGINALS_ROOT", raising=False)

    env = DEV_STACK.build_environment(core_only=True)

    assert env["SHARED_VOLUME_ROOT"] == str(source.resolve())
    assert env["OSII_ROOT"] == str((runtime / ".osii").resolve())
    assert env["OSII_INVENTORY_DB"] == str((runtime / ".osii" / "state" / "inventory.sqlite3").resolve())
    assert env["UPLOAD_ORIGINALS_ROOT"] == str((runtime / "uploads").resolve())
    assert env["OSII_SOURCE_KIND"] == "shared"
    assert env["OSII_CONFIG_DIR"] == str(profile_config.resolve())
    assert env["OSII_ENV_FILE"] == str(profile_config.resolve() / "secrets.env")
    assert not (source / ".osii").exists()


def test_shared_drive_environment_opens_saved_library_with_missing_source(monkeypatch, tmp_path, capsys):
    source = tmp_path / "offline-share"
    runtime = tmp_path / "local-runtime"
    store = runtime / ".osii"
    store.mkdir(parents=True)
    artifact = store / "root.synth.txt"
    artifact.write_text("saved library summary")
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setenv("OSII_SOURCE_DIR", str(source))
    monkeypatch.setenv("OSII_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("OSII_ROOT", str(store))

    env = DEV_STACK.build_environment(core_only=True)

    assert env["SHARED_VOLUME_ROOT"] == str(source)
    assert env["OSII_ROOT"] == str(store)
    assert "Documents folder is unavailable" in capsys.readouterr().out
    assert artifact.read_text() == "saved library summary"
    assert not source.exists()

    monkeypatch.setenv("UPLOAD_ORIGINALS_ROOT", str(source / "uploads"))
    with pytest.raises(RuntimeError, match="outside the unavailable source"):
        DEV_STACK.build_environment(core_only=True)
    assert not source.exists()


def test_inventory_database_is_checkout_relative_and_outside_source(monkeypatch, tmp_path):
    checkout = tmp_path / "checkout"
    source = checkout / "documents"
    source.mkdir(parents=True)
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", checkout)
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setenv("OSII_SOURCE_DIR", str(source))
    monkeypatch.setenv("OSII_RUNTIME_DIR", str(checkout / "runtime"))
    monkeypatch.setenv("OSII_VOLUME_DB", "./previous-inventory.sqlite3")
    monkeypatch.delenv("OSII_INVENTORY_DB", raising=False)
    assert DEV_STACK.build_environment(True)["OSII_INVENTORY_DB"] == str(checkout / "previous-inventory.sqlite3")
    monkeypatch.setenv("OSII_INVENTORY_DB", str(source / "unsafe.sqlite3"))
    with pytest.raises(RuntimeError, match="outside the read-only source"):
        DEV_STACK.build_environment(True)
    assert not (source / "unsafe.sqlite3").exists()


@pytest.mark.parametrize("wrapper_default", [False, True])
def test_development_configuration_stays_in_checkout_and_imports_once(monkeypatch, tmp_path, wrapper_default):
    checkout = tmp_path / "checkout"
    source = checkout / "osii-data" / "source"
    source.mkdir(parents=True)
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", checkout)
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setattr(DEV_STACK.Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(DEV_STACK.sys, "platform", "darwin")
    for name in ("OSII_CONFIG_DIR", "OSII_CONFIG_DIR_HOST", "OSII_RUNTIME_DIR", "OSII_SOURCE_DIR", "OSII_ROOT", "UPLOAD_ORIGINALS_ROOT"):
        monkeypatch.delenv(name, raising=False)
    if wrapper_default:
        monkeypatch.setenv("OSII_CONFIG_DIR_HOST", "./osii-data/config")
    previous = tmp_path / "home" / "Library" / "Application Support" / "org.osii.launcher" / "profiles" / "development" / "deployment"
    previous.mkdir(parents=True)
    (previous / "models.toml").write_text('version = 1\n', encoding="utf-8")
    (previous / "secrets.env").write_text('TEST_KEY="test-value"\n', encoding="utf-8")

    env = DEV_STACK.build_environment(core_only=True)

    destination = checkout / "osii-data" / "config"
    assert env["OSII_CONFIG_DIR"] == str(destination)
    assert env["OSII_ENV_FILE"] == str(destination / "secrets.env")
    assert (destination / "secrets.env").read_text() == (previous / "secrets.env").read_text()
    if DEV_STACK.os.name != "nt":
        assert (destination / "secrets.env").stat().st_mode & 0o777 == 0o600
    (destination / "models.toml").write_text('version = 2\n', encoding="utf-8")
    DEV_STACK.build_environment(core_only=True)
    assert (destination / "models.toml").read_text() == 'version = 2\n'
    assert (previous / "models.toml").read_text() == 'version = 1\n'


def test_relative_configuration_override_is_checkout_relative(monkeypatch, tmp_path):
    checkout = tmp_path / "checkout"
    (checkout / "osii-data" / "source").mkdir(parents=True)
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", checkout)
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _path: {})
    monkeypatch.setenv("OSII_CONFIG_DIR", "custom-config")
    for name in ("OSII_RUNTIME_DIR", "OSII_SOURCE_DIR", "OSII_ROOT", "UPLOAD_ORIGINALS_ROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    env = DEV_STACK.build_environment(core_only=True)

    assert env["OSII_CONFIG_DIR"] == str(checkout / "custom-config")


def test_startup_profile_file_and_explicit_routing_survive_launcher(monkeypatch, tmp_path):
    checkout = tmp_path / "checkout"
    source = checkout / "source"
    source.mkdir(parents=True)
    profile = checkout / ".env.corporate"
    profile.write_text(f'OSII_SOURCE_DIR={source}\nOSII_CHAT_BASE_URL=https://models.test/v1\nOSII_DEFAULT_EXTRACTOR=toolbox.tesseract-opencv\nCHAT_PROVIDER=openai\nCHAT_PROVIDER_CHAIN=openai,extractive\n')
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", checkout)
    monkeypatch.setenv("OSII_STARTUP_ENV", ".env.corporate")
    monkeypatch.setenv("OSII_MODEL_BRIDGE_PORT", "18095")
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    for key in ("OSII_SOURCE_DIR", "OSII_DEFAULT_EXTRACTOR", "CHAT_PROVIDER", "CHAT_PROVIDER_CHAIN", "OSII_INVENTORY_DB", "OSII_VOLUME_DB", "OSII_ROOT", "OSII_RUNTIME_DIR"):
        monkeypatch.delenv(key, raising=False)
    env = DEV_STACK.build_environment(False)
    assert env["SHARED_VOLUME_ROOT"] == str(source)
    assert env["OSII_DEFAULT_EXTRACTOR"] == "toolbox.tesseract-opencv"
    assert env["CHAT_PROVIDER_CHAIN"] == "openai,extractive"
    assert env["OSII_DEFAULT_SYNTHESIZER"] == "openai.synthesizer"
    assert "http://127.0.0.1:18095/openai/synthesizer" in env["OSII_PROCESSORS"]
    assert "http://127.0.0.1:8095/openai/synthesizer" not in env["OSII_PROCESSORS"]
    monkeypatch.setenv("OSII_DEFAULT_EXTRACTOR", "local.native-text")
    assert DEV_STACK.build_environment(False)["OSII_DEFAULT_EXTRACTOR"] == "local.native-text"


def test_default_startup_leaves_chat_selection_to_saved_models(monkeypatch, tmp_path):
    checkout = tmp_path / "checkout"
    source = checkout / "source"
    source.mkdir(parents=True)
    monkeypatch.setattr(DEV_STACK, "REPOSITORY_ROOT", checkout)
    monkeypatch.setattr(DEV_STACK, "load_dotenv", lambda _: {"OSII_SOURCE_DIR": str(source)})
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    for name in ("CHAT_PROVIDER", "CHAT_PROVIDER_CHAIN", "CHAT_MODEL", "OSII_SOURCE_DIR", "OSII_ROOT", "OSII_RUNTIME_DIR", "OSII_INVENTORY_DB", "OSII_VOLUME_DB"):
        monkeypatch.delenv(name, raising=False)
    env = DEV_STACK.build_environment(False)
    assert "CHAT_PROVIDER" not in env
    assert "CHAT_PROVIDER_CHAIN" not in env


def test_public_env_template_is_bootstrap_only_with_optional_current_provider_keys():
    settings = DEV_STACK.load_dotenv(ROOT / ".env.example")
    assert settings['UV_SYSTEM_CERTS'] == 'true'
    assert 'OSII_ENABLE_MCP' not in settings
    assert not any(name.startswith('OSII_INTAKE_') for name in settings)
    assert not any(name.startswith('OSII_ENABLE_') and name != 'OSII_ENABLE_MCP' for name in settings)
    template = (ROOT / '.env.example').read_text()
    assert '# OPENAI_BASE_URL=' in template and '# OSII_CHAT_MODEL=' in template
    assert not ({"CHAT_PROVIDER", "CHAT_PROVIDER_CHAIN", "CHAT_MODEL", "OSII_MODEL_BASE_URL", "OSII_MODEL_API_KEY", "OPENAI_CHAT_MODEL", "OPENAI_SYNTHESIS_MODEL"} & settings.keys())


def test_individual_module_opt_out_skips_environment_and_service(monkeypatch, tmp_path):
    env = {'OSII_ENABLE_BANYAN': 'false', 'OSII_ENABLE_READABLE_WIKI': 'false'}
    services = DEV_STACK.processor_module_services('uv', env)
    assert not {'tika','banyan','readable-wiki'} & {service.name for service in services}
    assert {'concept-entity-wiki','csv-extractor'} <= {service.name for service in services}


def test_legacy_module_startup_flag_remains_compatible():
    assert all(not service.start_automatically for service in DEV_STACK.processor_module_services('uv', {'OSII_START_TOOLBOX': 'false'}))
    assert all(service.start_automatically for service in DEV_STACK.processor_module_services('uv', {'OSII_START_TOOLBOX': 'false', 'OSII_START_PROCESSOR_MODULES': 'true'}))


def test_powershell_default_system_trust(trust_startup):
    result = invoke_trust_startup(trust_startup, "powershell")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["UV_SYSTEM_CERTS"] == "true"


def test_worker_spawn_uses_application_environment(tmp_path):
    # Exercise the same function target and spawn mechanism used by watchfiles,
    # including Windows (where fork is unavailable). No worker loop is started.
    script = tmp_path / "spawn_probe.py"
    # An actual spawn import probe exits by itself, avoiding timing-based assertions.
    script.write_text("""import multiprocessing
import sys

def probe(connection):
    import fastapi, osii.worker, osii.volume.worker
    connection.send(sys.executable)
    connection.close()

if __name__ == '__main__':
    context = multiprocessing.get_context('spawn')
    parent, child = context.Pipe()
    process = context.Process(target=probe, args=(child,))
    process.start()
    try:
        assert parent.poll(30), 'Worker imports failed or timed out'
        assert parent.recv() == sys.executable
        process.join(10)
        assert process.exitcode == 0
    finally:
        if process.is_alive():
            process.terminate()
        process.join()
""")
    result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=50)
    assert result.returncode == 0, result.stderr


def test_runtime_probe_uses_the_services_exact_environment(monkeypatch, tmp_path):
    service = DEV_STACK.Service("extractor", ("uv", "run", "--no-sync", "--package", "osii-local-extractor", "python", "-m", "uvicorn", "app.main:app"), tmp_path, 8092)
    calls = []
    monkeypatch.setattr(DEV_STACK.subprocess, "run", lambda command, **kw: calls.append((command, kw)) or subprocess.CompletedProcess(command, 0, "Python: app-env/python", ""))
    DEV_STACK.verify_python_runtime(service, {"UV_PROJECT_ENVIRONMENT": str(tmp_path / "app-env")})
    command, options = calls[0]
    assert command[:6] == list(service.command[:6])
    assert options["env"]["UV_PROJECT_ENVIRONMENT"] == str(tmp_path / "app-env")
    assert options["cwd"] == tmp_path
    monkeypatch.setattr(DEV_STACK.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, "", "ModuleNotFoundError: No module named fastapi"))
    with pytest.raises(RuntimeError, match="extractor.*dependency check failed"):
        DEV_STACK.verify_python_runtime(service, {})


def test_module_restart_rereads_saved_startup_settings_and_retains_env_precedence(tmp_path, startup_module):
    config = tmp_path / 'config'
    config.mkdir()
    env = {'OSII_CONFIG_DIR': str(config), 'OSII_PROCESSOR_MODULES_DIR': str(startup_module)}
    service = next(s for s in DEV_STACK.processor_module_services('uv', env) if s.name == 'example-cache')
    assert DEV_STACK.service_environment(service, env)['EXAMPLE_CACHE_PORT'] == '9998'
    # Legacy filename is readable before Core has performed the copy.
    (config / 'tools.toml').write_text('[processor_startup.example-cache]\nEXAMPLE_CACHE_ENABLED=false\nEXAMPLE_CACHE_PORT=19998\n')
    first = DEV_STACK.service_environment(service, env)
    assert first['EXAMPLE_CACHE_ENABLED'] == 'false' and first['EXAMPLE_CACHE_PORT'] == '19998'
    (config / 'processors.toml').write_text('[processor_startup.example-cache]\nEXAMPLE_CACHE_ENABLED=true\nEXAMPLE_CACHE_PORT=29998\n')
    second = DEV_STACK.service_environment(service, env)
    assert second['EXAMPLE_CACHE_ENABLED'] == 'true' and second['EXAMPLE_CACHE_PORT'] == '29998'
    assert DEV_STACK.service_environment(service, {**env, 'EXAMPLE_CACHE_PORT': '39998'})['EXAMPLE_CACHE_PORT'] == '39998'
