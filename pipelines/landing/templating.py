from typing import Any

def render_template(template: str, values: dict[str, Any]) -> str:
    for key, value in values.items():
        template = template.replace(f"{{{key}}}", str(value))
    return template

def render_mapping(mapping: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    result = {}

    for key, value in mapping.items():
        if isinstance(value, str):
            value = render_template(template=value, values=values)
        result[key] = value
    
    return result