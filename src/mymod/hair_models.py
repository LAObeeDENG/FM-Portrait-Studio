"""Descriptions of reviewed FM27 male portrait hair assets, keyed by model name and GUID."""
import re
from .beard_models import BEARD_STYLES


STYLES = {
    ('Bald', 'fc9bed5180cbfcd40b1dea8b6af89380'): '光头',
    ('Short_02', '72d615dfb5e31b642b9ed3a6c5fd2db3'): '密集的小卷围出圆蓬的顶部，后脑的头发向下收窄。',
    ('Short_03', '8b7eda9464cc8194aa8d2bc122d8159f'): '头发剪得极短，细密均匀地贴着头皮，额前发际接近平直。',
    ('Short_04', '52e5faa2546f6434a8b6d17348869ebc'): '细小紧卷挤成厚实的一层，前部略向前探，后部沿头形收拢。',
    ('Short_05', '6d4af908645e7e043899cea634950a19'): '顺直的短发斜向一侧铺开，后颈稍长，边缘有散开的细碎发梢。',
    ('Short_06', 'd3ebcf71529642840aeee926fafa9ea0'): '成团的密卷在额前圆厚地蓬起，后脑的卷发向下收窄。',
    ('Short_07', '20c189b0299e6c3429c2d499354e53ba'): '寸发贴着头形，顶部圆整，鬓角稍向下延伸。',
    ('Short_08', '0e56361bbbec71d4db44424f35a37726'): '顶部细密的短卷略鼓起，两侧和后脑下缘逐渐剪短。',
    ('Short_09', 'e7086189609aae14fa6e7b0f4df7404e'): '头顶一侧分缝清晰，额前发束向侧后方整齐梳拢，两鬓平贴。',
    ('Short_10', 'bf19cd52850917545a2dbd7b55ea036b'): '细短卷发在顶部形成圆弧，两侧收薄，后颈发线收成尖角。',
    ('Short_11', '8d712d716da290c4c9bc0b11323d5682'): '顶部发束微微起伏，额前的短发向前翘起，两侧较贴头。',
    ('Short_12', '9be50521d56b8da4bab66e8989901f98'): '两侧和后脑勺贴头剪短，露出双耳和后颈，头顶短发微微侧梳。',
    ('Short_13', 'bb6e496ab7f705246b4102f491ee33f0'): '短发成簇，额前有卷起的发束，头顶轮廓蓬松、有不规则的起伏。',
    ('Short_14', 'c03fe0dbbbda869428c390d2c5e22975'): '头顶偏向一侧分开，较厚的额前发束向旁翻卷，两侧梳得平顺。',
    ('Medium_01', '3673e1c6f4512de42bfca21f64a569ad'): '成团的紧卷从额前蓬到后脑，耳侧下方露出较短的底发。',
    ('Medium_02', 'd4dcf1eb736f7784fa117c077cd65fd5'): '顶部卷发较厚，额前略微翘起，两侧和后脑下部贴着头形剪短。',
    ('Medium_03', '7a7c80da33864cb4e92f6c9311e4a888'): '额前发丝向后拢起，侧面发丝顺着头形斜向后下方延伸。',
    ('Medium_04', 'da94d7fe34b31724b9ac878f4cb123aa'): '头顶布满细碎的卷发，横向铺成略扁的圆弧，边缘有散开的小卷梢。',
    ('Medium_05', '99bfc642c57481f409a21dcd5b5128c9'): '蓬密的小卷形成饱满的圆形，额前略向下垂，两侧与后脑都留有厚度。',
    ('Medium_06', '924ee445c99b58241a67547a7a95d994'): '细密的小波纹覆盖头顶，额前有一小束向前伸出，侧后方逐渐收窄。',
    ('Medium_07', '6a0890844c2119d49aa4aa73285c5254'): '粗绳状发束从头顶分开，向四周垂落，弯曲的发尾长短不一。',
    ('Long_01', '4c694fb4a4b5a494e8d284b02dcc92ed'): '头发整齐向后梳拢，束成一条低马尾，垂下的发束末端渐细。',
    ('Long_02', 'a2a1188e3bf9b304dbca3a91074ed72c'): '数股粗厚的发束沿头顶并排向后隆起，再从后脑垂下。',
    ('Long_03', 'e5d8dc6d869a9e64ea5bf442fe532bbe'): '长发平顺地向后收紧，在后脑下方盘成一个小圆髻。',
    ('Long_04', '43466bf1c7bd1064598461b96b99a65c'): '额前发束蓬松翻卷，宽大的波浪向两旁展开，鬓侧和后颈留长。',
    ('Long_05', 'f4cd35ea8e288bf4dbc48b7d6f36dbee'): '头发向后拢成马尾，宽厚的长发束直垂下来，尾端仍较齐整。',
    ('Long_06', '342455f4765b66d4f9d527d2f2628d26'): '额前发束向后掠起，侧面和后脑的头发垂向后颈，发尾略带波纹。',
    ('Long_07', '0ccfe7ccb396d5640b99a6147b6f3241'): '额前中分，长发沿两侧披下，发尾分成数绺向外翘起。',
    ('Long_08', '69a0bdd97aaf8e3438aba234af5a14f8'): '细长的绳状发束从两侧和后脑分散垂下，尾端略微弯曲。',
    ('Long_09', '72b86c374d9c7fd4b8c93d2b9cd574a6'): '粗绳状发束在后上方聚起，数束向上和向外翘开，还有几束从后方垂下。',
    ('Long_10', '0682e4cc8dc4fc745a3c7dd08e5a0ed4'): '蓬厚的长发披在头部两侧，轮廓宽圆，下缘分成参差的发绺。',
    ('Long_11', 'c1a4b9740edddf7498a8fd2922ac689a'): '几股较粗的发束沿头顶平行向后，在后脑分开垂下，尾端略弯。',
}

# The deployed 0.5.5 bridge already transmits the binding and selected asset,
# including for unmapped models. Accept only its complete, known record.
_V1 = re.compile(
    r'hair-model-v1 \(docs/HAIR_MODELS\.md\); (?P<binding>PersonImage=newgen_(?P<id>[0-9]+); '
    r'cache\.RequestedID=(?:newgen_)?(?P=id); OnDressed -> same portrait callback and displayed texture; '
    r'registry=PlayerPortraitRenderMale_HairRegistry/[A-Za-z0-9_]+; HairIndex=[0-9]+; '
    r'model=(?P<model>[A-Za-z0-9_]+); GUID=(?P<guid>[0-9a-f]{32}))'
)


def observed_style(value, metadata, profile, player_id, path='appearance.hair_style'):
    """Return (value, source), or None when this native reading belongs to another portrait."""
    evidence = metadata.get('evidence', '')
    beard = path == 'appearance.facial_hair_style'
    if 'model' in metadata:
        resource_id = metadata.get('resource_id')
        name, guid = metadata['model'], metadata.get('guid')
        if (not isinstance(name, str) or not isinstance(guid, str) or not re.fullmatch('[0-9a-f]{32}', guid)
                or not isinstance(evidence, str) or not evidence.strip()):
            return None
    elif beard:
        return None  # This field was introduced with structured asset references.
    elif isinstance(evidence, str) and evidence.startswith('hair-model-v1 (docs/HAIR_MODELS.md); '):
        match = _V1.fullmatch(evidence)
        if not match:
            return None
        resource_id = 'newgen_' + match['id']
        name, guid, evidence = match['model'], match['guid'], match['binding']
    else:
        return value, metadata

    if (profile.get('is_newgen') is not True or profile.get('portrait_target_id') != 'r-' + player_id
            or resource_id != 'newgen_' + player_id):
        return None
    styles, version = (BEARD_STYLES, 'beard-model-v1') if beard else (STYLES, 'hair-model-v2')
    return styles.get((name, guid)), {'source': 'derived', 'evidence': version + '; ' + evidence}
