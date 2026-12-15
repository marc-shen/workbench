"""Persist read-only update checks, then execute only the reviewed component IDs."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from . import engine, registry
from .ui import Console

SCHEMA = 1
SELECTED = {'update', 'missing'}
UNRESOLVED = {'unknown', 'manual'}
LABELS = {'update':'可更新','missing':'未安装','current':'无需更新','ahead':'已安装较新版本',
          'unknown':'未能确定','manual':'手动维护'}


def profile_name(args, platform):
    if len(args)>1 or any(a.startswith('-') for a in args):
        raise RuntimeError('只接受一个 profile；完整更新使用 wb system upgrade --all')
    return args[0] if args else platform if platform in ('steamdeck','macos') else 'workstation'


def candidates(components, profile, repo, platform):
    from .cli import load_profile
    spec=load_profile(repo,profile)
    if platform not in spec['platforms']:raise RuntimeError(profile+' 不支持当前平台')
    items=[]; seen=set(); providers=set()
    def add(name,args):
        entry=components[name]
        if entry.get('kind')=='group':
            for member in entry['members']:add(member,args)
            return
        if not registry.supported(entry,'update',platform):return
        arguments=list(args)
        if name=='mihomo' and not arguments:arguments=['subscription']
        key=name+(':'+arguments[0] if arguments and not arguments[0].startswith('-') else '')
        if key in seen:return
        seen.add(key)
        items.append(dict(id=key,component=name,args=arguments))
        install=entry.get('install',{})
        providers.update(p for p in [install.get('provider'),*install.get('providers',[]),
                         *install.get('providers_by_platform',{}).get(platform,[])] if p in ('uv','pixi'))
    for entry in spec['install']:
        if entry['action'] in ('install','update'):
            add(entry['component'],entry.get('args',[]))
    return [dict(id='providers:'+p,component='providers',args=[p]) for p in sorted(providers)]+items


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


def scan(components, repo, root, platform, profile, *, checker=None, progress=True):
    items=candidates(components,profile,repo,platform)
    before=snapshot(root)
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
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending={pool.submit(inspect,item):item for item in items}
        for future in as_completed(pending):
            result=future.result(); results[result['id']]=result
            if progress:console.status('CHECK',f'{len(results)}/{len(items)} '+result['id']+'：'+LABELS[result['status']])
    if snapshot(root)!=before:
        raise RuntimeError('检查期间安装状态发生变化；请等待其他更新结束后重新运行 wb system update')
    report=dict(schema=SCHEMA,platform=platform,prefix=str(root),profile=profile,checked_at=time.time(),
                catalog=catalog_signature(items,components),snapshot=before,items=[results[item['id']] for item in items])
    save(report_path(root,platform,profile),report)
    return report


def show(report, *, as_json=False):
    if as_json:
        print(json.dumps(report,ensure_ascii=False,indent=2));return
    console=Console()
    console.title('更新检查：'+report['profile'])
    for result in report['items']:
        current,latest=result['current'],result['latest']
        if len(current)>24:current=current[:12]
        if len(latest)>24:latest=latest[:12]
        console.table([(result['id'],f'[{LABELS[result["status"]]}] {current} → {latest}'+
                        ('；'+result['reason'] if result.get('reason') else ''))])
    chosen=sum(item['status'] in SELECTED for item in report['items'])
    unknown=sum(item['status'] in UNRESOLVED for item in report['items'])
    console.print(f'可执行更新 {chosen} 项；未能确定或手动维护 {unknown} 项。本次仅检查，未执行安装、编译或服务重启。')
    console.print('执行已确认的更新：wb system upgrade'+(' '+report['profile'] if report['profile'] not in ('workstation',report['platform']) else ''))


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
    selected={row['id'] for row in report['items'] if row['status'] in SELECTED}
    # Reconstruct commands from the current registry. Never execute stored argv.
    steps=[];seen=set();checks=[]
    for item in items:
        if item['id'] not in selected:continue
        name=item['component'];args=item['args']
        for step in engine.plan(components,name,'update',args,repo,root,platform):
            key=(step['component'],step['action'],tuple(step['command']))
            if key in seen:continue
            seen.add(key)
            if platform=='steamdeck' and os.environ.get('SSH_CONNECTION') and (
                    step['component']=='tailscale' and step['action']=='update'):
                step.update(deferred_reason='需在 Steam Deck 本机终端更新 Tailscale，避免中断 SSH',
                            manual_command=['wb','tailscale','update'])
            steps.append(step)
        if 'check' in components[name]['actions']:
            target=args if name in ('emacs','providers') else ['--probe'] if components[name].get('install',{}).get('kind')=='language-server' else []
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
            if as_json:print(json.dumps(dict(platform=platform,prefix=str(root),checks=items,steps=[]),ensure_ascii=False,indent=2))
            else:Console().print('只检查以下组件的版本，不执行更新：\n  '+'\n  '.join(item['id'] for item in items))
            return 0
        report=scan(components,repo,root,platform,profile)
        show(report,as_json=as_json)
        return 2 if any(item['status'] in UNRESOLVED for item in report['items']) else 0
    report,items=load_report(components,repo,root,platform,profile)
    steps=selected_steps(report,items,components,repo,root,platform)
    if plan_only:
        if as_json:print(json.dumps(dict(platform=platform,prefix=str(root),steps=steps),ensure_ascii=False,indent=2))
        else:
            Console().status('PLAN',f'{len(steps)} 个步骤，仅包含确认有变化的软件及其依赖/检查；未执行')
            Console().table([(step['component'],step['action']) for step in steps])
        return 0
    pending=any(item['status'] in UNRESOLVED for item in report['items'])
    if not steps:
        Console().print('没有已确认需要执行的更新。'+('部分项目仍需手动检查。' if pending else ''))
        return 2 if pending else 0
    Console().print('执行最近检查确认的更新；不会执行未知项目、配置部署或整机服务启动。')
    def precondition():
        latest,_=load_report(components,repo,root,platform,profile)
        if latest['checked_at']!=report['checked_at']:
            raise RuntimeError('检查结果已被另一轮检查替换，请重新运行 wb system upgrade')
    code=engine.execute(steps,repo,root,platform,precondition=precondition)
    if code:
        if code != 2 or not any(step.get('deferred_reason') for step in steps):
            suffix=' '+profile if args else ''
            Console().print(f'部分组件可能已更新。解决问题后请先运行 wb system update{suffix}，再运行 wb system upgrade{suffix}。')
        return code
    report['consumed_at']=time.time();save(report_path(root,platform,profile),report)
    if pending:Console().print('已确认的更新已完成；检查结果中仍有未知或手动维护项目。')
    return 2 if pending else 0
