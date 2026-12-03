# 从本地存档读取足球属性

游戏内准备描述时，后台用当前已确认本地生涯的存档和人物 `unique_id` 读取公开的 1～20 整数属性。每个值保留来源及存档日期。定妆照使用固定正面姿势，赛场照可按位置和属性组合选动作。[属性转换](ATTRIBUTE_CONVERSION.md)

## 运行时的取数边界

- 生涯识别先核对实际载入文件。读取属性时再次核验短成员快照与文件前后状态；同一有效修订只解析一次，保存、切档和结束生涯会使索引失效。迟到结果在提交前按生涯、快照和读取修订再次核验。[生涯识别](CAREER_CONTEXT.md) · [索引实现](../src/mymod/saved_attributes.py)
- 使用 fmsave 的 `unique_id` 与公开 `attributes`；重复 ID、已知生日矛盾、没有 1～20 值或解析失败，均返回 `visible_fallback` 的原因并沿用该页已读数值和侦察区间。隐藏人格、CA/PA、内部 `uid` 与内部原始属性不参与姿态。外貌、梯队和新生人映射另有游戏来源。[解析器字段](https://rhiever.github.io/fmsave/reference/records.html)
- 使用 fmsave 0.14.9 读取 FM27 27.1.1.2511875 时，解析器返回 `known_build=false`。两名球员的游戏资料页读数与存档抽查相符。对区间观测，只能确认存档值落在区间内。每次记录均保留解析器版本、游戏构建与可信标记。[解析器的验证范围](https://rhiever.github.io/fmsave/guides/trust.html)

## 开发用离线复查

项目根目录运行下列命令，替换为自己的本地存档路径。第一条只读存档并写诊断 JSON；第二条从该 JSON 重放照片描述。输出单独放在 `src/local/offline_data/` 下，不登记正式请求或候选。

```powershell
python -X utf8 tools/scripts/probe_offline_save.py --save "<本地存档完整路径.fm>" --output src/local/offline_data/save_probes/review.json
python -X utf8 tools/scripts/verify_offline_portraits.py --input src/local/offline_data/save_probes/review.json --output src/local/offline_data/portrayal/review
```

诊断脚本可通过 `--reader-dir` 指定本机解析器目录。开发依赖版本见[离线读取依赖](../src/requirements-offline.txt)。完整存档探测用于开发对照；日常面板按当前生涯复用内存索引。[检查命令源码](../tools/scripts/probe_offline_save.py)
