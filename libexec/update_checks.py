"""Read-only update probes. Never invoke installers, refresh live config, or restart services."""
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess as sp
import tempfile
from urllib.parse import unquote, urlsplit

from download_network import curl_command, environment, retry_transport


class Unknown(RuntimeError):
    pass


def version(value):
    value = str(value).removeprefix('rust-v').removeprefix('v').strip()
    if not re.fullmatch(r'\d+(?:\.\d+)+(?:[-+][\w.-]+)?|\d{8}-[\w-]+', value):
        raise Unknown('版本源返回了无法识别的版本')
    return value


def comparison(current, latest, reason=''):
    latest = version(latest)
    if not current:
        return dict(status='missing', current='-', latest=latest, reason=reason or '尚未安装')
    current = version(current)
    state = 'current' if current == latest else 'update'
    if state == 'update' and re.fullmatch(r'\d+(?:\.\d+)+', current) and re.fullmatch(r'\d+(?:\.\d+)+', latest):
        a, b = (tuple(map(int, v.split('.'))) for v in (current, latest))
        length = max(len(a), len(b))
        a += (0,) * (length-len(a)); b += (0,) * (length-len(b))
        state = 'ahead' if a > b else 'current' if a == b else 'update'
    return dict(status=state, current=current, latest=latest, reason=reason)


class Checker:
    def __init__(self, repo, root, platform, components):
        self.repo, self.root, self.platform, self.components = repo, root, platform, components
        self.env = environment(root)
        self.env.update(SOFTWARE_HOME=str(root), UV_TOOL_DIR=str(root/'data/uv/tools'),
                        UV_CACHE_DIR=str(root/'cache/uv'), UV_PYTHON_INSTALL_DIR=str(root/'data/uv/python'),
                        UV_PYTHON_DOWNLOADS='never', PIXI_CACHE_DIR=str(root/'cache/pixi'),
                        DISABLE_AUTOUPDATER='1', PYTHONDONTWRITEBYTECODE='1', HOMEBREW_NO_AUTO_UPDATE='1')
        self.env.pop('UV_PYTHON_PREFERENCE', None)

    def command(self, args, timeout=60):
        try:
            if args[:2] == ['git', 'ls-remote'] or args[:2] == [self.root/'bin/pixi', 'update']:
                result = retry_transport(args, env=self.env, timeout=timeout)
            else:
                result = sp.run(list(map(str,args)), capture_output=True, text=True, timeout=timeout, env=self.env)
        except (OSError, sp.TimeoutExpired) as error:
            raise Unknown('检查命令不可用或超时：' + type(error).__name__) from None
        if result.returncode:
            # stderr may include private URLs or proxy credentials.
            raise Unknown('检查命令失败（退出码 ' + str(result.returncode) + '）')
        return result.stdout.strip()

    def get(self, url):
        return self.command([*curl_command(self.root), '-fsSL','--connect-timeout','10','--max-time','20',
                             '--proto','=https','--proto-redir','=https',url], timeout=95)

    def release(self, upstream):
        try:
            data=json.loads(self.get(f'https://api.github.com/repos/{upstream}/releases/latest'))
            if data.get('draft') or data.get('prerelease'):
                raise Unknown('版本源返回了预发布版本')
            return version(data['tag_name'])
        except (Unknown, ValueError, KeyError):
            page=self.get(f'https://github.com/{upstream}/releases/latest')
            from github_release import stable_tag
            try:return version(stable_tag(upstream,page))
            except ValueError as error:raise Unknown(str(error)) from None

    def receipt(self, name):
        path=self.root/'apps'/name/'current/receipt.json'
        return json.loads(path.read_text()) if path.is_file() else {}

    def binary_version(self, binary):
        if not Path(binary).is_file():return None
        output=self.command([binary,'--version'],timeout=30)
        found=re.search(r'\b\d+\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?',output)
        if not found:raise Unknown('无法读取已安装程序版本')
        return found[0]

    def pixi(self, name, install):
        storage='lsp-'+install['storage_name'] if install['kind']=='language-server' else name
        app=self.root/'apps'/storage/'current'
        record=self.receipt(storage)
        if not record:return dict(status='missing',current='-',latest='待解析',reason='缺少受管安装')
        with tempfile.TemporaryDirectory(prefix='wb-update-pixi-') as temp:
            target=Path(temp)
            for filename in ('pixi.toml','pixi.lock'):
                shutil.copyfile(app/filename,target/filename)
            data=json.loads(self.command([self.root/'bin/pixi','update','--dry-run','--no-install','--json',
                                          '--manifest-path',target/'pixi.toml'],timeout=120))
        if data.get('version')!=1 or not isinstance(data.get('environment'),dict):
            raise Unknown('无法识别 Pixi 更新计划格式')
        changes=[]
        for platforms in data['environment'].values():
            for entries in platforms.values():
                if not isinstance(entries,list):raise Unknown('无法识别 Pixi 更新计划')
                changes.extend(entries)
        current=record.get('version','-'); latest=current
        for change in changes:
            if change['name']==install['package'] and change.get('after'):
                artifact=Path(unquote(urlsplit(change['after'].get('conda','')).path)).name
                prefix=install['package']+'-'
                if artifact.startswith(prefix):latest=artifact[len(prefix):].rsplit('-',1)[0]
        return dict(status='update' if changes else 'current',current=current,latest=latest,
                    reason=f'{len(changes)} 个软件包/依赖构建有变化' if changes else '软件包及依赖无变化')

    def uv(self, install):
        python=self.root/'data/uv/tools'/install['package']/'bin/python'
        if not python.is_file():return dict(status='missing',current='-',latest='待解析',reason='缺少受管 uv 工具环境')
        command=[self.root/'bin/uv','pip','list','--format','json','--python',python,'--no-python-downloads']
        installed=json.loads(self.command(command))
        updates=json.loads(self.command([*command,'--outdated'],timeout=90))
        current=next((p['version'] for p in installed if p['name'].replace('_','-')==install['package'].replace('_','-')),None)
        latest=next((p['latest_version'] for p in updates if p['name'].replace('_','-')==install['package'].replace('_','-')),current)
        if current is None:raise Unknown('uv 环境缺少目标软件包')
        return dict(status='update' if updates else 'current',current=current,latest=latest,
                    reason=f'{len(updates)} 个软件包/依赖有更新' if updates else '')

    def plugin(self, name):
        folder=self.root/'share/zsh/plugins'/name
        url=self.components[name]['install']['repository']
        current=None
        if folder.exists():
            if self.command(['git','-C',folder,'status','--porcelain']):
                raise Unknown('插件有本地修改；请先处理，未选择自动更新')
            current=self.command(['git','-C',folder,'rev-parse','HEAD'])
            url=self.command(['git','-C',folder,'remote','get-url','origin'])
        latest=self.command(['git','ls-remote',url,'HEAD']).split()[0]
        if not re.fullmatch(r'[0-9a-f]{40,64}',latest):raise Unknown('无法识别远端 Git 版本')
        return dict(status='missing' if current is None else 'current' if current==latest else 'update',
                    current=current or '-',latest=latest,reason='比较 Git HEAD；未 fetch 或切换工作区')

    def cask(self, name):
        brew=shutil.which('brew') or '/opt/homebrew/bin/brew'
        data=json.loads(self.command([brew,'info','--json=v2','--cask',name]))['casks'][0]
        installed=data.get('installed') or []
        if isinstance(installed,str):installed=[installed]
        current=installed[-1] if installed else None
        app={'wezterm':'WezTerm','emacs-app':'Emacs'}[name]
        info=Path('/Applications')/(app+'.app')/'Contents/Info.plist'
        if not current and info.is_file():
            with info.open('rb') as stream:current=plistlib.load(stream).get('CFBundleShortVersionString')
        return comparison(current.replace(',','-') if current else None,data['version'].replace(',','-'),
                          '按 Homebrew 当前可用元数据检查')

    def subscription(self):
        helper=self.root/'data/mihomo-helper-3.12/bin/python'
        if not helper.is_file():raise Unknown('缺少订阅检查环境')
        code='''import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from mihomo_subscriptions import load
folder=Path(sys.argv[2])
try:
 cache=folder/'subscriptions.json'
 old=json.loads(cache.read_text()) if cache.is_file() else []
 new=load(folder,refresh=True)
 print(json.dumps({'changed':old!=new}))
except Exception:
 raise SystemExit(1)
'''
        data=json.loads(self.command([helper,'-B','-c',code,self.repo/'libexec',self.root/'config/mihomo'],timeout=100))
        return dict(status='update' if data['changed'] else 'current',current='已保存订阅',
                    latest='远端订阅',reason='订阅有变化' if data['changed'] else '订阅无变化')

    def check(self, item):
        name=item['component']; target=item['args'][0] if item['args'] else ''
        install=self.components[name].get('install',{}); kind=install.get('kind')
        if name=='platform':
            return dict(status='manual',current='-',latest='-',reason='平台依赖与图形软件集合：使用 upgrade --all 或对应组件更新')
        if name=='providers':
            upstream={'uv':'astral-sh/uv','pixi':'prefix-dev/pixi'}[target]
            return comparison(self.receipt(target).get('version'),self.release(upstream))
        if kind=='package' and install.get('provider')=='nvm':
            record=self.receipt(name)
            result=comparison(record.get('version'),install['version'],'使用 Workbench 声明的 Node 版本')
            if result['status']=='current' and record.get('nvm_version')!=install['nvm_version']:
                result.update(status='update',reason='nvm 构建配置有变化')
            return result
        if install.get('provider')=='pixi' and kind in ('package','language-server'):
            return self.pixi(name,install)
        if install.get('provider')=='uv' and kind in ('language-server','python-cli'):
            return self.uv(install)
        if kind=='plugin':return self.plugin(name)
        if name=='python':
            data=json.loads(self.command([self.root/'bin/uv','python','list','3.12','--all-versions','--only-downloads','--output-format','json']))
            versions=[x['version'] for x in data if x['implementation']=='cpython' and x.get('variant')=='default']
            latest=max(versions,key=lambda v:tuple(map(int,v.split('.'))))
            return comparison(self.binary_version(self.root/'apps/python/current/bin/python3'),latest,'按当前 uv 可安装的 Python 3.12 版本检查')
        if name=='emacs':
            if target=='packages':raise Unknown('Emacs 扩展暂无可靠的统一预检查；可单独运行 wb emacs update packages')
            if self.platform=='macos':return self.cask('emacs-app')
            from emacs_build import rebuild_reason
            from software import host_platform
            values=set(re.findall(r'emacs-([0-9]+\.[0-9]+)\.tar\.xz',self.get('https://ftp.gnu.org/gnu/emacs/')))
            latest=max(values,key=lambda v:tuple(map(int,v.split('.'))))
            result=comparison(self.receipt(name).get('version'),latest)
            if result['status']=='current':
                reason=rebuild_reason(self.root,latest,'pixi' if self.platform=='steamdeck' else 'system',host_platform())
                if reason:result.update(status='update',reason=reason)
            return result
        if name in ('wezterm','ollama','crossdesk'):
            if name=='wezterm' and self.platform=='macos':return self.cask('wezterm')
            upstream={'wezterm':'wezterm/wezterm','ollama':'ollama/ollama','crossdesk':'kunkundi/crossdesk'}[name]
            current=self.receipt(name).get('version')
            if name=='crossdesk' and self.platform in ('macos','ubuntu','debian'):
                from crossdesk import installed, version as crossdesk_version
                current=crossdesk_version(self.root,self.platform) if installed(self.root,self.platform) else None
            return comparison(current,self.release(upstream))
        if kind=='ai-cli':
            from ai_cli import locate, version as installed_version
            binary,_=locate(self.root,name,install)
            current=installed_version(binary)
            if name=='claude-code':
                latest=self.get('https://downloads.claude.ai/claude-code-releases/'+install['channel'])
            elif name=='opencode':
                if current and not current.startswith('2.'):raise Unknown('OpenCode V1 迁移需要显式 --migrate-v1')
                latest=json.loads(self.get('https://opencode.ai/update/api/latest/cli/npm'))['version']
            else:
                try:
                    data=json.loads(self.get('https://releases.openai.com/codex/channels/latest'))
                    latest=data.get('version') or data['tag_name']
                except (Unknown,ValueError,KeyError):latest=self.release('openai/codex')
            return comparison(current,latest,install.get('channel',''))
        if name=='tailscale' and self.platform=='steamdeck':
            data=json.loads(self.get('https://pkgs.tailscale.com/stable/?mode=json'))
            latest=data['Tarballs']['amd64'].split('_')[1]
            return comparison(self.binary_version(Path('/opt/tailscale/tailscale')),latest)
        if name=='mihomo':return self.subscription()
        raise Unknown('此组件暂不支持可靠的更新预检查；可使用单项 update 或 upgrade --all')
