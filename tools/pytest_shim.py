"""极简 pytest 垫片：仅用于本机无 pytest 环境时跑纯函数回归。

不依赖第三方库，实现项目测试用到的 ``fixture``、``mark.parametrize``、
``raises`` 子集。Flask 相关测试在导入期会被跳过。真实 CI/容器内仍以官方
pytest 为准，本文件不放进 src 或 tests 包。
"""
import sys
import types
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
# 让测试文件顶部的 ``import pytest`` 指向本垫片。
sys.modules['pytest'] = sys.modules[__name__]


class _Mark:
    def parametrize(self, argnames, argvalues):
        names = [n.strip() for n in argnames.split(',')]

        def decorator(func):
            func._param_names = names
            func._param_values = list(argvalues)
            return func
        return decorator


class _Raises:
    def __init__(self, expected, match=None):
        self.expected = expected
        self.match = match

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError('期望抛出 ' + self.expected.__name__ + '，但未抛出')
        if not issubclass(exc_type, self.expected):
            return False
        if self.match is not None and self.match not in str(exc):
            raise AssertionError('异常信息 ' + repr(str(exc)) + ' 不含 ' + repr(self.match))
        return True


def raises(expected, match=None):
    return _Raises(expected, match)


def fixture(*args, **kwargs):
    def decorator(func):
        func._is_fixture = True
        if kwargs.get('scope') == 'session':
            func._cached = None
        return func
    if args and callable(args[0]):
        return decorator(args[0])
    return decorator


mark = _Mark()


def _load_module(path, name=None, inject=None):
    name = name or path.stem
    module = types.ModuleType(name)
    module.__file__ = str(path)
    module.pytest = sys.modules[__name__]
    if inject:
        module.__dict__.update(inject)
    sys.modules[name] = module
    try:
        with open(path, encoding='utf-8') as handle:
            code = compile(handle.read(), str(path), 'exec')
        exec(code, module.__dict__)
    except Exception as exc:  # 导入失败（如缺 Flask）则整文件跳过
        return None, name + ': 导入失败 -> ' + exc.__class__.__name__ + ': ' + str(exc)
    return module, None


def _resolve_fixtures(func, module, shared):
    import inspect
    params = inspect.signature(func).parameters
    kwargs = {}

    def provide(pname):
        provider = getattr(module, pname, None) or shared.get(pname)
        if provider is None or not getattr(provider, '_is_fixture', False):
            raise AssertionError(func.__name__ + ' 缺少夹具 ' + pname)
        if hasattr(provider, '_cached'):
            if provider._cached is None:
                provider._cached = provider(**_resolve_fixtures(provider, module, shared))
            return provider._cached
        return provider(**_resolve_fixtures(provider, module, shared))

    for pname in params:
        kwargs[pname] = provide(pname)
    return kwargs


def main():
    failures = []
    skipped = []
    passed = 0
    conftest, conf_error = _load_module(ROOT / 'tests' / 'conftest.py', name='conftest')
    shared = {}
    if conftest is not None:
        shared = {n: obj for n, obj in vars(conftest).items()
                  if getattr(obj, '_is_fixture', False)}
    else:
        skipped.append(conf_error)
    for path in sorted((ROOT / 'tests').glob('test_*.py')):
        module, error = _load_module(path, inject=shared)
        if module is None:
            skipped.append(error)
            continue
        tests = [(n, obj) for n, obj in sorted(vars(module).items())
                 if n.startswith('test_') and callable(obj)]
        for name, func in tests:
            cases = getattr(func, '_param_values', None)
            pnames = getattr(func, '_param_names', None)
            if cases is None:
                cases = [()]
                pnames = []
            for idx, case in enumerate(cases):
                label = path.stem + '::' + name + (('[' + str(idx) + ']') if pnames else '')
                try:
                    kwargs = {}
                    if pnames:
                        case = case if isinstance(case, tuple) else (case,)
                        kwargs = dict(zip(pnames, case))
                    kwargs.update(_resolve_fixtures(func, module, shared))
                    func(**kwargs)
                    passed += 1
                except Exception as exc:
                    failures.append((label, ''.join(traceback.format_exception(exc))))
    print('passed=' + str(passed) + ' failed=' + str(len(failures))
          + ' skipped_files=' + str(len(skipped)))
    for note in skipped:
        print('SKIP', note)
    for label, tb in failures:
        print('FAIL', label)
        print(tb)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
