"""The app may only use libraries that it brings or that an AI pack holds. A PC of a developer has more, and hides what is missing."""
import tests._isolation  # Must precede application imports.
import ast
import importlib.util
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CALLED = {'PIL': 'pillow', 'cv2': 'opencv-python-headless', 'stable_whisper': 'stable-ts', 'whisper': 'openai-whisper', 'llama_cpp': 'llama-cpp-python'}  # by another name than their package
OWN_PROGRAM = {'ai_core/cohere_worker.py'}  # runs apart, with libraries of its own (the item engine-transformers)


def listed(*files):
    """The packages of requirement files, as pip compares their names."""
    lines = '\n'.join((ROOT / file).read_text(encoding='utf-8') for file in files)
    return {re.sub(r'[-_.]+', '-', name).lower() for name in re.findall(r'^([A-Za-z0-9][\w.-]*)\s*(?:==|>=)', lines, re.M)}


class PackTests(unittest.TestCase):
    def test_every_library_is_in_the_app_or_in_every_pack(self):
        app, extra = listed('requirements.txt'), listed('requirements-ai-common.txt', 'requirements-ai-nodeps.txt')
        packs = [app | extra | listed(f'requirements-ai-{pack}.txt') for pack in ('gpu', 'cpu', 'directml')]
        files = [*ROOT.glob('*.py'), *(ROOT / 'ai_core').rglob('*.py'), *(ROOT / 'assets').rglob('*.py')]
        own, missing = {path.stem for path in ROOT.glob('*.py')} | {'ai_core', 'assets'}, set()
        for path in files:
            relative = path.relative_to(ROOT).as_posix()
            if relative in OWN_PROGRAM:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                names = [one.name for one in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) and not node.level else []
                for name in {name.split('.')[0] for name in names} - own - set(sys.stdlib_module_names):
                    package = re.sub(r'[-_.]+', '-', CALLED.get(name, name)).lower()
                    if not all(any(one == package or package == 'onnxruntime' and one.startswith('onnxruntime-') for one in pack) for pack in packs):
                        missing.add(f'{relative}: {name}')
        self.assertEqual(missing, set())


@unittest.skipUnless(importlib.util.find_spec('torch') and importlib.util.find_spec('torchvision'), 'needs the AI pack')
class ModelFileTests(unittest.TestCase):
    def test_the_background_remover_reads_its_file_without_another_library(self):
        from ai_core import birefnet_lite
        import torch
        model = birefnet_lite.BiRefNetLite()
        kinds = {torch.float32: 'F16', torch.int64: 'I64'}
        listed_, held, at = {'__metadata__': {'format': 'pt'}}, [], 0
        for name, value in [*model.state_dict().items(), ('decoder.gdt_convs_pred_4.0.bias', torch.zeros(1))]:
            data = value.numpy().astype(birefnet_lite.KINDS[kinds[value.dtype]]).tobytes()
            listed_[name] = dict(dtype=kinds[value.dtype], shape=list(value.shape), data_offsets=[at, at + len(data)])
            held.append(data)
            at += len(data)
        with tempfile.TemporaryDirectory() as folder, patch.dict('sys.modules', {'safetensors': None, 'safetensors.torch': None}):
            path, head = Path(folder) / 'm.safetensors', json.dumps(listed_).encode()
            path.write_bytes(struct.pack('<Q', len(head)) + head + b''.join(held))
            loaded = birefnet_lite.load(path)
        self.assertFalse(loaded.training)
        for name, value in model.state_dict().items():
            np.testing.assert_allclose(loaded.state_dict()[name].numpy(), value.numpy(), atol=2e-3, err_msg=name)


if __name__ == '__main__':
    unittest.main()
