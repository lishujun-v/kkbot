"""Application configuration formats, including read support for legacy TOML."""
import json
import yaml

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


def read_mapping(path):
    try:
        with path.open("rb") as stream:
            if path.name.endswith(".toml"):
                value = tomllib.load(stream)
            elif path.name.endswith(".json"):
                value = json.load(stream)
            else:
                value = yaml.safe_load(stream)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"Cannot read configuration {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a configuration mapping")
    return value


def yaml_text(value):
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False)
