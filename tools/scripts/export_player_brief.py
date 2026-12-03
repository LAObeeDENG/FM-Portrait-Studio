"""Export two manual portrait briefs for one confirmed newgen."""

import argparse
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from mymod.brief_export import export_player_brief
from mymod.locking import DataLock
from mymod.store import Store


def main():
    parser = argparse.ArgumentParser(description="导出已核对随机人的资料来源、定妆照和赛场近景描述")
    parser.add_argument("player_key", help="Store 中的球员 key，可在 /api/state 的 players 中核对")
    parser.add_argument("--port", type=int, default=8765, help="正在运行的本机后台端口")
    parser.add_argument("--draft", action="store_true", help="允许为身份完整、随机人资源仍待核对的真实球员导出资料草稿")
    parser.add_argument("--data-dir", type=Path, help="离线导出，需独占该数据目录")
    parser.add_argument("--destination", type=Path, help="离线导出的新目录，默认在数据目录的 player_briefs 中")
    parser.add_argument("--profile", type=Path, help="离线模式选用同一人物的有来源资料快照，只用于新请求，不覆盖当前人物")
    args = parser.parse_args()
    if args.destination and not args.data_dir:
        parser.error("--destination 用于 --data-dir 离线模式。")
    if args.profile and not args.data_dir:
        parser.error("--profile 用于 --data-dir 离线模式。")
    if args.data_dir:
        if not (args.data_dir / "state.json").is_file():
            parser.error("指定目录缺少已有的 state.json。")
        lock = DataLock(args.data_dir)
        try:
            snapshot = json.loads(args.profile.read_text(encoding='utf-8')) if args.profile else None
            return export_player_brief(Store(args.data_dir), args.player_key, args.destination,
                                       draft=args.draft, player_snapshot=snapshot)
        finally:
            lock.close()
    req = Request(f"http://127.0.0.1:{args.port}/api/players/export-brief",
                  data=json.dumps({"player_key": args.player_key, "draft": args.draft}).encode("utf-8"),
                  headers={"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({})).open(req, timeout=20) as response:
            return Path(json.load(response)["directory"])
    except HTTPError as exc:
        try:
            message = json.load(exc).get("error")
        except (ValueError, UnicodeError):
            message = None
        raise ValueError(message or f"本机后台返回 HTTP {exc.code}。") from exc


if __name__ == "__main__":
    try:
        print(main())
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
