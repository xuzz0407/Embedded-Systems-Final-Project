# 用 MicroPython unix port 執行電腦端測試（不需要 pytest）。
# 用法（在 repo 根目錄）：micropython tests/host/run_mp.py
# 也可用 CPython 執行：python3 tests/host/run_mp.py
import os
import sys

HERE = "tests/host"
sys.path.insert(0, HERE)
sys.path.insert(0, "firmware")

passed = 0
failed = []
for name in sorted(os.listdir(HERE)):
    if not (name.startswith("test_") and name.endswith(".py")):
        continue
    modname = name[:-3]
    mod = __import__(modname)
    for attr in sorted(dir(mod)):
        if not attr.startswith("test_"):
            continue
        fn = getattr(mod, attr)
        try:
            fn()
            passed += 1
        except Exception as e:
            failed.append("%s.%s: %r" % (modname, attr, e))

for f in failed:
    print("FAIL", f)
print("%d passed, %d failed" % (passed, len(failed)))
sys.exit(1 if failed else 0)
