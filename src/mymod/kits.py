"""Club shirts are shared within a career and separated for keepers and outfield players."""
import io

from PIL import Image

from .generation import MAX_IMAGE_BYTES, _read_frame
from .portrayal import kit_role


TEAM_FIELDS = ('game_version', 'save_context', 'club')


def team_profile(raw, saved=None, live_date=None):
    """Resolve the playing club without rewriting the raw FM observation."""
    profile = raw.copy()
    context = profile.pop('team_context', {})
    if not isinstance(context, dict):
        raise ValueError('球队资料格式无效。')
    direction = context.get('direction')
    playing = context.get('playing_team') or raw.get('club')
    other = context.get('other_team')
    if direction not in (None, 'current', 'from', 'to', 'unknown') or any(
            name is not None and not isinstance(name, str) for name in (playing, other)):
        raise ValueError('球队资料格式无效。')
    club = {'to': other, 'unknown': None}.get(direction, playing)
    loan = (saved or {}).get('loan')
    day = raw.get('save_date') or live_date
    # A previous save cannot establish that a player is still away after a recall.
    needs_lookup = direction in (None, 'unknown') or (direction == 'to' and not other)
    if (loan and needs_lookup
            and day and day == saved['save_date'] and loan['start'] <= day <= loan['end']):
        destination = (loan['club'], loan['full'])
        if direction == 'unknown' and other == loan['parent'] and playing in destination:
            club = playing
        elif playing == loan['parent'] and (not other or other in destination):
            club = other or loan['club']
        if club and club in destination:
            provenance = raw.get('provenance') or {}
            fields = {**provenance.get('fields', {}), 'club': {
                'evidence': f"存档 {day} · {loan['parent']} 租借至 {club}，{loan['start']} 至 {loan['end']}"}}
            profile['provenance'] = {**provenance, 'fields': fields}
    if context or club != raw.get('club'):
        profile['club'] = club
        kit = raw.get('game_kit')
        if kit is None or (isinstance(kit, dict) and kit.get('club') != club):
            profile.pop('game_kit', None)
    return profile


def team_identity(record):
    return tuple(str(record.get(field) or '').strip() for field in TEAM_FIELDS)


def kit_identity(kit):
    return (*team_identity(kit), kit.get('role', 'outfield'))


def selected_kit(records, player, role=None):
    identity = (*team_identity(player), role or kit_role(player))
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
