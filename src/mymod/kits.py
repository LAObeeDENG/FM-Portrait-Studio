"""Club shirts are shared within a career and separated for keepers and outfield players."""
import io

from PIL import Image

from .generation import MAX_IMAGE_BYTES, _read_frame
from .portrayal import kit_role


TEAM_FIELDS = ('game_version', 'save_context', 'club')


def team_identity(record):
    return tuple(str(record.get(field) or '').strip() for field in TEAM_FIELDS)


def kit_identity(kit):
    return (*team_identity(kit), kit.get('role', 'outfield'))


def selected_kit(records, player):
    identity = (*team_identity(player), kit_role(player))
    if not all(identity):
        return None
    return next((kit for kit in records if kit_identity(kit) == identity), None)


def _save_reference_png(content, output, *, max_side=None):
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ValueError('请选择不超过 16 MiB 的参考图片。')
    with io.BytesIO(content) as stream:
        frame, _, _, image_format = _read_frame(stream)
    with frame:
        if max_side is None:
            if image_format != 'PNG':
                raise ValueError('游戏原头像应为原生面板导出的 PNG。')
        else:
            frame.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        frame.info.clear()
        frame.save(output, format='PNG')


def write_reference_png(content, destination, *, game_portrait=False):
    destination.parent.mkdir(parents=True, exist_ok=True)
    _save_reference_png(content, destination, max_side=None if game_portrait else 2048)


def preview_kit(content):
    with io.BytesIO() as output:
        _save_reference_png(content, output, max_side=512)
        return output.getvalue()
