"""Persist read-only update checks, then execute only the reviewed component IDs."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile
import time

from . import engine, registry
from .ui import Console

SCHEMA = 2
SELECTED = {'update', 'missing'}
UNRESOLVED = {'unknown', 'manual'}
LABELS = {'update':'可更新','missing':'未安装','current':'无需更新','ahead':'已安装较新版本',
          'unknown':'未能确定','manual':'手动维护'}


def separate_components(components):
    """Keep the explicit AI upgrade group and system exclusions in sync."""
    return {'ollama', 'emacs', 'tailscale', 'gamepad', 'ai-agent', *components.get('ai-agent', {}).get('members', [])}


def profile_name(args, platform):
    if len(args)>1 or any(a.startswith('-') for a in args):
        raise RuntimeError('只接受一个 profile；全量更新使用 wb system upgrade all')
    return args[0] if args else platform if platform in ('steamdeck','macos') else 'workstation'


def candidates(components, profile, repo, platform):
    from .cli import load_profile
    spec=load_profile(repo,profile)
    if platform not in spec['platforms']:raise RuntimeError(profile+' 不支持当前平台')
    separate = separate_components(components)
    items=[]; seen=set(); providers=set()
    def add(name,args):
        # Skip even the release lookup in routine checks, including groups.
        if name == 'ollama':
            return
        entry=components[name]
        if entry.get('kind')=='group':
            for member in entry['members']:add(member,args)
            return
        if 'update' not in entry['actions'] or not registry.supported(entry,'update',platform):return
        arguments=list(args)
        if name=='mihomo' and not arguments:arguments=['subscription']
        key=name+(':'+arguments[0] if arguments and not arguments[0].startswith('-') else '')
        if key in seen:return
        seen.add(key)
        items.append(dict(id=key,component=name,args=arguments,separate=name in separate))
        install=entry.get('install',{})
        providers.update(p for p in [install.get('provider'),*install.get('providers',[]),
                         *install.get('providers_by_platform',{}).get(platform,[])] if p in ('uv','pixi'))
    for entry in spec['install']:
        if entry['action'] in ('install','update','upgrade'):
            add(entry['component'],entry.get('args',[]))
    return [dict(id='providers:'+p,component='providers',args=[p],separate=False) for p in sorted(providers)]+items


def catalog_signature(items, components):
    data=[dict(item=item,spec={k:v for k,v in components[item['component']].items() if k!='_directory'}) for item in items]
    code=Path(__file__).read_bytes()+(Path(__file__).resolve().parents[2]/'libexec/update_checks.py').read_bytes()
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()+code).hexdigest()


def snapshot(root):
    """Detect installations changed after inspection; never store configuration contents."""
    state=[]
    for path in sorted((root/'apps').glob('*/current')):
        state.append((str(path.relative_to(root)),str(path.resolve())))
        for filename in ('receipt.json','pixi.toml','pixi.lock'):
            record=path/filename
            if record.is_file():state.append((str(record.relative_to(root)),hashlib.sha256(record.read_bytes()).hexdigest()))
    # Native self-updaters can replace executables without rewriting our receipt.
    for path in sorted((root/'bin').glob('*'))+[Path('/opt/tailscale/tailscale'),Path.home()/'.local/bin/claude',
                                              Path.home()/'.opencode/bin/opencode']:
        try:
            stat=path.stat()
            state.append((str(path),str(path.resolve()),stat.st_size,stat.st_mtime_ns,stat.st_mode))
        except FileNotFoundError:pass
    for pattern in ('data/uv/tools/*/uv-receipt.toml','data/uv/tools/*/lib/python*/site-packages/*.dist-info/METADATA',
                    'share/zsh/plugins/*/.git/HEAD','share/zsh/plugins/*/.git/refs/heads/*',
                    'config/mihomo/subscription.url','config/mihomo/subscriptions.json'):
        for path in sorted(root.glob(pattern)):
            if path.is_file():state.append((str(path.relative_to(root)),hashlib.sha256(path.read_bytes()).hexdigest()))
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def report_path(root, platform, profile):
    return root/'data/workbench/updates'/(platform+'-'+profile+'.json')


def save(path, report):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.'+path.name,dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write('\n')
        os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)


def inspect_items(items, components, repo, root, platform, *, checker=None, progress=True):
    sys.path.insert(0,str(repo/'libexec'))
    if checker is None:
        from update_checks import Checker
        checker=Checker(repo,root,platform,components)
    def inspect(item):
        try:
            result=checker.check(item)
            if result['status'] not in LABELS:raise ValueError('invalid status')
            return {**item,**result}
        except Exception as error:
            # Provider errors can embed subscription URLs/tokens. Unknown must
            # stay visible, without printing arbitrary stderr or parsing errors.
            from update_checks import Unknown
            reason=str(error) if isinstance(error,Unknown) else '检查未完成（'+type(error).__name__+'）'
            return dict(item,status='unknown',current='-',latest='-',reason=reason)
    results={}
    console=Console(sys.stderr)
    live = progress and sys.stderr.isatty() and os.environ.get('TERM') != 'dumb'
    verbose = os.environ.get('WB_VERBOSE') == '1'
    def counter():
        if live:
            print(f'\r  检查更新  {len(results)}/{len(items)}', end='', file=sys.stderr, flush=True)
    if progress and verbose:
        console.heading(f'正在检查 {len(items)} 项更新')
    counter()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = [pool.submit(inspect, item) for item in items]
            for future in as_completed(pending):
                result = future.result()
                results[result['id']] = result
                counter()
    finally:
        if live:
            print('\r' + ' ' * (14 + 2 * len(str(len(items)))) + '\r', end='', file=sys.stderr, flush=True)
    return [results[item['id']] for item in items]


def scan(components, repo, root, platform, profile, *, checker=None, progress=True):
    items=candidates(components,profile,repo,platform)
    before=snapshot(root)
    rows = inspect_items(items, components, repo, root, platform, checker=checker, progress=progress)
    if snapshot(root)!=before:
        raise RuntimeError('检查期间安装状态发生变化；请等待其他更新结束后重新运行 wb system update')
    report=dict(schema=SCHEMA,platform=platform,prefix=str(root),profile=profile,checked_at=time.time(),
                catalog=catalog_signature(items,components),snapshot=before,items=rows)
    if any(row['component'] in components.get('ai-agent', {}).get('members', []) for row in rows):
        report['agent_group'] = 'ai-agent'
    save(report_path(root,platform,profile),report)
    return report


def upgrade_command(row):
    if row['component'] == 'self-update':
        return 'wb self-upgrade'
    if row['component'] == 'gamepad' and row['status'] == 'update':
        return '保留已授权版本，按需重建（可能需重新授权）'
    return ' '.join(['wb', row['component'], 'upgrade', *row['args']])


def detail(row):
    current, latest = (str(row[key]) for key in ('current', 'latest'))
    def short(value):
        return value[:12] if len(value) > 24 else value
    status = row['status']
    if status == 'update' and current != latest:
        return f'{short(current)} → {short(latest)}'
    if status == 'missing':
        return f'未安装 → {short(latest)}'
    if status in UNRESOLVED or status == 'update':
        return row.get('reason') or LABELS[status]
    if row['id'] == 'emacs:packages':
        return row['reason']
    return '  '.join(part for part in (short(current) if current != '-' else '', LABELS[status]) if part)


def brief_detail(row):
    text = detail(row)
    if match := re.fullmatch(r'(\d+) 个软件包/依赖(?:构建有变化|有更新)', text):
        return f'{match[1]} 项依赖变化'
    if row['id'] == 'emacs:packages' and (match := re.search(r'(\d+) 个扩展可升级', text)):
        return f'{match[1]} 个扩展（本地 ELPA 索引）'
    return text


def show_changes(console, report):
    rows = report['items']
    chosen = [r for r in rows if not r.get('separate') and r['status'] in SELECTED]
    separate = [r for r in rows if r.get('separate') and r['status'] in SELECTED]
    unknown = [r for r in rows if r['status'] in UNRESOLVED]
    if not (chosen or separate or unknown):
        console.heading(f'已检查 {len(rows)} 项，无需升级')
        return
    title = '可升级或补装' if any(r['status'] == 'missing' for r in chosen) else '可升级'
    for heading, group in ((title, chosen), ('单独升级', separate), ('需要确认', unknown)):
        if not group:
            continue
        suffix = ''
        if group is chosen:
            default = profile_name([], report['platform'])
            profile = '' if report['profile'] == default else ' ' + report['profile']
            suffix = console.style('  wb system upgrade' + profile, 'dim')
        console.heading(f'{heading} ({len(group)})' + suffix)
        console.table([(r['id'], brief_detail(r)) for r in group], versions=True)


def show(report, *, as_json=False):
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    console = Console()
    system = 'profile' in report
    if system and os.environ.get('WB_VERBOSE') != '1':
        return show_changes(console, report)
    rows = report['items']
    regular = [r for r in rows if not r.get('separate')]
    chosen = [r for r in regular if r['status'] in SELECTED]
    unknown = [r for r in regular if r['status'] in UNRESOLVED]
    separate = [r for r in rows if r.get('separate')]
    available = '可升级或补装' if any(r['status'] == 'missing' for r in chosen) else '可升级'
    for title, group in [(available, chosen), ('需要确认', unknown), ('单独升级', separate)]:
        if not group:
            continue
        console.heading(f'{title} ({len(group)})')
        console.table([(r['id'], detail(r) + ('  ·  ' + upgrade_command(r)
                        if group is separate or (not system and group is chosen) else '')) for r in group], versions=True)
    if report.get('agent_group') == 'ai-agent':
        console.print('  升级全部 AI 助手  ' + console.style('wb ai-agent upgrade', 'ok'))
    current = [r for r in regular if r['status'] not in SELECTED | UNRESOLVED]
    if not system and current:
        console.heading('无需升级')
        console.table([(r['id'], detail(r).removesuffix('  无需更新')) for r in current])
    if system:
        console.heading('检查完成')
        console.print(f'  共 {len(rows)} 项，{len(current)} 项无需升级，{len(chosen)} 项可执行，'
                      f'{len(unknown)} 项待确认，{len(separate)} 项单独管理')
        if chosen:
            default = report['platform'] if report['platform'] in ('macos', 'steamdeck') else 'workstation'
            suffix = '' if report['profile'] == default else ' ' + report['profile']
            console.print('  ' + console.style('wb system upgrade' + suffix, 'ok'))
    console.print(console.style('  仅检查，未安装或重启服务。', 'dim'))


def preview(items, root, platform, as_json):
    if as_json:
        print(json.dumps(dict(platform=platform, prefix=str(root), checks=items, steps=[]), ensure_ascii=False, indent=2))
    else:
        console = Console()
        console.heading('仅预览检查范围')
        console.table([(i['id'], '单独升级' if i.get('separate') else '只读检查') for i in items])
    return 0


def run_component(name, args, components, repo, root, platform, *, plan_only=False, as_json=False):
    spec = components[name]
    if not registry.supported(spec, 'update', platform):
        raise RuntimeError(f'{name} update is not supported on {platform}')
    if any(arg.startswith('-') for arg in args) or (len(args) > 1 and name != 'providers'):
        raise RuntimeError('update 仅检查版本，安装选项请用于 upgrade')
    if spec.get('kind') == 'group':
        if args:
            raise RuntimeError(name + ' update takes no targets or member-specific options')
        pairs = [(member, []) for member in spec['members']]
    elif name == 'providers':
        pairs = [(name, [target]) for target in dict.fromkeys(args or ['uv', 'pixi'])]
    else:
        pairs = [(name, args or (['runtime'] if name == 'emacs' else []))]
    items = [dict(id=':'.join([component, *targets]), component=component, args=targets)
             for component, targets in pairs]
    if plan_only:
        return preview(items, root, platform, as_json)
    rows = inspect_items(items, components, repo, root, platform, progress=not as_json)
    report = dict(platform=platform, prefix=str(root), items=rows)
    if name == 'ai-agent':
        report['agent_group'] = name
    show(report, as_json=as_json)
    return 2 if any(row['status'] in UNRESOLVED for row in rows) else 0


def load_report(components, repo, root, platform, profile):
    path=report_path(root,platform,profile)
    if not path.is_file():raise RuntimeError('尚无更新检查结果；请先运行 wb system update')
    report=json.loads(path.read_text())
    items=candidates(components,profile,repo,platform)
    if (report.get('schema')!=SCHEMA or report.get('platform')!=platform or report.get('prefix')!=str(root)
            or report.get('profile')!=profile or report.get('catalog')!=catalog_signature(items,components)):
        raise RuntimeError('检查结果与当前方案不一致；请重新运行 wb system update')
    if report.get('consumed_at') or not 0<=time.time()-report.get('checked_at',0)<=86400:
        raise RuntimeError('检查结果已使用或超过 24 小时；请重新运行 wb system update')
    if report.get('snapshot')!=snapshot(root):
        raise RuntimeError('检查后安装状态已变化；请重新运行 wb system update')
    known={item['id']:item for item in items}
    rows=report.get('items',[])
    if len(rows)!=len(known) or {item.get('id') for item in rows}!=set(known):
        raise RuntimeError('检查结果不完整；请重新运行 wb system update')
    if any(item.get('status') not in LABELS for item in rows):raise RuntimeError('无效的检查状态；请重新运行 wb system update')
    return report,items


def selected_steps(report, items, components, repo, root, platform):
    separate = separate_components(components)
    selected={row['id'] for row in report['items'] if row['status'] in SELECTED}
    # Reconstruct commands from the current registry. Never execute stored argv.
    steps=[];seen=set();checks=[]
    for item in items:
        if item['id'] not in selected or item['component'] in separate:continue
        name=item['component'];args=item['args']
        for step in engine.plan(components,name,'upgrade',args,repo,root,platform):
            if step['component'] in separate:continue
            if (step['component'] == 'providers' and step['action'] == 'install'
                    and 'providers:' + step['command'][-1] in selected):
                # Provider upgrades are ordered before all consumers.
                continue
            key=(step['component'],step['action'],tuple(step['command']))
            if key in seen:continue
            seen.add(key)
            steps.append(step)
        if 'check' in components[name]['actions']:
            target=args if name == 'providers' else ['--probe'] if components[name].get('install',{}).get('kind')=='language-server' else []
            checks.extend(engine.plan(components,name,'check',target,repo,root,platform,dependencies=False))
    for step in checks:
        key=(step['component'],step['action'],tuple(step['command']))
        if key not in seen:seen.add(key);steps.append(step)
    return steps


def run(action, args, components, repo, root, platform, *, plan_only=False, as_json=False):
    profile=profile_name(args,platform)
    if action=='update':
        if plan_only:
            items=candidates(components,profile,repo,platform)
            return preview(items, root, platform, as_json)
        report=scan(components,repo,root,platform,profile,progress=not as_json)
        show(report,as_json=as_json)
        return 2 if any(item['status'] in UNRESOLVED for item in report['items']) else 0
    report,items=load_report(components,repo,root,platform,profile)
    steps=selected_steps(report,items,components,repo,root,platform)
    separate = separate_components(components)
    eligible = {i['id'] for i in items if i['component'] not in separate}
    regular = [r for r in report['items'] if r['id'] in eligible]
    pending = any(r['status'] in UNRESOLVED for r in regular)
    chosen = [r for r in regular if r['status'] in SELECTED]
    console = Console()
    if plan_only and as_json:
        print(json.dumps(dict(platform=platform, prefix=str(root), steps=steps), ensure_ascii=False, indent=2))
        return 0
    if not steps:
        console.heading('没有已确认需要执行的更新')
        if pending:
            console.print('  部分项目仍需手动检查。')
        return 2 if pending and not plan_only else 0
    if plan_only or os.environ.get('WB_VERBOSE') == '1':
        console.heading(('升级预览' if plan_only else '即将升级或补装') + f' ({len(chosen)})')
        console.table([(r['id'], detail(r)) for r in chosen], versions=True)
    if plan_only:
        for action, title in [('install', '准备依赖'), ('check', '升级后验证')]:
            group = [engine.step_label(step) for step in steps if step['action'] == action]
            if group:
                console.table([(title, '  '.join(group))])
        console.print(console.style(f'  共 {len(steps)} 步，仅预览，未执行。', 'dim'))
        return 0
    def precondition():
        latest,_=load_report(components,repo,root,platform,profile)
        if latest['checked_at']!=report['checked_at']:
            raise RuntimeError('检查结果已被另一轮检查替换，请重新运行 wb system upgrade')
    code=engine.execute(steps,repo,root,platform,precondition=precondition)
    if code:
        if code != 2 or not any(step.get('deferred_reason') or step['component'] in ('crossdesk', 'ollama')
                                for step in steps):
            suffix=' '+profile if args else ''
            Console().print(f'部分组件可能已更新。解决问题后请先运行 wb system update{suffix}，再运行 wb system upgrade{suffix}。')
        return code
    report['consumed_at']=time.time();save(report_path(root,platform,profile),report)
    if pending:Console().print('已确认的更新已完成；检查结果中仍有未知或手动维护项目。')
    return 2 if pending else 0
