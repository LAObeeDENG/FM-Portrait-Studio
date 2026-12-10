"""Start the local FM portrait workflow."""
import argparse
import os
from pathlib import Path
import sys
from mymod import PROJECT_ROOT


def main():
    parser = argparse.ArgumentParser(description='FM 头像生成核心与游戏内部通信')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--data-dir', default=str(PROJECT_ROOT / 'local'))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native', action='store_true', help='仅游戏接口，不开放开发网页（默认）')
    modes.add_argument('--dev', action='store_true', help='额外开放开发网页和调试接口')
    parser.add_argument('--owner-pid', type=int, help='插件启动时填写游戏进程；游戏结束后辅助组件自行退出')
    args = parser.parse_args()
    if not args.dev:
        log = Path(args.data_dir) / 'runtime' / 'helper.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 1024 * 1024:
            log.replace(log.with_name('helper.previous.log'))
        sys.stdout = sys.stderr = log.open('a', encoding='utf-8', buffering=1)
    elif hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    try:
        from mymod.server import make_server
        local = os.environ.get('LOCALAPPDATA')
        preference = (Path(local) / 'Sports Interactive/Football Manager 27/Preferences/version 6/user_data_location.xml'
                      if local else None)
        server = make_server(args.port, args.data_dir, development=args.dev,
                             owner_pid=args.owner_pid, initialize_providers=True, preference=preference)
        if args.owner_pid:
            from mymod.helper_runtime import watch_owner
            watch_owner(server, args.owner_pid)
    except ModuleNotFoundError as exc:
        print(f'缺少依赖：{exc.name}。请运行 python -m pip install --target .vendor -r requirements.txt', file=sys.stderr)
        return 1
    except (OSError, RuntimeError) as exc:
        print(f'启动失败：{exc}', file=sys.stderr)
        return 1
    print(f'FM 头像辅助组件已启动：127.0.0.1:{server.server_address[1]}；模式：{"开发" if args.dev else "游戏内部"}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
