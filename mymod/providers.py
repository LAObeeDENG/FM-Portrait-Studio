"""Select a model and validate reference roles without disclosing its connection."""

from copy import deepcopy
from pathlib import Path

from .generation import GenerationProvider, attached_reference_roles, resolve_identity_mode, validate_reference_roles
from .provider_config import ProviderConfig, availability, credential, find_model, public_provider_catalog


def load_provider_config(path: Path) -> dict:
    """One-time read for older callers, with no first-run writes."""
    return ProviderConfig(path, ensure_template=False).get()


def resolve_connection(config, provider_id, model_id):
    """Freeze only the selected connection for a private job, never a public request/export."""
    provider, model = find_model(config, provider_id, model_id)
    if not availability(provider, model)['ready']:
        raise ValueError('所选模型未就绪，请检查接口、地址及凭据。')
    return {'protocol': provider['protocol'], 'base_url': provider['base_url'], 'api_key': credential(provider),
            'provider_id': provider_id, 'model_id': model_id, 'use_system_proxy': provider.get('use_system_proxy', True),
            'generation_defaults': deepcopy(model.get('generation_defaults', {}))}


def select_model(config: dict, provider_id: str | None = None, model_id: str | None = None, *,
                 identity_mode: str, reference_count: int | None = None, reference_roles=None) -> dict:
    """Validate a concrete request before its prompt, request record or adapter call."""
    mode = resolve_identity_mode(identity_mode=identity_mode)
    if (reference_roles is None or reference_count is not None) and (type(reference_count) is not int or reference_count < 0):
        raise ValueError("参考图数量应为非负整数。")
    if provider_id is None and model_id is None:
        if config.get("default_invalid"):
            raise ValueError("默认服务商或模型无效，请重新选择。")
        provider_id, model_id = config["default_provider"], config["default_model"]
    provider, model = find_model(config, provider_id, model_id)
    capabilities = model["capabilities"]
    limit = capabilities["max_reference_images"]
    chosen = {}
    if reference_roles is not None:
        validate_reference_roles(mode, reference_roles)
        if reference_count is not None and reference_count != len(reference_roles):
            raise ValueError("参考图数量与所列用途不一致。")
        if mode == "preserve" and not limit:
            raise ValueError("所选模型未声明参考图能力，无法保留身份。")
        if "game_portrait" in reference_roles and not limit:
            raise ValueError("当前模型接入未启用原头像参考，请更换支持参考图的模型，或取消勾选。")
        ordered = [role for role in ("identity", "game_portrait", "kit") if role in reference_roles]
        chosen["reference_roles"] = ordered[:limit]
        reference_count = len(chosen["reference_roles"])
    else:
        if mode == "redesign" and reference_count:
            raise ValueError("重新设计使用人物资料，请移除旧身份参考图。")
        if mode == "preserve" and not reference_count:
            raise ValueError("保留身份需要该球员已认可的参考头像。")
        if reference_count and not limit:
            raise ValueError("所选模型未声明参考图能力，无法保留身份。")
        if reference_count > limit:
            raise ValueError("参考图数量超过所选模型声明的上限。")
    if not reference_count and not capabilities["text_to_image"]:
        raise ValueError("所选模型未声明纯文字生成能力。")
    ready = availability(provider, model)["ready"]
    return {**chosen, "provider_id": provider_id, "model_id": model_id, "capabilities": capabilities.copy(),
            "verified_capabilities": model["verified_capabilities"].copy(),
            "execution_mode": "manual" if provider["kind"] == "manual" else "api" if ready else "adapter_required",
            "api_available": ready}


def generate_candidate_bytes(config: dict, provider_id: str, model_id: str, brief: dict,
                             reference_images: tuple[Path, ...], *, adapter: GenerationProvider) -> bytes:
    """Invoke an explicitly supplied adapter; the caller imports its bytes as a candidate."""
    if brief.get("provider_id", provider_id) != provider_id or brief.get("model_id", model_id) != model_id:
        raise ValueError("服务商或模型与本次描述记录不一致，请使用该记录的选择。")
    mode = brief.get("identity_mode") or resolve_identity_mode(bool(brief.get("reference_id")))
    roles = attached_reference_roles(brief, reference_images)
    choice = select_model(config, provider_id, model_id, identity_mode=mode,
                          reference_count=len(reference_images), reference_roles=roles)
    if roles is not None and len(choice["reference_roles"]) != len(roles):
        raise ValueError("模型可用的参考图数量已改变，请重新准备描述。")
    if any(not path.is_file() for path in reference_images):
        raise ValueError("参考图文件缺失，请恢复请求使用的素材。")
    content = adapter.generate(brief, model_id=model_id, reference_images=reference_images)
    if not isinstance(content, bytes) or not content:
        raise ValueError("生成接口没有返回可导入的图片字节。")
    return content
