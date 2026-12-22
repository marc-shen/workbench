"""Shared macOS service inventory and WB-only permission checks. Probes never prompt."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import plistlib
import subprocess as sp
import sys

import gamepad
import macos_agents
from macos_menu_app import MenuApp

CROSSDESK = Path('/Applications/CrossDesk.app')
DAEMON = Path('/Library/LaunchDaemons/io.workbench.mihomo.plist')
LOGIN = dict(enabled='已开启', disabled='已关闭', external='其他配置', missing='未配置', unknown='待检查')
PROBE_ERRORS = (OSError, RuntimeError, ValueError, KeyError, TypeError, sp.SubprocessError, plistlib.InvalidFileException)
BUNDLE = 'Workbench.app'
LABEL = 'org.workbench.menubar'
NAMES = dict(tailscale='Tailscale', mihomo='Mihomo', gamepad='Xbox 手柄', emacs='Emacs', ollama='Ollama',
             crossdesk='CrossDesk', menubar='WB 菜单栏')
CONTROLS = ('start', 'stop', 'restart')


def application(root):
    return MenuApp(root, 'menubar', BUNDLE, 'Workbench', LABEL)


def probe(args):
    return sp.run(args, text=True, capture_output=True, timeout=4)


def job(label):
    result = probe(['/bin/launchctl', 'print', label])
    if result.returncode:
        return '已停止' if 'Could not find service' in result.stderr else '状态未知'
    return '运行中' if any(line.strip() == 'state = running' for line in result.stdout.splitlines()) else '已停止'


def state(root, name):
    if name == 'menubar':
        app = application(root)
        if not app.binary.is_file():
            return '未安装'
        return {0: '运行中', 1: '未运行'}.get(probe([app.binary, '--running']).returncode, '状态未知')
    if name == 'crossdesk':
        program = CROSSDESK / 'Contents/MacOS/CrossDesk'
        if not program.is_file():
            return '未安装'
        result = probe(['/bin/ps', '-U', str(os.getuid()), '-o', 'comm='])
        if result.returncode:
            return '状态未知'
        return '运行中' if str(program) in result.stdout.splitlines() else '未运行'
    if name == 'tailscale':
        import macos_tailscale_mode as tailscale
        mode = tailscale.existing(root)
        if not mode or not tailscale.binary(root).is_file():
            return '未安装'
        if mode == 'server' and not tailscale.server.loaded():
            return '已停止'
        result = probe([*tailscale.command(root), 'status', '--json'])
        data = json.loads(result.stdout)
        value = data.get('BackendState') if isinstance(data, dict) else None
        return {'Running': '已连接', 'Stopped': '已断开', 'NeedsLogin': '待登录',
                'NeedsMachineAuth': '待批准', 'Starting': '连接中'}.get(value, '状态未知')
    if name == 'mihomo':
        if not DAEMON.is_file():
            return '未安装'
        state = job('system/io.workbench.mihomo')
        if state != '运行中':
            return state
        # A loaded job alone does not guarantee a responding dashboard.
        import http.client
        client = http.client.HTTPConnection('127.0.0.1', 9090, timeout=2)
        try:
            client.request('GET', '/configs')
            cfg = json.load(client.getresponse())
            mode = {'rule': '规则', 'global': '全局', 'direct': '直连'}.get(cfg['mode'], '运行中')
            return mode + (' · TUN 开' if cfg['tun']['enable'] else ' · TUN 关')
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return '控制器无响应'
        finally:
            client.close()
    if name == 'gamepad':
        app = gamepad.application(root)
        if not app.binary.is_file():
            return '未安装'
        result = probe([app.binary, '--status'])
        if result.returncode:
            return '状态未知'
        for line in result.stdout.splitlines():
            if line.startswith('菜单栏应用：'):
                return line.split('：', 1)[1].removeprefix('运行中 · ')
        return '状态未知'
    label = macos_agents.LABELS[name]
    if not macos_agents.agent_path(name).is_file():
        return '未配置'
    return job(f'gui/{os.getuid()}/{label}')


def snapshot(root, names=NAMES):
    def inspect(name):
        try:
            return state(root, name)
        except PROBE_ERRORS:
            return '状态未知'
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        return dict(zip(names, pool.map(inspect, names)))


APPS = {'gamepad': gamepad.application, 'menubar': application}
TASKS = {'lan': '局域网监听', 'tailnet': 'Tailnet 面板维护 · 每 60 秒', 'subscription': '订阅更新 · 每天 04:10'}


def login(root, name):
    try:
        if name in APPS:
            app = APPS[name](root)
            return app.login_status() if app.binary.is_file() else 'missing'
        return macos_agents.login(root, name)
    except PROBE_ERRORS:
        return 'unknown'


def task(root, name):
    label = 'io.workbench.mihomo.' + name
    path = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
    if not path.is_file():
        return '未配置'
    spec = plistlib.loads(path.read_bytes())
    if (not isinstance(spec, dict) or spec.get('Label') != label or
            spec.get('StandardOutPath') != str(root / f'logs/mihomo-{name}.log')):
        return '其他配置'
    result = probe(['/bin/launchctl', 'print', f'gui/{os.getuid()}/{label}'])
    if result.returncode:
        return '未加载' if 'Could not find service' in result.stderr else '状态未知'
    lines = {line.strip() for line in result.stdout.splitlines()}
    if 'state = running' in lines:
        return '运行中'
    if name == 'lan':
        return '已停止'
    if 'last exit code = 2' in lines:
        if name == 'subscription':
            # Only classify a known last line. Do not return log contents or URLs.
            try:
                with (root / 'logs/mihomo-subscription.log').open('rb') as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 1024))
                    last = stream.read().decode(errors='replace').rstrip().split('\n')[-1]
                if last.startswith('[PENDING] ') and ('已暂停自动维护' in last or '已暂停联网维护' in last):
                    return '上次按策略暂停'
            except OSError:
                pass
        return '上次待处理'
    if any(line.startswith('last exit code = ') and line != 'last exit code = 0' for line in lines):
        return '上次失败'
    return '等待调度'


def services(root, names=NAMES):
    rows = {}
    for name, status in snapshot(root, names).items():
        row = rows[name] = dict(title=NAMES[name], status=status)
        if name in APPS or name in macos_agents.LABELS:
            row['login'] = login(root, name)
            row['loginText'] = LOGIN[row['login']]
        if name == 'mihomo':
            row['tasks'] = {}
            for key, title in TASKS.items():
                try:
                    value = task(root, key)
                except PROBE_ERRORS:
                    value = '状态未知'
                row['tasks'][key] = dict(title=title, status=value)
    return rows


def input_access(status):
    # Never check the terminal's or the menu's AX trust on behalf of Gamepad.
    if status in ('等待 Xbox 手柄', '遥控中', '已暂停'):
        return dict(code='ready', title='键鼠事件可用', hint='手柄应用已通过辅助功能和键鼠事件检查。')
    if status == '未安装':
        return dict(code='absent', title='未安装', hint='如需手柄控制，请先运行 wb gamepad install。')
    if status == '未运行':
        return dict(code='stopped', title='尚未检测', hint='启动后由手柄应用检测权限。无需连接手柄。',
                    action='start', button='启动并检测')
    if status == '需要辅助功能权限':
        return dict(code='required', title='需要辅助功能权限',
                    hint='在弹出的手柄菜单中点「授权辅助功能…」，只为 Workbench Gamepad 打开开关。',
                    action='open', button='打开手柄菜单')
    if status == '辅助功能已开启，键鼠事件仍被拒绝':
        return dict(code='blocked', title='键鼠事件被拒绝',
                    hint='WB 会自动重新检测一次。若仍无效，请在手柄菜单查看键鼠权限修复方法。',
                    action='open', button='查看修复方法')
    if status == '映射文件无效':
        return dict(code='invalid', title=status, hint='请在手柄菜单修正并重新载入映射。', action='open', button='打开手柄菜单')
    return dict(code='unknown', title='待检查', hint='手柄应用暂未报告权限，请稍后重新检测。')


def system_service(root):
    # Check the installed definition, never the terminal's sudo ticket.
    try:
        if not DAEMON.is_file():
            return '未安装'
        spec = plistlib.loads(DAEMON.read_bytes())
        if (isinstance(spec, dict) and not DAEMON.is_symlink() and DAEMON.stat().st_uid == 0 and
                spec.get('Label') == 'io.workbench.mihomo' and
                spec.get('ProgramArguments') == ['/Library/Application Support/Workbench/mihomo/mihomo',
                    '-d', str(root / 'config/mihomo'), '-f', str(root / 'config/mihomo/config.yaml')]):
            return '已安装'
        return '其他配置'
    except PROBE_ERRORS:
        return '待检查'


def permissions(root, rows):
    access = input_access(rows['gamepad']['status'])
    pending = access['code'] not in ('ready', 'absent')
    if rows['menubar']['status'] in ('未安装', '状态未知'):
        pending = True
    for name in APPS:
        if rows[name]['login'] in ('external', 'unknown'):
            pending = True
    system = system_service(root)
    return dict(input=access, pending=pending or system in ('其他配置', '待检查'), system=system,
                apps={name: rows[name] for name in APPS})


def center(root):
    rows = services(root, ('menubar', 'gamepad', 'emacs', 'ollama', 'mihomo'))
    return dict(permissions=permissions(root, rows), services=rows)


def local_session():
    return (not os.environ.get('SSH_CONNECTION') and not os.environ.get('SSH_TTY')
            and os.stat('/dev/console').st_uid == os.getuid())


def setup(root, offer):
    marker = root / 'data/workbench/management-v1.seen'
    if offer and (marker.exists() or not sys.stdin.isatty()):
        return 0
    if not local_session():
        print('请在本机桌面运行 wb permissions setup。')
        return 0 if offer else 2
    app = application(root)
    if not app.binary.is_file():
        raise RuntimeError('请先运行 wb menubar install')
    app.verify(app.app)
    info = plistlib.loads((app.app / 'Contents/Info.plist').read_bytes())
    if info.get('WBManagementVersion') != 1:
        raise RuntimeError('请先运行 wb menubar upgrade 和 wb menubar restart')
    # Existing instances receive applicationShouldHandleReopen; a fresh one
    # consumes --setup. No distributed control channel is needed.
    sp.run(['/usr/bin/open', app.app, '--args', '--setup'], timeout=5, check=True)
    print('已请求打开 WB 权限与后台管理。完成后可运行 wb permissions check。')
    return 0


def main(root, group, action, *args):
    if sys.platform != 'darwin':
        if action == 'list':
            print('{}' if args == ('--json',) else '此命令仅适用于 macOS')
            return 0
        raise RuntimeError('仅支持 macOS')
    as_json = args[-1:] == ('--json',)
    if as_json:
        args = args[:-1]
    if group == 'permissions' and not args:
        if action in ('setup', 'offer') and not as_json:
            return setup(root, action == 'offer')
        if action in ('list', 'status', 'check'):
            report = permissions(root, services(root, APPS))
            if as_json:
                print(json.dumps(report, ensure_ascii=False))
            else:
                for row in report['apps'].values():
                    print(f"{row['title']} · {row['status']} · 登录启动 {row['loginText']}")
                print(f"Mihomo 系统服务 · {report['system']} · 启停时验证管理员权限")
                access = report['input']
                print(f"辅助功能 · {access['title']}  {access['hint']}")
                if report['pending']:
                    print('运行 wb permissions setup 查看设置。')
            return 2 if action == 'check' and report['pending'] else 0
    if group == 'services':
        if action in ('list', 'status') and (not args or (action == 'status' and len(args) == 1 and args[0] in NAMES)):
            rows = services(root, args or NAMES)
            if as_json:
                print(json.dumps(rows, ensure_ascii=False))
            else:
                for name, row in rows.items():
                    suffix = ' · 登录启动 ' + row['loginText'] if 'login' in row else ''
                    print(f"{name}  {row['title']} · {row['status']}{suffix}")
                    for item in row.get('tasks', {}).values():
                        print(f"  {item['title']} · {item['status']}")
            return 0
        if len(args) == 1 and not as_json:
            name = args[0]
            if action in ('enable', 'disable') and name in macos_agents.LABELS:
                macos_agents.set_login(root, name, action == 'enable')
                return 0
            targets = dict(emacs=Path.home() / 'Applications/Emacs Client.app',
                           ollama='http://127.0.0.1:11434/', crossdesk=CROSSDESK)
            if action == 'open' and name in targets:
                return sp.run(['/usr/bin/open', targets[name]]).returncode
    raise ValueError('不支持的管理操作')


if __name__ == '__main__':
    try:
        sys.exit(main(Path(os.environ['SOFTWARE_HOME']).resolve(), *sys.argv[1:]))
    except PROBE_ERRORS as error:
        sys.exit(str(error))
