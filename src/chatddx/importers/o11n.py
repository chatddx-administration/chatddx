import json
import re
import sys
import urllib.parse
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from chatddx.factors.base import Finding
from chatddx.factors.bundle import Registry
from chatddx.factors.engine import (
    FileDigest,
    Hardware,
    LocalEngine,
    LocalModel,
    Runtime,
    check_chat_template,
)
from chatddx.factors.lint import lint
from chatddx.inventory import EndpointSpec, HostSpec, Inventory, broken, check

# Dependency: the report o11n.vllm writes about the vLLM servers on one host
# (Kompismoln/o11n, nixos/vllm-report.py).
REPORT = "o11n.vllm.report/1"

_HOST_ENV = frozenset(
    {
        "CUDA_HOME",
        "CUDA_VISIBLE_DEVICES",
        "HF_HOME",
        "HF_HUB_CACHE",
        "HF_HUB_OFFLINE",
        "TIKTOKEN_ENCODINGS_BASE",
    }
)

# Policy: the interface and address vLLM's workers talk to each other over, which
# change with the host's network and never an answer.
_NETWORK_ENV = frozenset({"GLOO_SOCKET_IFNAME", "NCCL_SOCKET_IFNAME", "VLLM_HOST_IP"})


@dataclass(frozen=True)
class Imported:
    name: str
    server: str
    host: str
    model: LocalModel
    engine: LocalEngine
    bind: str
    location: str
    template: str
    endpoint: EndpointSpec
    findings: tuple[Finding, ...]


def read(source: str) -> tuple[dict[str, Any], str | None]:
    if re.match(r"^https?://", source):
        with urllib.request.urlopen(source, timeout=600) as response:
            data: Any = json.loads(response.read())
        hostname = urllib.parse.urlsplit(source).hostname
    else:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
        data, hostname = json.loads(text), None
    report = cast(dict[str, Any], data) if isinstance(data, dict) else {}
    if report.get("report") != REPORT:
        raise ValueError(f"{source} is not an {REPORT} report")
    return report, hostname


# Accommodating for o11n's report: a part it couldn't gather holds only the error.
def _error(value: object) -> object | None:
    return (
        cast(dict[str, object], value).get("error") if isinstance(value, dict) else None
    )


def _section(server: dict[str, Any], key: str) -> Any:
    if server.get(key) is None:
        raise ValueError(f"the report has no {key}")
    if (error := _error(server[key])) is not None:
        raise ValueError(f"the report has no {key}: {error}")
    return server[key]


def _max_num_seqs(argv: tuple[str, ...]) -> int | None:
    value: str | None = None
    for i, arg in enumerate(argv):
        name, eq, rest = arg.partition("=")
        if name.replace("_", "-") == "--max-num-seqs":
            value = rest if eq else next(iter(argv[i + 1 : i + 2]), None)
    return None if value is None else int(value)


def _url(host: str, port: int) -> str:
    return f"http://{f'[{host}]' if ':' in host else host}:{port}/v1/"


def _template(engine: LocalEngine, template: dict[str, Any]) -> Iterable[Finding]:
    if not template.get("used", True):
        yield Finding(
            level="info",
            code="engine.chat_template_unused",
            message="vLLM renders this model with Harmony and doesn't read the chat "
            + "template, so its hash pins nothing",
            subject=engine.digest,
        )
        if "VLLM_SYSTEM_START_DATE" not in engine.env:
            yield Finding(
                code="engine.harmony_date",
                message="Harmony writes the current date into every prompt; set "
                + "VLLM_SYSTEM_START_DATE in the server's environment to fix it",
                subject=engine.digest,
            )
    elif (text := template.get("text")) is None:
        yield Finding(
            level="info",
            code="engine.chat_template_unread",
            message="the report has no template text, so it wasn't checked",
            subject=engine.digest,
        )
    else:
        yield from check_chat_template(engine, cast(str, text).encode())


def _own(template: dict[str, Any]) -> None:
    own = template.get("model_template")
    if (
        template.get("used", True)
        and isinstance(own, dict)
        and cast(dict[str, Any], own).get("matches") is False
    ):
        raise ValueError(
            f"its chat template {template.get('path')} isn't its model's own at this "
            + f"revision, its {cast(dict[str, Any], own).get('path')}"
        )


def _serving(engine: LocalEngine, server: dict[str, Any]) -> Iterable[Finding]:
    process = cast(dict[str, Any], server.get("process") or {})
    if (error := _error(process)) is not None:
        yield Finding(
            code="endpoint.process",
            message=f"the server's process wasn't seen: {error}",
            subject=engine.digest,
        )
    elif not process.get("running"):
        yield Finding(
            code="endpoint.not_running",
            message="the server isn't running",
            subject=engine.digest,
        )
    elif not process.get("matches"):
        yield Finding(
            code="endpoint.argv",
            message="the running server's argv isn't the configured one, so it may "
            + "predate the configuration",
            subject=engine.digest,
        )
    served = cast(dict[str, Any], server.get("served") or {})
    if (error := _error(served)) is not None:
        yield Finding(
            code="endpoint.unreachable",
            message=f"the server didn't answer: {error}",
            subject=engine.digest,
        )
        return
    version = cast(dict[str, Any], server["package"])["version"]
    if served.get("version") != version:
        yield Finding(
            code="endpoint.version",
            message=f"the server says it is vLLM {served.get('version')}, its "
            + f"package {version}",
            subject=engine.digest,
        )
    models = cast(list[dict[str, Any]], served.get("models") or [])
    names = [m.get("id") for m in models]
    if engine.digest not in names:
        yield Finding(
            code="endpoint.served_name",
            message=f"the server answers as {', '.join(map(str, names)) or 'nothing'}; "
            + f"put {engine.digest} first in its servedModelNames",
            subject=engine.digest,
        )


def imported(
    report: dict[str, Any], server: str, endpoint_host: str | None = None
) -> Imported:
    hostname = cast(str, report["hostname"])
    name = f"{server}@{hostname}"
    servers = cast(dict[str, dict[str, Any]], report["servers"])
    if server not in servers:
        raise LookupError(
            f"the report has no server {server!r}, only {sorted(servers)}"
        )
    s = servers[server]
    try:
        gpus = cast(list[dict[str, Any]], _section(s, "gpus"))
        if len(gpus) != 1:
            raise ValueError(
                f"runs on {len(gpus)} GPUs, and an engine's hardware is one"
            )
        gpu = gpus[0]
        found = cast(dict[str, Any], _section(s, "model"))
        if found.get("revision") is None:
            raise ValueError(
                f"its model {found.get('id')} is no Hugging Face repo at a revision"
            )
        template = cast(dict[str, Any], _section(s, "chat_template"))
        _own(template)
        model = LocalModel(
            repo=found["id"],
            revision=found["revision"],
            files=tuple(
                FileDigest(path=f["path"], sha256=f["sha256"]) for f in found["files"]
            ),
        )
        argv = tuple(cast(list[str], s["extra_args"]))
        environment = cast(dict[str, str], s["environment"])
        engine = LocalEngine(
            hardware=Hardware.model_validate(
                {
                    "gpu": gpu["name"],
                    "compute_capability": gpu["compute_capability"],
                    "vram_mib": gpu["memory_mib"],
                    "driver": gpu["driver"],
                }
            ),
            runtime=Runtime.model_validate(
                {"version": s["package"]["version"], "closure": s["runtime"]}
            ),
            model=model.digest,
            chat_template=template["sha256"],
            argv=argv,
            env={
                k: v
                for k, v in environment.items()
                if k not in _HOST_ENV | _NETWORK_ENV
            },
        )
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"{name} can't be imported: {e}") from e
    registry = Registry()
    _ = registry.add(model)
    _ = registry.add(engine)
    endpoint = EndpointSpec.model_validate(
        {
            "engine": engine.digest,
            "url": _url(endpoint_host or hostname, s["port"]),
            "host": hostname,
            "capacity": _max_num_seqs(argv) or 1,
        }
    )
    return Imported(
        name=name,
        server=server,
        host=hostname,
        model=model,
        engine=engine,
        bind=s["host"],
        location=found["path"],
        template=template["path"],
        endpoint=endpoint,
        findings=(
            *lint(registry),
            *_template(engine, template),
            *_serving(engine, s),
        ),
    )


_BARE = re.compile(r"^[A-Za-z0-9_-]+$")


def _key(key: str) -> str:
    return key if _BARE.match(key) else _value(key)


def _value(value: object) -> str:
    match value:
        case bool():
            return "true" if value else "false"
        case int():
            return str(value)
        case str():
            return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
        case list() | tuple():
            return f"[{', '.join(_value(v) for v in cast(Iterable[object], value))}]"
        case dict():
            items = cast(dict[str, object], value).items()
            return "{ " + ", ".join(f"{_key(k)} = {_value(v)}" for k, v in items) + " }"
        case _:
            raise TypeError(f"no TOML for {value!r}")


def engines_toml(imports: Iterable[Imported]) -> str:
    tables: list[str] = []
    handles: dict[str, LocalModel] = {}
    for i in imports:
        if (held := handles.setdefault(i.server, i.model)) is i.model:
            files = "".join(
                f"\n  {_value({'path': f.path, 'sha256': f.sha256})},"
                for f in i.model.files
            )
            tables.append(
                f"[local_model.{_key(i.server)}]\n"
                + f"repo = {_value(i.model.repo)}\n"
                + f"revision = {_value(i.model.revision)}\n"
                + f"files = [{files}\n]\n"
            )
        elif held != i.model:
            raise ValueError(
                f"{i.name} serves other weights under handle {i.server!r} than a "
                + "server of that name on another host"
            )
        e = i.engine
        fields = {
            "description": f"{i.model.repo} on {i.host}, as its o11n.vllm report has it.",
            "tags": [i.host],
            "model": i.server,
            "hardware": e.hardware.model_dump(),
            "runtime": {"version": e.runtime.version, "closure": e.runtime.closure},
            "chat_template": e.chat_template,
            "argv": e.argv,
            "env": e.env,
        }
        tables.append(
            f"[local_engine.{_key(i.name)}]\n"
            + "".join(f"{k} = {_value(v)}\n" for k, v in fields.items() if v)
        )
    return "\n".join(tables)


def _inventory(imports: Iterable[Imported]) -> Inventory:
    endpoints: dict[str, EndpointSpec] = {}
    hosts: dict[str, HostSpec] = {}
    urls: dict[str, str] = {}
    for i in imports:
        e = i.endpoint
        if (other := urls.setdefault(str(e.url), i.name)) != i.name:
            raise ValueError(f"{i.name} and {other} are both at {e.url}")
        endpoints[i.name] = e
        known = hosts.get(i.host, HostSpec(bind=i.bind))
        if known.bind != i.bind:
            raise ValueError(
                f"{i.name} binds {i.bind}, another server on {i.host} {known.bind}"
            )
        hosts[i.host] = HostSpec(
            bind=i.bind,
            models=known.models | {i.model.digest: i.location},
            templates=known.templates | {i.engine.chat_template: i.template},
        )
    return Inventory(endpoints=endpoints, hosts=hosts)


def endpoints_toml(imports: Iterable[Imported]) -> str:
    inventory = _inventory(imports)
    tables = [
        f"[endpoint.{_key(name)}]\n"
        + f"engine = {_value(e.engine)}\n"
        + f"url = {_value(str(e.url))}\n"
        + f"host = {_value(e.host)}\n"
        + f"capacity = {_value(e.capacity)}\n"
        for name, e in inventory.endpoints.items()
    ]
    for name, host in inventory.hosts.items():
        tables.append(
            f"[host.{_key(name)}]\nbind = {_value(host.bind)}\n\n"
            + f"[host.{_key(name)}.models]\n"
            + "".join(f"{_key(k)} = {_value(v)}\n" for k, v in host.models.items())
            + f"\n[host.{_key(name)}.templates]\n"
            + "".join(f"{_key(k)} = {_value(v)}\n" for k, v in host.templates.items())
        )
    return "\n".join(tables)


def checked(imports: Sequence[Imported]) -> list[Finding]:
    registry = Registry()
    for i in imports:
        _ = registry.add(i.model)
        _ = registry.add(i.engine)
    inventory = _inventory(imports)
    if found := broken(inventory, registry.get):
        raise ValueError("; ".join(found))
    return check(inventory, registry.get)
