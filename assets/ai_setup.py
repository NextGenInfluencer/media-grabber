"""AI Engine Pack: hardware-based pack choice, pre-install notice, pip commands and verification.

The server never imports the AI libraries itself: status uses ``importlib.util.find_spec``
and verification imports them in a fresh process (``python -m assets.ai_setup``).
"""
import argparse
from functools import lru_cache
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKS_FILE = 'ai_packs.json'
PACK_NAMES = ('cpu', 'directml', 'gpu')
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

# Feature -> module that must import for the AI Engine Pack to count as installed.
MODULES = {
    'whisper': 'whisper',
    'lyric_alignment': 'stable_whisper',
    'torch': 'torch',
    'llama': 'llama_cpp',
    'onnxruntime': 'onnxruntime',
}
# GPU pack only; reported, never required.
OPTIONAL_MODULES = {
    'audio_separator': 'audio_separator',
}
_REQUIRED_ATTRIBUTES = {
    'llama': ('Llama',),
    'whisper': ('load_model',),
    'onnxruntime': ('InferenceSession', 'get_available_providers'),
}
_GPU_VENDORS = (('nvidia', 'nvidia'), ('geforce', 'nvidia'), ('quadro', 'nvidia'), ('amd', 'amd'),
                ('radeon', 'amd'), ('intel', 'intel'))
# The NVIDIA pack uses CUDA 13. It works from the Turing cards on (GTX 16, RTX 20) and needs a driver of that time.
CUDA_CAPABILITY = 7.5
CUDA_DRIVER = 580
_BEFORE_TURING = re.compile(r'\bgtx\s*(titan|[4-9]\d\d|10\d\d)|\btitan (x|xp|v|z|black)\b|\bquadro (k|m|p|gp|gv)\d|\btesla [kmpv]\d', re.I)
# Minimal 1-node Identity ONNX model (opset 13, IR v8) to verify real execution provider instantiation.
_PROBE_ONNX_MODEL = (
    b'\x08\x08:7\n\x10\n\x01X\x12\x01Y"\x08Identity\x12\x01gZ\x0f\n\x01X\x12\n\n\x08\x08\x01'
    b'\x12\x04\n\x02\x08\x01b\x0f\n\x01Y\x12\n\n\x08\x08\x01\x12\x04\n\x02\x08\x01B\x04\n\x00\x10\r'
)


def load_packs(root=ROOT):
    return json.loads((Path(root) / PACKS_FILE).read_text(encoding='utf-8'))


def prepare_build_tools(python, root):
    """Embedded Python needs its build backend on its explicit import path."""
    result = subprocess.run(
        [str(python), '-m', 'pip', 'install', '--only-binary=:all:',
         'setuptools>=77', 'wheel'], cwd=str(root),
        capture_output=True, text=True, timeout=180,
        creationflags=_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(f"Could not prepare AI installation tools: {(result.stdout+chr(10)+result.stderr).strip()[-1500:]}")


# ---------------------------------------------------------------------------
# Hardware detection and pack choice
# ---------------------------------------------------------------------------

def _vendor(name):
    lowered = (name or '').lower()
    return next((vendor for token, vendor in _GPU_VENDORS if token in lowered), None)


def _run_quiet(command, timeout):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout if result.returncode == 0 else ''


def _nvidia_gpu():
    executable = shutil.which('nvidia-smi')
    if not executable:
        return None
    output = _run_quiet([executable, '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'], 15)
    best = None
    for line in output.splitlines():
        name, _, memory = line.rpartition(',')
        try:
            vram = round(float(memory.strip()) / 1024, 1)
        except ValueError:
            continue
        if best is None or vram > best['vram_gb']:
            best = {'vendor': 'nvidia', 'name': name.strip(), 'vram_gb': vram}
    return best


def _windows_gpu():
    if os.name != 'nt':
        return None
    output = _run_quiet(['powershell', '-NoProfile', '-NonInteractive', '-Command',
                         '(Get-CimInstance Win32_VideoController).Name'], 20)
    for name in (line.strip() for line in output.splitlines()):
        vendor = _vendor(name)
        if vendor:
            return {'vendor': vendor, 'name': name, 'vram_gb': None}
    return None


@lru_cache(maxsize=1)
def detect_gpu():
    """Best GPU on this PC: ``{'vendor', 'name', 'vram_gb'}`` or ``None``.

    Uses ``ai_core.hardware`` when that module is available, otherwise nvidia-smi and
    the Windows display-adapter list.
    """
    try:
        from ai_core import hardware
        info = hardware.detect()
        gpu = {'vendor': info['gpu_vendor'], 'name': info.get('gpu_name') or '', 'vram_gb': info.get('vram_gb')} if info.get('gpu_vendor') else None
    except Exception:  # ai_core is optional here; fall back to direct probes.
        gpu = None
    gpu = gpu or _nvidia_gpu() or _windows_gpu()
    return {**gpu, **_nvidia_limits()} if gpu and gpu['vendor'] == 'nvidia' else gpu


def _nvidia_limits():
    """``{'driver', 'capability'}`` of the best NVIDIA card; empty where nvidia-smi does not say."""
    executable = shutil.which('nvidia-smi')
    if not executable:
        return {}
    limits = {}
    # Asked one by one: an old driver does not know the second one and then answers nothing at all.
    for name, field in (('driver', 'driver_version'), ('capability', 'compute_cap')):
        found = [float(number[0]) for line in _run_quiet([executable, f'--query-gpu={field}', '--format=csv,noheader'], 15).splitlines()
                 if (number := re.match(r'\d+(\.\d+)?', line.strip()))]
        if found:
            limits[name] = max(found)
    return limits


def too_old_for_cuda(gpu):
    """Is this NVIDIA card from before the ones that CUDA 13 works with?"""
    if gpu.get('capability'):
        return gpu['capability'] < CUDA_CAPABILITY
    return bool(_BEFORE_TURING.search(gpu.get('name') or ''))


def old_driver(gpu):
    """What to do about a driver that is too old for the NVIDIA pack, or None."""
    if not gpu or not gpu.get('driver') or gpu['driver'] >= CUDA_DRIVER:
        return None
    return (f"Update the driver of your NVIDIA card first: this needs version {CUDA_DRIVER} or newer, and you have {gpu['driver']:g}. "
            'You get it at nvidia.com/drivers.')


def choose_pack(gpu=None, *, platform=sys.platform, min_vram_gb=6):
    """Recommend a pack for ``gpu`` (from ``detect_gpu``) and explain why."""
    if gpu and gpu.get('vendor') == 'nvidia':
        vram = gpu.get('vram_gb') or 0
        name = (gpu.get('name') or 'GPU').strip()
        label = name if name.lower().startswith('nvidia') else f'NVIDIA {name}'
        if too_old_for_cuda(gpu):
            reason = f'{label} is too old for the NVIDIA pack, which needs a GTX 16 or RTX 20 card or newer.'
        elif vram >= min_vram_gb:
            return 'gpu', f"{label} with {vram:g} GB of video memory detected."
        else:
            reason = (f"{label} has {vram:g} GB of video memory; "
                      f"the GPU pack needs at least {min_vram_gb} GB.")
        if platform == 'win32':
            return 'directml', reason + ' The DirectML pack fits this PC.'
        return 'cpu', reason
    if gpu and gpu.get('vendor') in ('amd', 'intel') and platform == 'win32':
        return 'directml', f"{gpu.get('name') or 'Intel/AMD graphics'} detected: the DirectML pack fits this PC."
    return 'cpu', f'No NVIDIA GPU with at least {min_vram_gb} GB of video memory was found.'


def recommended_pack(root=ROOT):
    packs = load_packs(root)
    gpu = detect_gpu()
    pack, reason = choose_pack(gpu, min_vram_gb=packs.get('gpu_min_vram_gb', 6))
    return pack, reason, gpu


def notice(root=ROOT, pack=None):
    """Everything the user must see before installing: itemized packages, sizes, licenses, why."""
    root = Path(root)
    packs = load_packs(root)
    recommended, reason, gpu = recommended_pack(root)
    chosen = pack or recommended
    if chosen not in packs['packs']:
        raise ValueError(f'Unknown AI pack: {chosen}')
    if chosen != recommended:
        reason = f'Selected manually (recommended for this PC: {packs["packs"][recommended]["label"]}). ' + reason
    items = [item for item in packs['items'] if chosen in item['packs']]
    total = sum(item['approx_mb'] for item in items)
    definition = packs['packs'][chosen]
    try:
        free_mb = shutil.disk_usage(root).free // (1024 * 1024)
    except OSError:
        free_mb = None
    return {
        'pack': chosen,
        'recommended': recommended,
        'label': definition['label'],
        'summary': definition['summary'],
        'reason': reason,
        'gpu': gpu,
        'blocked': old_driver(gpu) if chosen == 'gpu' else None,
        'items': items,
        'approx_download_mb': total,
        'approx_disk_mb': definition['approx_disk_mb'],
        'disk_free_mb': free_mb,
        'enough_disk': free_mb is None or free_mb > definition['approx_disk_mb'],
        'licenses': sorted({item['license'] for item in items}),
        'requirements': [definition['requirements'], packs['nodeps_requirements']],
        'note': packs['note'],
        'available_packs': {name: value['label'] for name, value in packs['packs'].items()},
        'requires_accept': True,
    }


def install_commands(python, root, pack):
    """pip invocations for ``pack``: the pack file, then packages installed without dependencies."""
    packs = load_packs(root)
    if pack not in packs['packs']:
        raise ValueError(f'Unknown AI pack: {pack}')
    pip = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check']
    return [
        pip + ['--no-build-isolation', '-r', packs['packs'][pack]['requirements']],
        pip + ['--no-deps', '-r', packs['nodeps_requirements']],
    ]


def _pins(root, file):
    """``{package: version}`` that a requirements file asks for on Windows, with the files it includes. ``=2.11.0`` has to be exactly that."""
    pins = {}
    for line in (Path(root) / file).read_text(encoding='utf-8').splitlines():
        if line.startswith('-r '):
            pins.update(_pins(root, line[3:].strip()))
        elif (pin := re.match(r'([\w.-]+)==([^\s;]+)', line)) and '== "darwin"' not in line:
            pins[pin[1]] = pin[2]
    return pins


def _version(name):
    """The version of an installed package, or '' when it is not there."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return ''


def _is_old(name, wanted):
    if wanted.startswith('='):
        return _version(name) != wanted[1:]
    return _numbers(_version(name)) < _numbers(wanted)


def _numbers(version):
    """A version to compare with others. ``+cu132`` and the like do not count."""
    return tuple(int(part) for part in re.findall(r'\d+', version.split('+')[0]))


def installed_pack():
    """Which pack is on this PC, or None. ONNX Runtime is the part that differs between them."""
    if not all(installed_features().values()):
        return None
    return 'gpu' if _version('onnxruntime-gpu') else 'directml' if _version('onnxruntime-directml') else 'cpu'


def newer_pack(root=ROOT):
    """What it takes to bring an installed pack up to the versions this app was tested with, or None when there is nothing to do.

    A part that is missing counts as well, so that an update that broke off is offered again.
    """
    pack = installed_pack()
    if not pack:
        return None
    packs = load_packs(root)
    pins = _pins(root, packs['packs'][pack]['requirements']) | _pins(root, packs['nodeps_requirements'])
    old = {name for name, wanted in pins.items() if _is_old(name, wanted)}
    gpu = detect_gpu() if old and pack == 'gpu' else None
    if not old or (pack == 'gpu' and (not gpu or choose_pack(gpu)[0] != 'gpu')):
        return None  # a card from before the GTX 16 keeps the old pack: the new one does not work with it
    download = sum(item['approx_mb'] for item in packs['items'] if pack in item['packs'] and old & set(item.get('packages', ())))
    # Until everything is in its place, pip keeps the old files too.
    free, need = shutil.disk_usage(root).free // 1024 ** 2, download + packs['packs'][pack]['approx_disk_mb']
    blocked = old_driver(gpu) or ('There is not enough free space on the disk. Free some space, then try again.' if free < need else None)
    return {'pack': pack, 'download_mb': max(1, download), 'blocked': blocked,
            'version': hashlib.sha256(json.dumps(sorted(pins.items())).encode()).hexdigest()[:12]}


# ---------------------------------------------------------------------------
# Status and verification
# ---------------------------------------------------------------------------

def installed_features():
    """Cheap status for the server: which pack modules are present, without importing them."""
    status = {}
    for feature, module in MODULES.items():
        try:
            status[feature] = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            status[feature] = False
    return status


def inspect_runtime(pack=None, root=ROOT):
    """Import every pack module (run this in a fresh process) and report failures per feature."""
    expected_provider = None
    if pack:
        expected_provider = load_packs(root)['packs'][pack]['onnx_provider']
    results = {}
    for feature, module in MODULES.items():
        try:
            loaded = importlib.import_module(module)
            for name in _REQUIRED_ATTRIBUTES.get(feature, ()):
                getattr(loaded, name)
            if feature == 'lyric_alignment':
                alignment = importlib.import_module('stable_whisper.alignment')
                getattr(alignment, 'align')
                getattr(alignment, 'align_words')
            if feature == 'onnxruntime' and expected_provider:
                providers = list(loaded.get_available_providers())
                if expected_provider not in providers:
                    raise RuntimeError(f'{expected_provider} is not available (found: {", ".join(providers) or "none"}). '
                                       'Update the graphics driver, then reinstall the AI Engine Pack.')
                if expected_provider == 'CUDAExecutionProvider':
                    importlib.import_module('torch')  # brings the CUDA files that ONNX Runtime uses
                    preload = getattr(loaded, 'preload_dlls', None)
                    if callable(preload):
                        preload()
                    session = loaded.InferenceSession(_PROBE_ONNX_MODEL,
                                                      providers=[expected_provider, 'CPUExecutionProvider'])
                    active = list(session.get_providers()) if hasattr(session, 'get_providers') else [expected_provider]
                    if expected_provider not in active:
                        raise RuntimeError(
                            f'{expected_provider} session fell back to {", ".join(active) or "CPU"}. '
                            'Update the graphics driver, then reinstall the AI Engine Pack.'
                        )
            results[feature] = None
        except Exception as exc:
            # Native-library load errors also mean the feature is unavailable.
            results[feature] = f'{type(exc).__name__}: {exc}'[:500]
    return results


def onnx_providers():
    try:
        return list(importlib.import_module('onnxruntime').get_available_providers())
    except Exception:
        return []


def optional_modules():
    status = {}
    for feature, module in OPTIONAL_MODULES.items():
        try:
            status[feature] = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            status[feature] = False
    return status


def verify_runtime(python, root, pack=None):
    command = [str(python), '-m', 'assets.ai_setup'] + (['--pack', pack] if pack else [])
    probe = subprocess.run(
        command, cwd=str(root),
        capture_output=True, text=True, timeout=180,
        creationflags=_NO_WINDOW,
    )
    if probe.returncode:
        detail = (probe.stdout or probe.stderr or 'AI imports could not be verified.').strip()[-1500:]
        raise RuntimeError(f'AI packages were installed but verification failed. {detail}')


# ---------------------------------------------------------------------------
# Command line (install_ai.bat)
# ---------------------------------------------------------------------------

def _print_notice(info):
    print(f"\n{info['label']}\n{info['summary']}\nWhy: {info['reason']}\n")
    for item in info['items']:
        print(f"  ~{item['approx_mb']:>5} MB  {item['name']}  [{item['license']}]")
    print(f"\n  Total download: about {info['approx_download_mb']:,} MB; "
          f"disk space needed: about {info['approx_disk_mb']:,} MB.")
    print(f"  {info['note']}\n")


def _install(root, pack, assume_yes):
    info = notice(root, pack)
    _print_notice(info)
    if not info['enough_disk']:
        print('[ERROR] Not enough free disk space for this pack.')
        return 1
    if not assume_yes and input('Type YES to download and install: ').strip().lower() != 'yes':
        print('Cancelled. Nothing was downloaded.')
        return 1
    prepare_build_tools(sys.executable, root)
    for command in install_commands(sys.executable, root, info['pack']):
        if subprocess.run(command, cwd=str(root)).returncode:
            print('[ERROR] Failed to install some AI dependencies.')
            return 1
    verify_runtime(sys.executable, root, info['pack'])
    print('[SUCCESS] AI Engine Pack verified. Restart the app before using AI features.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='AI Engine Pack setup')
    parser.add_argument('--pack', choices=PACK_NAMES, help='pack to verify or install (default: recommended)')
    parser.add_argument('--install', action='store_true', help='show the notice, then install the pack')
    parser.add_argument('--notice', action='store_true', help='print the pre-install notice as JSON')
    parser.add_argument('--yes', action='store_true', help='accept the notice without prompting')
    args = parser.parse_args(argv)
    if args.notice:
        print(json.dumps(notice(ROOT, args.pack), indent=2))
        return 0
    if args.install:
        return _install(ROOT, args.pack, args.yes)
    checks = inspect_runtime(args.pack)
    failures = {name: error for name, error in checks.items() if error}
    report = failures or {'status': 'AI runtime imports verified', 'onnx_providers': onnx_providers(),
                          'optional': optional_modules()}
    print(json.dumps(report, ensure_ascii=True))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
