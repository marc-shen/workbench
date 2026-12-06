"""Independent, checksum-verified Mihomo core and dashboard updates."""
import gzip
import os
from pathlib import Path
import platform
import subprocess as sp
import tarfile
import tempfile

from config_data import read
from deck_network import archive, link
from mihomo_setup import configuration_lock

REPO = Path(__file__).resolve().parents[1]


def asset_spec(target, system):
    spec = read(REPO/'components/mihomo/component.toml')['install']
    if target == 'ui':
        return spec['assets']['metacubexd']
    return spec['macos'][platform.machine()] if system == 'macos' else spec['assets']['mihomo']


def prepare_asset(root, target, system):
    """Validate a separate candidate before changing the current installation."""
    spec = asset_spec(target, system)
    source = archive(root, spec)  # Includes SHA256 verification, including cached downloads.
    name = 'metacubexd' if target == 'ui' else 'mihomo'
    parent = root/'apps'/name
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.update-', dir=parent) as temporary:
        stage = Path(temporary)
        if target == 'ui':
            with tarfile.open(source) as stream:
                stream.extractall(stage, filter='data')
            if not (stage/'index.html').is_file():
                raise RuntimeError('MetaCubeXD archive has no index.html; old UI retained')
            from mihomo_dashboard import install, publish_dns
            # The archive and old installation already provide rollback for this staging directory.
            install(root, ui=stage, backup=False)  # Refuse unsupported bundles before switching the live UI.
            import yaml
            config = root/'config/mihomo/config.yaml'
            if config.exists():
                publish_dns(root, yaml.safe_load(config.read_text()), ui=stage)
        else:
            binary = stage/'mihomo'
            binary.write_bytes(gzip.decompress(source.read_bytes()))
            binary.chmod(0o755)
            sp.run([binary, '-v'], check=True, stdout=sp.DEVNULL, timeout=15)
            folder = root/'config/mihomo'
            config = folder/'config.yaml'
            if not config.exists():
                raise RuntimeError('Run wb mihomo install before updating the core')
            log = folder/'core-update-validation.log'
            with log.open('w') as stream:
                log.chmod(0o600)
                checked = sp.run([binary, '-t', '-d', folder, '-f', config], stdout=stream,
                                 stderr=sp.STDOUT, timeout=120,
                                 env=dict(os.environ, SAFE_PATHS=str(root/'apps')))
            if checked.returncode:
                raise RuntimeError('New core rejected the current configuration; old core retained. See '+str(log))
            current = parent/'current'
            if (current/'mihomo').is_file() and (current/'mihomo').read_bytes() == binary.read_bytes():
                return current.resolve(), spec['version']
        # Retain older installations for rollback. Never overwrite a running binary.
        destination = parent/(spec['version']+'-'+stage.name.removeprefix('.update-'))
        stage.rename(destination)
        return destination, spec['version']


def _restore_link(root, pointer, previous):
    if previous is None:
        pointer.unlink(missing_ok=True)
    else:
        link(previous, pointer, root)


@configuration_lock
def update_asset(root, target, system):
    if target not in ('core', 'ui'):
        raise RuntimeError('Asset target must be core or ui')
    root = Path(root).resolve()
    name = 'metacubexd' if target == 'ui' else 'mihomo'
    pointer = root/'apps'/name/'current'
    if pointer.exists() and not pointer.is_symlink():
        raise RuntimeError('Refusing to replace an unmanaged current directory: '+str(pointer))
    previous = pointer.resolve() if pointer.is_symlink() else None
    candidate, version = prepare_asset(root, target, system)
    if target == 'ui':
        link(candidate, pointer, root)
        print('MetaCubeXD 已更新至仓库固定版本 '+version+'，DNS 显示兼容层已应用；刷新网页生效。')
        return
    if system == 'macos':
        import macos_network as mac
        installed = mac.SYSTEM/'mihomo'
        if installed.is_file() and installed.read_bytes() == (candidate/'mihomo').read_bytes():
            link(candidate, pointer, root)
            print('Mihomo 内核已是仓库固定版本 '+version+'；无需重启。')
            return
        active = sp.run(['launchctl','print','system/'+mac.LABEL],
                        stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode == 0
        link(candidate, pointer, root)
        if not active:
            print('Mihomo '+version+' 已校验并准备；服务未运行。执行 wb mihomo apply 安装系统内核并启用。')
            return
        try:
            mac.apply(root)  # Privileged helper validates, replaces and restores on startup failure.
        except Exception:
            _restore_link(root, pointer, previous)
            raise
    else:
        if previous == candidate:
            print('Mihomo 内核已是仓库固定版本 '+version+'；无需重启。')
            return
        active = sp.run(['systemctl','--user','is-active','--quiet','mihomo']).returncode == 0
        # Grant the same capabilities as initial installation before switching files.
        sp.run(['sudo','setcap','cap_net_admin,cap_net_raw,cap_net_bind_service,cap_sys_ptrace,cap_dac_read_search+ep',
                str(candidate/'mihomo')],check=True)
        link(candidate, pointer, root)
        if active:
            try:
                sp.run(['systemctl','--user','restart','mihomo'],check=True,timeout=45)
                from network_diagnostics import wait_ready
                wait_ready()
            except Exception:
                _restore_link(root, pointer, previous)
                sp.run(['systemctl','--user','restart','mihomo'],timeout=45)
                raise RuntimeError('Core activation failed; restored the previous core') from None
    print('Mihomo 内核已更新至仓库固定版本 '+version+'；订阅和网页界面未更新。')
